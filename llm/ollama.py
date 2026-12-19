import logging
from typing import Optional

from langchain_ollama import ChatOllama
import config
from llm.base import LLMProvider

logger = logging.getLogger("llm.ollama")

class OllamaProvider(LLMProvider):
    """
    Ollama LLM Provider using langchain-ollama.
    """
    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None):
        self.base_url = base_url or config.OLLAMA_BASE_URL
        self.model = model or config.OLLAMA_MODEL
        logger.info(f"Initializing ChatOllama with base_url={self.base_url}, model={self.model}")
        
        # Instantiate ChatOllama
        self.llm = ChatOllama(
            base_url=self.base_url,
            model=self.model,
            temperature=config.TEMPERATURE,
            num_predict=config.MAX_TOKENS,
        )

    def generate(
        self, 
        prompt: str, 
        system_instruction: Optional[str] = None, 
        response_mime_type: Optional[str] = None
    ) -> str:
        """
        Sends generation request to Ollama using LangChain's ChatOllama model.
        """
        messages = []
        if system_instruction:
            messages.append(("system", system_instruction))
        messages.append(("user", prompt))
        
        try:
            logger.info(f"Invoking ChatOllama (Model: {self.model})")
            response = self.llm.invoke(messages)
            return response.content
        except Exception as e:
            logger.error(f"Error calling ChatOllama: {e}")
            raise

    def get_chat_model(self):
        """
        Returns the underlying ChatOllama instance for LangChain operations.
        """
        return self.llm

    def stream(self, prompt: str, system_instruction: Optional[str] = None):
        """
        Streams response chunks from ChatOllama.
        """
        messages = []
        if system_instruction:
            messages.append(("system", system_instruction))
        messages.append(("user", prompt))
        
        try:
            logger.info(f"Streaming ChatOllama (Model: {self.model})")
            for chunk in self.llm.stream(messages):
                yield chunk.content
        except Exception as e:
            logger.error(f"Error streaming ChatOllama: {e}")
            raise
