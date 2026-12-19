import json
import logging
import re
import copy
import time
from datetime import datetime
from typing import Callable, Optional

from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import HumanMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_classic.output_parsers import OutputFixingParser

import config
from llm.factory import get_llm_provider
from llm.groq_fallback import GroqFallback
from llm.ollama import OllamaProvider
from validators.answer_validator import AnswerValidator

class RedditFilterAnswerResponse(BaseModel):
    classification: str = Field(description="HIGH | MEDIUM | LOW")
    is_relevant: bool = Field(description="True if classification is HIGH or MEDIUM, False if LOW")
    reasoning: str = Field(description="Brief explanation of why the record is useful, connection to search query intent, and company context alignment if applicable.")
    answer: str = Field(description="Generated answer string (30-120 words) or 'none'")

logger = logging.getLogger("modules.answer_generator")

class AnswerGenerator:
    """
    Coordinates Reddit post relevance filtering and answer generation (Option 2)
    for pending fetched posts. Processes posts 1-by-1 for maximum reliability and local LLM accuracy.
    """
    def __init__(self, sheets_manager, *, allow_secondary_groq=False):
        self.sheets = sheets_manager
        self.llm = OllamaProvider() if config.GROQ_ENABLED else get_llm_provider()
        self.groq = GroqFallback(allow_secondary=allow_secondary_groq)
        self.validator = AnswerValidator()

    def _write_row(self, project_name, updates):
        """Retry the same cell values; never generate again or advance on failure."""
        for attempt in range(3):
            try:
                self.sheets.update_research_rows_batch(project_name, updates)
                return
            except Exception:
                if attempt == 2:
                    raise RuntimeError("Sheet update failed after 3 attempts; stopped before the next row.") from None
                logger.warning("Sheet update failed; retrying saved result (attempt %s/3).", attempt + 2)
                time.sleep(2 ** attempt)

    def _groq_answer_valid(self, result):
        if not result.get("is_relevant", False):
            return True
        # Preserve the existing validation rules, but commit duplicate tracking
        # only once in the normal validation/write stage below.
        return copy.deepcopy(self.validator).validate(result.get("answer", "none").strip())[0]

    def load_prompt_template(self) -> str:
        """Loads prompt template from text file path."""
        with open(config.PROMPT_FILTER_AND_ANSWER_PATH, "r", encoding="utf-8") as f:
            return f.read()

    def extract_json_from_raw_text(self, text: str) -> dict:
        """
        Robustly extracts a single JSON dict object from raw model responses.
        Handles markdown blocks, lists, and partial JSON structures.
        """
        cleaned_text = text.strip()
        
        # Remove markdown code blocks if any
        if cleaned_text.startswith("```"):
            cleaned_text = re.sub(r"^```(?:json)?\n|```$", "", cleaned_text, flags=re.MULTILINE).strip()
        
        # Try direct JSON parsing
        try:
            data = json.loads(cleaned_text)
            if isinstance(data, dict):
                return data
            elif isinstance(data, list) and len(data) > 0:
                return data[0]
        except Exception:
            pass
            
        # Try regex extraction of curly brace blocks
        pattern = r"\{.*?\}"
        matches = re.finditer(pattern, text, re.DOTALL)
        for m in matches:
            try:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
                
        raise ValueError(f"Could not parse valid JSON object from raw text: {text[:200]}")

    def process_project_tab(
        self, 
        project_name: str, 
        max_questions: Optional[int] = None,
        progress_callback: Optional[Callable] = None
    ) -> dict:
        """
        Reads pending Reddit fetched rows, filters them by relevance,
        generates answers for relevant ones, and updates the sheet 1-by-1.
        """
        summary = {"processed": 0, "succeeded": 0, "failed": 0, "not_relevant": 0}

        # 1. Fetch client branding context and target page link mapping from original project tab
        client_details = self.sheets.get_client_details(project_name)
        target_link_map = self.sheets.get_target_link_map(project_name)
        if client_details:
            branding_instruction = (
                f"Company Details:\n\"{client_details}\"\n"
                "Align generated answers with our company expertise naturally and peer-to-peer."
            )
        else:
            branding_instruction = "We are an industry expert looking to provide helpful, natural advice to online users."

        # 2. Fetch pending fetched rows
        pending_rows = self.sheets.get_pending_research_rows_for_reddit(project_name)
        if not pending_rows:
            logger.info(f"No pending fetched posts found for project research sheet: {project_name} Research")
            return summary

        if max_questions:
            pending_rows = pending_rows[:max_questions]

        total_posts = len(pending_rows)
        logger.info(f"Processing {total_posts} posts for project '{project_name}' 1-by-1...")

        prompt_template = self.load_prompt_template()

        # Process each row individually
        for idx, row in enumerate(pending_rows, start=1):
            summary["processed"] += 1

            post_title_brief = row.get('post_title', '')[:35]
            if progress_callback:
                progress_callback(idx, total_posts, f"Post: '{post_title_brief}...'")

            # 3. Call LLM for single post
            response_text = ""
            item_data = None
            try:
                formatted_prompt = prompt_template
                for ph, val in {
                    "{brandingInstruction}": branding_instruction,
                    "{keyword}": row.get('keyword', ''),
                    "{subreddit}": str(row.get('subreddit', '')).replace('r/', ''),
                    "{postTitle}": row.get('post_title', ''),
                    "{postContent}": row.get('post_content', '')
                }.items():
                    formatted_prompt = formatted_prompt.replace(ph, str(val))
                item_data = self.groq.generate_validated(
                    formatted_prompt,
                    PydanticOutputParser(pydantic_object=RedditFilterAnswerResponse),
                    self._groq_answer_valid,
                )
                chat_model = self.llm.get_chat_model()
                if item_data is not None:
                    pass
                elif chat_model:
                    # Safely substitute placeholders to avoid KeyError on prompt JSON/braces
                    formatted_prompt = prompt_template
                    placeholders = {
                        "{brandingInstruction}": branding_instruction,
                        "{keyword}": row.get('keyword', ''),
                        "{subreddit}": str(row.get('subreddit', '')).replace('r/', ''),
                        "{postTitle}": row.get('post_title', ''),
                        "{postContent}": row.get('post_content', '')
                    }
                    for ph, val in placeholders.items():
                        formatted_prompt = formatted_prompt.replace(ph, str(val))

                    chat_prompt = ChatPromptTemplate.from_messages([HumanMessage(content=formatted_prompt)])
                    parser = PydanticOutputParser(pydantic_object=RedditFilterAnswerResponse)
                    fixing_parser = OutputFixingParser.from_llm(llm=chat_model, parser=parser)
                    chain = chat_prompt | chat_model | fixing_parser
                    
                    logger.info(f"Executing LangChain Filter & Answer chain for post {idx}/{total_posts}...")
                    try:
                        result = chain.invoke({})
                        item_data = {
                            "classification": result.classification,
                            "is_relevant": result.is_relevant,
                            "reasoning": result.reasoning,
                            "answer": result.answer
                        }
                    except Exception as chain_err:
                        logger.warning(f"LangChain chain failed: {chain_err}. Attempting raw string extraction fallback...")
                        raw_response = chat_model.invoke(formatted_prompt)
                        response_text = raw_response.content
                        item_data = self.extract_json_from_raw_text(response_text)
                else:
                    # REST fallback
                    formatted_prompt = prompt_template
                    placeholders = {
                        "{brandingInstruction}": branding_instruction,
                        "{keyword}": row.get('keyword', ''),
                        "{subreddit}": str(row.get('subreddit', '')).replace('r/', ''),
                        "{postTitle}": row.get('post_title', ''),
                        "{postContent}": row.get('post_content', '')
                    }
                    for ph, val in placeholders.items():
                        formatted_prompt = formatted_prompt.replace(ph, str(val))
                    prompt = formatted_prompt
                    logger.info(f"Generating Filter & Answers for post {idx}/{total_posts}...")
                    response_text = self.llm.generate(
                        prompt=prompt,
                        response_mime_type="application/json"
                    )
                    item_data = self.extract_json_from_raw_text(response_text)
            except Exception as e:
                logger.error(f"Failed to generate/parse answer for post {idx}: {e}. Raw response: {response_text}")
                # Save failure notes to sheet
                self._write_row(project_name, [{
                    "row_index": row["row_index"],
                    "updates": {
                        "Notes": f"LLM/Parse error: {str(e)[:150]}",
                        "Last Updated": datetime.now().strftime("%Y-%m-%d %H:%M")
                    }
                }])
                summary["failed"] += 1
                continue

            # 4. Validate and write back
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            if not item_data:
                self._write_row(project_name, [{
                    "row_index": row["row_index"],
                    "updates": {
                        "Notes": "No LLM response parsed for this post.",
                        "Last Updated": timestamp
                    }
                }])
                summary["failed"] += 1
                continue

            is_relevant = item_data.get("is_relevant", False)
            classification = item_data.get("classification", "Irrelevant")
            reasoning = item_data.get("reasoning", "")
            answer = item_data.get("answer", "none").strip()

            if is_relevant:
                # Clean and validate generated answer
                is_valid, val_result = self.validator.validate(answer)
                if is_valid:
                    # Look up target page link for the keyword from the original project tab
                    kw_key = str(row.get('keyword', '')).strip().lower()
                    target_url = target_link_map.get(kw_key, '')
                    
                    if target_url and not any(phrase in val_result.lower() for phrase in ["visit their website", "visit there website", "visit our website"]):
                        final_answer = f"{val_result}\n\nFor more information, visit their website - {target_url}"
                    else:
                        final_answer = val_result

                    self._write_row(project_name, [{
                        "row_index": row["row_index"],
                        "updates": {
                            "Answer": final_answer,
                            "Last Updated": timestamp,
                            "Status": "filtered",
                            "Notes": "Answer generated and validated successfully."
                        }
                    }])
                    summary["succeeded"] += 1
                else:
                    self._write_row(project_name, [{
                        "row_index": row["row_index"],
                        "updates": {
                            "Last Updated": timestamp,
                            "Notes": f"Validation failed: {val_result}"
                        }
                    }])
                    summary["failed"] += 1
            else:
                # Not relevant to marketing strategy
                self._write_row(project_name, [{
                    "row_index": row["row_index"],
                    "updates": {
                        "Answer": "",
                        "Last Updated": timestamp,
                        "Status": "not relevant",
                        "Notes": f"Not relevant ({classification}): {reasoning}"
                    }
                }])
                summary["not_relevant"] += 1

        return summary
