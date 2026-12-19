"""
Central configuration for the Reddit Multi-Project Automation System.

All values are pulled from environment variables (configured in .env) so that
credentials never get hard-coded into the repo.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# --- Google Sheets -----------------------------------------------------
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv(
    "GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/service_account.json"
)
SPREADSHEET_ID = os.getenv("SPREADSHEET_ID", "")

# Suffix used to find the matching "Research" sheet for a project.
# "SEO Digital Marketing" -> "SEO Digital Marketing Research"
RESEARCH_SHEET_SUFFIX = " Research"

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
SELENIUM_IMPLICIT_WAIT = 8  # seconds
SELENIUM_PAGE_LOAD_TIMEOUT = 30  # seconds

# --- Input / Research sheet columns --------------------------------------
INPUT_COLUMNS = ["ID", "Keyword", "Status", "Last Run", "Notes"]

RESEARCH_COLUMNS = [
    "Query ID",
    "Keyword",
    "Sub reddit",
    "Post Title",
    "Post Content",
    "Answer",
    "Approved",
    "Reddit URL",
    "Is Posted",
    "Answer URL",
    "Search Timestamp",
    "Last Updated",
    "Status",
    "Notes",
]

STATUS_PENDING = "Pending"
STATUS_GENERATED = "generated"
STATUS_RUNNING = "Running"
STATUS_FOUND = "Question Found"
STATUS_CREATED = "Question Created"
STATUS_FETCHED = "fetched"
STATUS_PROCESSING = "Processing"
STATUS_COMPLETED = "Completed"
STATUS_NO_MATCH = "No Match"
STATUS_ERROR = "Error"
STATUS_SKIP = "Skip"

# --- LLM Provider Settings ------------------------------------------------
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_SECONDARY_API_KEY = os.getenv("GROQ_SECONDARY_API_KEY", "").strip()
GROQ_ENABLED = os.getenv("GROQ_ENABLED", "true" if GROQ_API_KEY else "false").lower() == "true"
GROQ_API_BASE = os.getenv("GROQ_API_BASE", "https://api.groq.com/openai/v1").rstrip("/")
GROQ_MODELS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
GROQ_MAX_COMPLETION_TOKENS = int(os.getenv("GROQ_MAX_COMPLETION_TOKENS", "1024"))
GROQ_TPM = int(os.getenv("GROQ_TPM", "8000"))
GROQ_TPD = int(os.getenv("GROQ_TPD", "200000"))
GROQ_RPM = int(os.getenv("GROQ_RPM", "30"))
GROQ_RPD = int(os.getenv("GROQ_RPD", "1000"))
GROQ_USAGE_FILE = os.getenv("GROQ_USAGE_FILE", "logs/groq_usage.json")
GROQ_TIMEOUT_SEC = float(os.getenv("GROQ_TIMEOUT_SEC", "45"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Use gemini-3.5-flash as default configuration
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip()
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

# Ollama settings
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip()
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:0.5b").strip()   
TEMPERATURE = float(os.getenv("TEMPERATURE", "0.5"))
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "1024"))
STREAMING = os.getenv("STREAMING", "false").lower() == "true"

LLM_MAX_RETRIES = 3
LLM_BACKOFF_FACTOR = 2

# --- Selenium Settings ----------------------------------------------------
SELENIUM_MAX_RETRIES = int(os.getenv("SELENIUM_MAX_RETRIES", "3"))

# --- Prompt Settings ------------------------------------------------------
PROMPT_FILTER_AND_ANSWER_PATH = os.getenv("PROMPT_FILTER_AND_ANSWER_PATH", "prompts/filter_and_answer.txt")
REDDIT_COOKIES_FILE = os.getenv("REDDIT_COOKIES_FILE", "credentials/reddit_cookies.pkl")

# --- Answer Validation Settings -------------------------------------------
ANSWER_MIN_LEN = 50
REMOVE_MARKDOWN_FROM_ANSWERS = True

# --- Batch Settings -------------------------------------------------------
KEYWORD_BATCH_SIZE = 3
ANSWER_BATCH_SIZE = 3

# --- Post Answers Emulation Settings --------------------------------------
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "12"))
TYPE_MIN_DELAY = float(os.getenv("TYPE_MIN_DELAY", "0.27"))  # ~45 WPM
TYPE_MAX_DELAY = float(os.getenv("TYPE_MAX_DELAY", "0.40"))  # ~30 WPM
TYPO_CHANCE = float(os.getenv("TYPO_CHANCE", "0.06"))
CORRECTION_DELAY = float(os.getenv("CORRECTION_DELAY", "0.35"))
POST_MAX_RETRIES = int(os.getenv("POST_MAX_RETRIES", "3"))

# --- Inter-Post Cooldown & Feed Browsing Settings -------------------------
INTER_POST_MIN_COOLDOWN_SEC = int(os.getenv("INTER_POST_MIN_COOLDOWN_SEC", "1200"))  # 20 minutes
INTER_POST_MAX_COOLDOWN_SEC = int(os.getenv("INTER_POST_MAX_COOLDOWN_SEC", "2400"))  # 40 minutes
FEED_BROWSE_MIN_DURATION_SEC = int(os.getenv("FEED_BROWSE_MIN_DURATION_SEC", "120"))  # 2 minutes
FEED_BROWSE_MAX_DURATION_SEC = int(os.getenv("FEED_BROWSE_MAX_DURATION_SEC", "240"))  # 4 minutes

# --- Runtime Directories --------------------------------------------------
LOGS_DIR = "logs"
COOKIES_DIR = "cookies"
REPORTS_DIR = "reports"
BACKUPS_DIR = "backups"
TEMP_DIR = "temp"
SCREENSHOTS_DIR = "screenshots"
CREDENTIALS_DIR = "credentials"
