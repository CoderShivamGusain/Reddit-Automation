import time
import random
import logging
import requests
from typing import Optional

import config
from llm.base import LLMProvider

logger = logging.getLogger("llm.gemini")

class GeminiProvider(LLMProvider):
    """
    Gemini LLM Provider implementing REST API calls to Google's Generative Language service.
    """

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.model = model or config.GEMINI_MODEL
        
        if not self.api_key:
            raise ValueError(
                "Gemini API key is not configured. "
                "Please set GEMINI_API_KEY in your .env file or config.py."
            )

    def generate(
        self, 
        prompt: str, 
        system_instruction: Optional[str] = None, 
        response_mime_type: Optional[str] = None
    ) -> str:
        """
        Sends a generateContent request to Gemini API.
        Includes exponential backoff retries for resilience.
        """
        url = config.GEMINI_API_URL.format(model=self.model, api_key=self.api_key)
        
        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": prompt
                        }
                    ]
                }
            ]
        }
        
        if system_instruction:
            payload["systemInstruction"] = {
                "parts": [
                    {
                        "text": system_instruction
                    }
                ]
            }
            
        if response_mime_type:
            payload["generationConfig"] = {
                "responseMimeType": response_mime_type
            }

        headers = {
            "Content-Type": "application/json"
        }

        max_retries = config.LLM_MAX_RETRIES
        backoff_factor = config.LLM_BACKOFF_FACTOR

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Sending request to Gemini API (Model: {self.model}, Attempt: {attempt}/{max_retries})")
                response = requests.post(url, json=payload, headers=headers, timeout=30)
                
                # Check status code
                if response.status_code == 200:
                    res_json = response.json()
                    try:
                        text = res_json["candidates"][0]["content"]["parts"][0]["text"]
                        return text
                    except (KeyError, IndexError) as e:
                        logger.error(f"Failed to parse text response from API json. Response: {res_json}. Error: {e}")
                        raise RuntimeError("Invalid response structure from Gemini API.")
                
                # Handle error status codes
                logger.warning(
                    f"Gemini API returned status code {response.status_code}. "
                    f"Response: {response.text}"
                )
                if response.status_code in [429, 500, 503]:
                    # These are transient errors worth retrying
                    pass
                else:
                    # Non-transient errors (e.g. 400 Bad Request, 403 Forbidden)
                    response.raise_for_status()

            except requests.RequestException as e:
                logger.warning(f"Network error on attempt {attempt}: {e}")
                if attempt == max_retries:
                    raise

            # Wait with exponential backoff + jitter
            sleep_time = (backoff_factor ** attempt) + random.uniform(0.1, 1.0)
            logger.info(f"Sleeping for {sleep_time:.2f}s before retrying...")
            time.sleep(sleep_time)

        raise RuntimeError(f"Failed to get a response from Gemini API after {max_retries} attempts.")
