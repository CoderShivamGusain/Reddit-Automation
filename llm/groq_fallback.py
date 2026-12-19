"""Sequential Groq candidates with persistent, conservative quota accounting.

The caller owns parsing/answer validation and the final local-model fallback.
Run only one automation process per usage file. Headers account for remote usage
when available; another application using the organization can still cause 429s.
"""
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import time

import requests

import config

logger = logging.getLogger("llm.groq")


def duration_seconds(value):
    """Groq reset durations, e.g. '1m26.4s', '674ms', or Retry-After seconds."""
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
        return sum(float(n) * units[u] for n, u in
                   re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", str(value)))


class GroqFallback:
    def __init__(self, session=None, clock=time.time, *, allow_secondary=False, sleeper=time.sleep):
        self.clock = clock
        self.sleeper = sleeper
        self.allow_secondary = allow_secondary
        self.session = session or requests.Session()
        self.path = Path(config.GROQ_USAGE_FILE)
        self.enabled = bool(config.GROQ_ENABLED and config.GROQ_API_KEY)
        self.state = {}
        self.totals = {"requests": 0, "tokens": 0, "accepted": 0}
        self.account = hashlib.sha256(config.GROQ_API_KEY.encode()).hexdigest()[:16]
        self.accounts = {self.account: self.state}
        self.keys = [("primary", self.account, config.GROQ_API_KEY)]
        secondary = config.GROQ_SECONDARY_API_KEY
        if allow_secondary and secondary and secondary != config.GROQ_API_KEY:
            fingerprint = hashlib.sha256(secondary.encode()).hexdigest()[:16]
            self.keys.append(("secondary", fingerprint, secondary))
        self.disabled_accounts = set()
        if self.enabled and self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if saved.get("version") == 2:
                    self.accounts = saved["accounts"]
                else:
                    self.accounts = {saved["account"]: saved["models"]}
                if not isinstance(self.accounts, dict):
                    raise ValueError("Invalid usage accounts")
                for state in self.accounts.values():
                    if not isinstance(state, dict):
                        raise ValueError("Invalid usage state")
                    for item in state.values():
                        for event in item["events"]:
                            if not math.isfinite(float(event["at"])) or int(event["tokens"]) < 0:
                                raise ValueError("Invalid usage event")
                self.state = self.accounts.setdefault(self.account, {})
            except (OSError, ValueError, KeyError, TypeError):
                logger.error("Groq usage state is unreadable; using local model this run.")
                self.enabled = False

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 2, "accounts": self.accounts}), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            self.enabled = False
            logger.error("Cannot persist Groq usage; disabling cloud calls this run.")
            raise RuntimeError("Cannot persist Groq usage") from None

    def _budget_status(self, state, model, reservation):
        """Separate daily token capacity from temporary and other failures.

        Unknown/crashed reservations remain in budgets but cannot unlock a key.
        Groq's token headers describe TPM, not TPD.
        """
        now = self.clock()
        item = state.setdefault(model, {"events": [], "blocked_until": 0})
        item["events"] = [e for e in item["events"] if now - e["at"] < 86400]
        minute = [e for e in item["events"] if now - e["at"] < 60]
        confirmed = sum(e["tokens"] for e in item["events"] if e.get("confirmed", False))
        if item.get("daily_token_blocked_until", 0) > now:
            return item, "daily_tokens", 0
        if reservation > config.GROQ_TPD:
            return item, "oversized", 0
        if confirmed + reservation > config.GROQ_TPD:
            return item, "daily_tokens", 0
        if sum(e["tokens"] for e in item["events"]) + reservation > config.GROQ_TPD:
            return item, "uncertain_daily", 0
        tpm = min(config.GROQ_TPM, item.get("limit_tokens", config.GROQ_TPM))
        if reservation > tpm or config.GROQ_RPM <= 0:
            return item, "oversized", 0
        if (len(item["events"]) >= min(config.GROQ_RPD, item.get("limit_requests", config.GROQ_RPD))
                or (now < item.get("request_reset", 0) and item.get("remaining_requests", 1) <= 0)):
            return item, "daily_requests", 0
        if item.get("blocked_until", 0) > now:
            return item, item.get("block_kind", "error"), item["blocked_until"]
        resets = []
        if sum(e["tokens"] for e in minute) + reservation > tpm or len(minute) >= config.GROQ_RPM:
            resets.append(min(e["at"] for e in minute) + 60)
        if now < item.get("token_reset", 0) and reservation > item.get("remaining_tokens", 0):
            resets.append(item["token_reset"])
        if resets:
            return item, "minute", max(resets)
        return item, "ready", 0

    def _reservation(self, state, model, estimate):
        factor = state.get(model, {}).get("estimate_factor", 1.0)
        return math.ceil((estimate * factor + config.GROQ_MAX_COMPLETION_TOKENS) * 1.10)

    def _daily_exhausted(self, estimate):
        return all(self._budget_status(self.state, model, self._reservation(self.state, model, estimate))[1]
                   == "daily_tokens" for model in config.GROQ_MODELS)

    def _candidates(self, estimate):
        """Yield sequential candidates; secondary requires primary daily tokens.

        Temporary limits wait only in Option 2. Errors/invalid results are tried
        once per model per row. A daily reset can restore primary while waiting.
        """
        attempted = set()
        while self.enabled:
            key_index = 1 if self._daily_exhausted(estimate) else 0
            if key_index >= len(self.keys):
                return
            label, account, key = self.keys[key_index]
            if account in self.disabled_accounts:
                return
            state = self.accounts.setdefault(account, {})
            waits = []
            candidate = None
            for model in config.GROQ_MODELS:
                if (account, model) in attempted:
                    continue
                reservation = self._reservation(state, model, estimate)
                item, reason, reset = self._budget_status(state, model, reservation)
                if reason == "ready":
                    candidate = (label, account, key, model, item, reservation)
                    break
                if reason == "minute":
                    waits.append(reset)
            if candidate:
                attempted.add((account, candidate[3]))
                yield candidate
                item = candidate[4]
                if (item.get("block_kind") == "minute" and item.get("blocked_until", 0) > self.clock()
                        and item.get("daily_token_blocked_until", 0) <= self.clock()):
                    attempted.discard((account, candidate[3]))
                continue
            if self.allow_secondary and waits:
                delay = min(30, max(.1, min(waits) - self.clock()))
                logger.info("Groq %s: waiting %.1fs for minute allowance; keeping current row.", label, delay)
                self.sleeper(delay)
                continue
            return

    def _headers(self, item, headers):
        now = self.clock()
        for resource in ("tokens", "requests"):
            limit = headers.get("x-ratelimit-limit-" + resource)
            if limit is not None:
                try:
                    item["limit_" + resource] = max(0, int(limit))
                except (ValueError, TypeError):
                    pass
            value = headers.get("x-ratelimit-remaining-" + resource)
            if value is not None:
                try:
                    item["remaining_" + resource] = max(0, int(value))
                    key = "token_reset" if resource == "tokens" else "request_reset"
                    item[key] = now + duration_seconds(headers.get("x-ratelimit-reset-" + resource, "60"))
                except (ValueError, TypeError):
                    pass

    def generate_validated(self, prompt, parser, validate):
        """Return the first accepted response, or None to invoke the local flow.

        validate uses the caller's existing answer validator without committing
        duplicate state. A valid irrelevant result is an accepted response.
        """
        if not self.enabled:
            return None
        schema = parser.pydantic_object.model_json_schema()
        schema["additionalProperties"] = False
        messages = [
            {"role": "system", "content": parser.get_format_instructions()},
            {"role": "user", "content": prompt},
        ]
        # UTF-8 estimate includes the complete prompt, format instructions and
        # transmitted schema. Calibrate upward using observed prompt usage.
        base_estimate = math.ceil(len(json.dumps({"messages": messages, "schema": schema}, ensure_ascii=False).encode("utf-8")) / 3) + 100
        for label, account, key, model, item, reservation in self._candidates(base_estimate):
            if not self.enabled:
                break
            factor = item.get("estimate_factor", 1.0)
            event = {"at": self.clock(), "tokens": reservation, "confirmed": False}
            item["events"].append(event)
            # Reserve before sending, so a crash does not lose the request cost.
            try:
                self._save()
            except RuntimeError:
                break
            self.totals["requests"] += 1
            try:
                response = self.session.post(
                    config.GROQ_API_BASE + "/chat/completions",
                    headers={"Authorization": "Bearer " + key},
                    json={"model": model, "messages": messages,
                          "max_completion_tokens": config.GROQ_MAX_COMPLETION_TOKENS,
                          "temperature": config.TEMPERATURE,
                          "reasoning_effort": "low",
                          "response_format": {"type": "json_schema", "json_schema": {
                              "name": "RedditFilterAnswerResponse", "strict": True, "schema": schema}}},
                    timeout=config.GROQ_TIMEOUT_SEC,
                )
                self._headers(item, response.headers)
                if response.status_code != 200:
                    # A rejected request generated no completion. Keep unknown
                    # server costs reserved, but never use them to unlock a key.
                    if response.status_code in (400, 401, 403, 404, 413, 422, 429):
                        event["tokens"] = 0
                    if response.status_code == 401:
                        self.disabled_accounts.add(account)
                    elif response.status_code == 429:
                        item["blocked_until"] = self.clock() + max(1, duration_seconds(response.headers.get("retry-after", "60")))
                        item["block_kind"] = "minute"
                        try:
                            message = str(response.json().get("error", {}).get("message", ""))
                        except (ValueError, TypeError, AttributeError):
                            message = ""
                        if re.search(r"tokens[\s_]+per[\s_]+day|\bTPD\b", message, re.I):
                            retry = response.headers.get("retry-after")
                            if retry is None:
                                match = re.search(r"try again in\s+([\d.a-z]+)", message, re.I)
                                retry = match[1] if match else "86400"
                            item["daily_token_blocked_until"] = self.clock() + max(1, duration_seconds(retry))
                        elif re.search(r"requests[\s_]+per[\s_]+day|\bRPD\b", message, re.I):
                            item["block_kind"] = "daily_requests"
                    elif response.status_code in (403, 404):
                        item["blocked_until"] = self.clock() + 86400
                        item["block_kind"] = "error"
                    elif response.status_code >= 500:
                        item["blocked_until"] = self.clock() + 60
                        item["block_kind"] = "error"
                    logger.warning("Groq %s %s HTTP %s; trying fallback.", label, model, response.status_code)
                    continue
                data = response.json()
                usage = data.get("usage", {})
                if "total_tokens" in usage:
                    event["tokens"] = max(0, int(usage["total_tokens"]))
                    event["confirmed"] = True
                    self.totals["tokens"] += event["tokens"]
                if "prompt_tokens" in usage:
                    item["estimate_factor"] = max(factor, int(usage["prompt_tokens"]) / base_estimate)
                logger.info("Groq %s: input=%s completion=%s total=%s", model,
                            usage.get("prompt_tokens", "unknown"), usage.get("completion_tokens", "unknown"),
                            usage.get("total_tokens", "unknown"))
                choice = data["choices"][0]
                if choice.get("finish_reason") != "stop":
                    logger.warning("Groq %s: incomplete response; trying fallback.", model)
                    continue
                result = parser.parse(choice["message"]["content"]).model_dump()
                if validate(result):
                    self.totals["accepted"] += 1
                    logger.info("Groq %s accepted. Run totals: %s", model, self.totals)
                    return result
                logger.warning("Groq %s: existing answer validation failed; trying fallback.", model)
            except Exception as exc:
                if isinstance(exc, requests.RequestException):
                    item["blocked_until"] = self.clock() + 60
                    item["block_kind"] = "error"
                # Do not log request/response bodies, headers, or exception text.
                logger.warning("Groq %s failed (%s); trying fallback.", model, type(exc).__name__)
            finally:
                try:
                    self._save()
                except RuntimeError:
                    pass
        logger.info("Groq candidates unavailable or unsuccessful; using existing local flow.")
        return None
