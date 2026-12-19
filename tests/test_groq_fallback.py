import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import requests

import config
from langchain_core.output_parsers import PydanticOutputParser
from llm.groq_fallback import GroqFallback, duration_seconds
from modules.answer_generator.answer_generator import AnswerGenerator, RedditFilterAnswerResponse
from validators.answer_validator import AnswerValidator


VALID = {"classification": "HIGH", "is_relevant": True,
         "reasoning": "Matches the topic", "answer": "Useful advice for this topic."}
LOW = {"classification": "LOW", "is_relevant": False,
       "reasoning": "Unrelated topic", "answer": "none"}


def response(result=VALID, status=200, headers=None, finish="stop", tokens=200):
    r = Mock(status_code=status, headers=headers or {})
    r.json.return_value = {"choices": [{"message": {"content": json.dumps(result)}, "finish_reason": finish}],
                           "usage": {"prompt_tokens": tokens - 30, "completion_tokens": 30, "total_tokens": tokens}}
    return r


class GroqTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = patch.multiple(config, GROQ_ENABLED=True, GROQ_API_KEY="test-only",
            GROQ_USAGE_FILE=str(Path(self.tmp.name) / "usage.json"), GROQ_TPM=8000,
            GROQ_TPD=200000, GROQ_RPM=30, GROQ_RPD=1000,
            GROQ_MAX_COMPLETION_TOKENS=1024)
        self.settings.start()
        self.addCleanup(self.settings.stop)
        self.now = 100000.0
        self.session = Mock()
        self.router = GroqFallback(session=self.session, clock=lambda: self.now)
        self.parser = PydanticOutputParser(pydantic_object=RedditFilterAnswerResponse)

    def call(self, validator=lambda r: True, prompt="Original post prompt"):
        return self.router.generate_validated(prompt, self.parser, validator)

    def test_prompt_and_existing_schema_sent_unchanged(self):
        self.session.post.return_value = response()
        self.assertEqual(self.call(), VALID)
        payload = self.session.post.call_args.kwargs["json"]
        self.assertEqual(payload["messages"][1]["content"], "Original post prompt")
        self.assertEqual(payload["messages"][0]["content"], self.parser.get_format_instructions())
        schema = payload["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"], RedditFilterAnswerResponse.model_json_schema()["properties"])
        self.assertEqual(self.router.state[config.GROQ_MODELS[0]]["events"][0]["tokens"], 200)

    def test_rate_limit_moves_to_next_and_recovers_after_reset(self):
        self.session.post.side_effect = [response(status=429, headers={"retry-after": "60"}), response()]
        self.assertEqual(self.call(), VALID)
        self.assertEqual([c.kwargs["json"]["model"] for c in self.session.post.call_args_list], config.GROQ_MODELS[:2])
        self.session.post.reset_mock(side_effect=True)
        self.session.post.return_value = response()
        self.call()
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[1])
        self.now += 61
        self.call()
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[0])

    def test_invalid_then_truncated_then_valid(self):
        self.session.post.side_effect = [response({"answer": "missing fields"}), response(finish="length"), response()]
        self.assertEqual(self.call(), VALID)
        self.assertEqual(self.session.post.call_count, 3)

    def test_existing_validation_failure_falls_back(self):
        self.session.post.side_effect = [response(), response(LOW)]
        self.assertEqual(self.call(lambda r: not r["is_relevant"]), LOW)
        self.assertEqual(self.session.post.call_count, 2)

    def test_irrelevant_result_finishes_without_fallback(self):
        self.session.post.return_value = response(LOW)
        self.assertEqual(self.call(), LOW)
        self.session.post.assert_called_once()

    def test_no_capacity_returns_local_signal_without_request(self):
        with patch.object(config, "GROQ_TPM", 10):
            self.assertIsNone(self.call())
        self.session.post.assert_not_called()

    def test_daily_budget_persists_across_restart(self):
        for model in config.GROQ_MODELS:
            self.router.state[model] = {"events": [{"at": self.now - 120, "tokens": 200000}]}
        self.router._save()
        self.router = GroqFallback(session=self.session, clock=lambda: self.now)
        self.assertIsNone(self.call())
        self.session.post.assert_not_called()
        self.now += 86400
        self.session.post.return_value = response()
        self.assertEqual(self.call(), VALID)

    def test_actual_usage_releases_unused_reservation(self):
        self.session.post.return_value = response(LOW, tokens=100)
        for _ in range(5):
            self.call()
        self.assertEqual({c.kwargs["json"]["model"] for c in self.session.post.call_args_list}, {config.GROQ_MODELS[0]})
        self.assertEqual(self.router.totals["tokens"], 500)

    def test_header_budget_prevents_next_request(self):
        self.session.post.side_effect = [response(headers={"x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": "1m"}), response()]
        self.call()
        self.call()
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[1])

    def test_auth_failure_skips_all_cloud_models(self):
        self.session.post.return_value = response(status=401)
        self.assertIsNone(self.call())
        self.assertIsNone(self.call())
        self.session.post.assert_called_once()

    def test_corrupt_state_disables_cloud_safely(self):
        self.router.path.write_text("invalid", encoding="utf-8")
        router = GroqFallback(session=self.session)
        self.assertFalse(router.enabled)

    def test_timeout_falls_back_and_cools_down(self):
        self.session.post.side_effect = [requests.Timeout(), response()]
        self.assertEqual(self.call(), VALID)
        self.assertEqual(self.router.state[config.GROQ_MODELS[0]]["blocked_until"], self.now + 60)

    def test_request_limit_skips_exhausted_model(self):
        self.router.state[config.GROQ_MODELS[0]] = {"events": [{"at": self.now - 10, "tokens": 1}] * 30}
        self.session.post.return_value = response()
        self.call()
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[1])

    def test_failed_persistence_prevents_cloud_request(self):
        with patch("llm.groq_fallback.os.replace", side_effect=OSError()):
            self.assertIsNone(self.call())
        self.session.post.assert_not_called()

    def test_duration_parser(self):
        self.assertEqual(duration_seconds("1m26.4s"), 86.4)
        self.assertAlmostEqual(duration_seconds("674ms"), .674)


class TwoKeyTests(GroqTests):
    def setUp(self):
        super().setUp()
        secondary = patch.object(config, "GROQ_SECONDARY_API_KEY", "secondary-test-only")
        secondary.start()
        self.addCleanup(secondary.stop)
        self.waits = []
        self.router = self.new_router()

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds
        if len(self.waits) > 10:
            raise AssertionError("Unexpected unbounded cooldown")

    def new_router(self, allow_secondary=True):
        return GroqFallback(session=self.session, clock=lambda: self.now,
                            allow_secondary=allow_secondary, sleeper=self.sleep)

    def exhaust(self, state=None, confirmed=True):
        state = self.router.state if state is None else state
        for model in config.GROQ_MODELS:
            state[model] = {"events": [{"at": self.now - 120, "tokens": config.GROQ_TPD,
                                        "confirmed": confirmed}]}

    def key_calls(self):
        return [c.kwargs["headers"]["Authorization"] for c in self.session.post.call_args_list]

    def test_secondary_only_after_all_primary_daily_tokens(self):
        self.exhaust()
        self.session.post.return_value = response()
        self.assertEqual(self.call(), VALID)
        self.assertEqual(self.key_calls(), ["Bearer secondary-test-only"])
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[0])

    def test_one_primary_model_with_capacity_prevents_secondary(self):
        self.exhaust()
        self.router.state[config.GROQ_MODELS[-1]] = {"events": []}
        self.session.post.return_value = response()
        self.call()
        self.assertEqual(self.key_calls(), ["Bearer test-only"])
        self.assertEqual(self.session.post.call_args.kwargs["json"]["model"], config.GROQ_MODELS[-1])

    def test_both_keys_daily_exhausted_use_local(self):
        self.exhaust()
        secondary = self.router.accounts.setdefault(self.router.keys[1][1], {})
        self.exhaust(secondary)
        self.assertIsNone(self.call())
        self.session.post.assert_not_called()

    def test_minute_budgets_wait_on_primary(self):
        for model in config.GROQ_MODELS:
            self.router.state[model] = {"events": [{"at": self.now, "tokens": 7900, "confirmed": True}]}
        self.session.post.return_value = response()
        self.assertEqual(self.call(), VALID)
        self.assertEqual(sum(self.waits), 60)
        self.assertEqual(self.key_calls(), ["Bearer test-only"])

    def test_minute_429s_wait_then_retry_primary(self):
        self.session.post.side_effect = [response(status=429, headers={"retry-after": "60"}) for _ in range(3)] + [response()]
        self.assertEqual(self.call(), VALID)
        self.assertEqual(sum(self.waits), 60)
        self.assertEqual(set(self.key_calls()), {"Bearer test-only"})

    def test_daily_request_limit_does_not_unlock_secondary(self):
        for model in config.GROQ_MODELS:
            self.router.state[model] = {"events": [], "remaining_requests": 0, "request_reset": self.now + 3600}
        self.assertIsNone(self.call())
        self.session.post.assert_not_called()
        self.assertFalse(self.waits)

    def test_invalid_responses_do_not_unlock_secondary(self):
        self.session.post.return_value = response({"answer": "invalid"})
        self.assertIsNone(self.call())
        self.assertEqual(self.key_calls(), ["Bearer test-only"] * 3)

    def test_network_errors_do_not_unlock_secondary(self):
        self.session.post.side_effect = requests.Timeout("secret must not be logged")
        with self.assertLogs("llm.groq", level="WARNING") as logs:
            self.assertIsNone(self.call())
        self.assertEqual(self.key_calls(), ["Bearer test-only"] * 3)
        self.assertNotIn("secret must not be logged", str(logs.output))

    def test_daily_token_429_unlocks_secondary(self):
        limited = response(status=429, headers={"retry-after": "3600"})
        limited.json.return_value = {"error": {"message": "Rate limit reached on tokens per day (TPD)"}}
        self.session.post.side_effect = [limited] * 3 + [response()]
        self.assertEqual(self.call(), VALID)
        self.assertEqual(self.key_calls(), ["Bearer test-only"] * 3 + ["Bearer secondary-test-only"])

    def test_unknown_daily_reservations_do_not_unlock_secondary(self):
        self.exhaust(confirmed=False)
        self.assertIsNone(self.call())
        self.session.post.assert_not_called()

    def test_reset_returns_to_primary(self):
        self.exhaust()
        self.session.post.return_value = response()
        self.call()
        self.now += 86400
        self.call()
        self.assertEqual(self.key_calls(), ["Bearer secondary-test-only", "Bearer test-only"])

    def test_primary_reset_during_secondary_wait(self):
        for model in config.GROQ_MODELS:
            self.router.state[model] = {"events": [], "daily_token_blocked_until": self.now + 15}
        secondary = self.router.accounts.setdefault(self.router.keys[1][1], {})
        for model in config.GROQ_MODELS:
            secondary[model] = {"events": [], "remaining_tokens": 0, "token_reset": self.now + 60}
        self.session.post.return_value = response()
        self.call()
        self.assertEqual(self.key_calls(), ["Bearer test-only"])

    def test_accounts_persist_independently_without_keys(self):
        self.exhaust()
        self.session.post.return_value = response()
        self.call()
        self.router = self.new_router()
        self.assertEqual(self.router.state[config.GROQ_MODELS[0]]["events"][0]["tokens"], 200000)
        secondary = self.router.accounts[self.router.keys[1][1]]
        self.assertEqual(secondary[config.GROQ_MODELS[0]]["events"][0]["tokens"], 200)
        saved = self.router.path.read_text()
        self.assertNotIn("test-only", saved)
        single = self.new_router(allow_secondary=False)
        single._save()
        self.assertEqual(len(json.loads(self.router.path.read_text())["accounts"]), 2)

    def test_legacy_state_migrates_conservatively(self):
        self.exhaust(confirmed=False)
        self.router.path.write_text(json.dumps({"account": self.router.account, "models": self.router.state}))
        self.router = self.new_router()
        self.assertIsNone(self.call())
        self.router._save()
        self.assertEqual(json.loads(self.router.path.read_text())["version"], 2)

    def test_secondary_is_opt_in_and_duplicate_key_is_ignored(self):
        self.exhaust()
        self.router._save()
        self.router = self.new_router(allow_secondary=False)
        self.assertIsNone(self.call())
        self.session.post.assert_not_called()
        with patch.object(config, "GROQ_SECONDARY_API_KEY", config.GROQ_API_KEY):
            self.assertEqual(len(self.new_router().keys), 1)

    def test_secondary_tries_same_model_order_then_local(self):
        self.exhaust()
        self.session.post.return_value = response(finish="length")
        self.assertIsNone(self.call())
        self.assertEqual(self.key_calls(), ["Bearer secondary-test-only"] * 3)
        self.assertEqual([c.kwargs["json"]["model"] for c in self.session.post.call_args_list], config.GROQ_MODELS)

    def test_daily_request_429s_never_unlock_secondary(self):
        limited = response(status=429, headers={"retry-after": "3600"})
        limited.json.return_value = {"error": {"message": "requests per day (RPD) limit"}}
        self.session.post.return_value = limited
        self.assertIsNone(self.call())
        self.assertEqual(self.key_calls(), ["Bearer test-only"] * 3)
        self.assertFalse(self.waits)

    def test_oversized_daily_prompt_does_not_unlock_secondary(self):
        with patch.object(config, "GROQ_TPD", 10):
            self.assertIsNone(self.call())
        self.session.post.assert_not_called()


class WorkflowTests(unittest.TestCase):
    def generator(self, results):
        generator = AnswerGenerator.__new__(AnswerGenerator)
        generator.sheets = Mock()
        generator.sheets.get_client_details.return_value = "Example Company"
        generator.sheets.get_target_link_map.return_value = {}
        generator.sheets.get_pending_research_rows_for_reddit.return_value = [
            {"row_index": i + 2, "keyword": "topic", "subreddit": "r/test",
             "post_title": "Title", "post_content": "Body"} for i in range(len(results))]
        generator.llm = Mock()
        generator.validator = AnswerValidator()
        generator.groq = Mock()
        generator.groq.generate_validated.side_effect = results
        return generator

    def test_row_write_completes_before_next_generation(self):
        g = self.generator([VALID, LOW])
        events = []
        results = iter([VALID, LOW])
        g.groq.generate_validated.side_effect = lambda *a: (events.append("generate"), next(results))[1]
        g.sheets.update_research_rows_batch.side_effect = lambda *a: events.append("save")
        summary = g.process_project_tab("Project")
        self.assertEqual(events, ["generate", "save", "generate", "save"])
        self.assertEqual(summary["succeeded"], 1)
        self.assertEqual(summary["not_relevant"], 1)

    @patch("modules.answer_generator.answer_generator.time.sleep")
    def test_failed_save_retries_same_result_then_stops(self, sleep):
        g = self.generator([VALID, LOW])
        g.sheets.update_research_rows_batch.side_effect = OSError("offline")
        with self.assertRaisesRegex(RuntimeError, "stopped before the next row"):
            g.process_project_tab("Project")
        self.assertEqual(g.groq.generate_validated.call_count, 1)
        self.assertEqual(g.sheets.update_research_rows_batch.call_count, 3)
        calls = g.sheets.update_research_rows_batch.call_args_list
        self.assertEqual(calls[0], calls[1])

    @patch("modules.answer_generator.answer_generator.time.sleep")
    def test_transient_save_failure_does_not_regenerate(self, sleep):
        g = self.generator([VALID, LOW])
        g.sheets.update_research_rows_batch.side_effect = [OSError(), None, None]
        g.process_project_tab("Project")
        self.assertEqual(g.groq.generate_validated.call_count, 2)
        self.assertEqual(g.sheets.update_research_rows_batch.call_count, 3)

    def test_existing_validator_rules_and_duplicate_state_preserved(self):
        g = self.generator([])
        self.assertTrue(g._groq_answer_valid(VALID))  # No newly imposed 30-word minimum.
        self.assertFalse(g.validator.seen_answers)
        self.assertTrue(g.validator.validate(VALID["answer"])[0])
        self.assertFalse(g._groq_answer_valid(VALID))
        self.assertTrue(g._groq_answer_valid(LOW))

    def test_local_rest_flow_still_runs_when_cloud_unavailable(self):
        g = self.generator([None])
        g.llm.get_chat_model.return_value = None
        g.llm.generate.return_value = json.dumps(VALID)
        summary = g.process_project_tab("Project")
        self.assertEqual(summary["succeeded"], 1)
        g.llm.generate.assert_called_once()

    def test_existing_local_langchain_path(self):
        from langchain_core.runnables import RunnableLambda
        from langchain_core.messages import AIMessage
        g = self.generator([None])
        g.llm.get_chat_model.return_value = RunnableLambda(lambda prompt: AIMessage(content=json.dumps(VALID)))
        self.assertEqual(g.process_project_tab("Project")["succeeded"], 1)
        g.llm.generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
