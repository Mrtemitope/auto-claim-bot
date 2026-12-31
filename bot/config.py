import os
import re
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent.parent.resolve()
load_dotenv(BASE_DIR / ".env", override=True)

LOGIN_URL = os.getenv("LOGIN_URL", "")
BOT_USERNAME = os.getenv("BOT_USERNAME", "")
BOT_PASSWORD = os.getenv("BOT_PASSWORD", "")
TARGET_URL = os.getenv("TARGET_URL", "")
DEEPL_API_KEY = os.getenv("DEEPL_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
XAI_API_KEY = os.getenv("XAI_API_KEY", "")
XAI_MODEL = os.getenv("XAI_MODEL", "grok-4.3")

CLAIM_BUTTON_SELECTOR = os.getenv(
    "CLAIM_BUTTON_SELECTOR",
    "button:has-text('Claim'), button:has-text('claim'), button:has-text('CLAIM'), [role='button']:has-text('Claim'), a:has-text('Claim')"
)

CLAIM_SUCCESS_SELECTOR = os.getenv(
    "CLAIM_SUCCESS_SELECTOR",
    "[role='alert'], .toast, .notification, .success, text=Claimed"
)

JOB_DESCRIPTION_SELECTOR = os.getenv(
    "JOB_DESCRIPTION_SELECTOR",
    ".job-description, .description, [data-job-description], .offer-details"
)

WAIT_AFTER_CLAIM = int(os.getenv("WAIT_AFTER_CLAIM", "5"))
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "2"))
PAGE_LOAD_TIMEOUT = int(os.getenv("PAGE_LOAD_TIMEOUT", "30000"))

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

USER_DATA_DIR = os.getenv("USER_DATA_DIR", str(BASE_DIR / "data" / "browser"))
LOG_DIR = os.getenv("LOG_DIR", str(BASE_DIR / "logs"))

Path(USER_DATA_DIR).mkdir(parents=True, exist_ok=True)
Path(LOG_DIR).mkdir(parents=True, exist_ok=True)

# Scoring editor scroll: wait for virtualized rows to mount (milliseconds).
SCORING_SCROLL_PAUSE_MS = int(os.getenv("SCORING_SCROLL_PAUSE_MS", "8000"))
SCORING_WINDOW_MAX_SEQ_GAP = int(os.getenv("SCORING_WINDOW_MAX_SEQ_GAP", "25"))
SCORING_SCROLL_MAX_ROUNDS = int(os.getenv("SCORING_SCROLL_MAX_ROUNDS", "3"))
QA_SEGMENT_LOAD_MS = int(os.getenv("QA_SEGMENT_LOAD_MS", "8000"))
# Review-first scoring (python -m bot.scoring).
SCORING_DIR = os.getenv("SCORING_DIR", str(BASE_DIR / "data" / "scoring"))
SCORING_REASONING_EFFORT = os.getenv("SCORING_REASONING_EFFORT", "medium")
SCORING_CONCURRENCY = int(os.getenv("SCORING_CONCURRENCY", "4"))
SCORING_MAX_TOKENS = int(os.getenv("SCORING_MAX_TOKENS", "6000"))
SCORING_LOAD_WAIT_MS = int(os.getenv("SCORING_LOAD_WAIT_MS", "5000"))  # per scroll step
SCORING_CHECK_MODEL = os.getenv("SCORING_CHECK_MODEL", "").strip()
SCORING_STRICT_SPACING = os.getenv("SCORING_STRICT_SPACING", "false").lower() == "true"
# When true, the main loop snapshots and drafts scoring jobs. It never writes to them.
SCORING_AUTO_DRAFT = os.getenv("SCORING_AUTO_DRAFT", "false").lower() == "true"
