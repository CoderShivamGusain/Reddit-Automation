import logging
import config
from llm.base import LLMProvider
from llm.gemini import GeminiProvider
from llm.ollama import OllamaProvider

logger = logging.getLogger("llm.factory")

def get_llm_provider() -> LLMProvider:
    """
    Instantiates and returns the configured LLM provider.
    """
    provider_name = config.LLM_PROVIDER.lower().strip()
    logger.info(f"Resolving LLM Provider: '{provider_name}'")
    
    if provider_name == "gemini":
        return GeminiProvider()
    elif provider_name == "ollama":
        return OllamaProvider()
    else:
        raise ValueError(
            f"Unsupported LLM provider: '{provider_name}'. "
            "Supported providers: ['gemini', 'ollama']"
        )
