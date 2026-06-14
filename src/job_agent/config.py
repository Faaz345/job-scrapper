"""
Centralised configuration for Job Agent.

Reads settings from environment variables (via .env) and provides
sensible defaults. All modules import from here rather than
hard-coding values.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file from the project root (two levels up from this file)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


# ── Paths ──────────────────────────────────────────────────────────

OUTPUT_DIR: Path = _PROJECT_ROOT / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ── HTTP Defaults ──────────────────────────────────────────────────

DEFAULT_USER_AGENT: str = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

REQUEST_TIMEOUT: int = 30  # seconds
RETRY_ATTEMPTS: int = 3
RETRY_BACKOFF: float = 2.0  # exponential backoff multiplier


# ── Rate Limiting ──────────────────────────────────────────────────

# Polite delay between consecutive page requests (seconds)
PAGE_DELAY: float = float(os.getenv("JOB_AGENT_PAGE_DELAY", "2.5"))

# Maximum pages to scrape for paginated sources (Naukri)
MAX_PAGES: int = int(os.getenv("JOB_AGENT_MAX_PAGES", "3"))

# Naukri browser mode. Headless requires installed Google Chrome; the scraper
# falls back to bundled Chromium if Chrome is unavailable.
NAUKRI_HEADLESS: bool = os.getenv("JOB_AGENT_NAUKRI_HEADLESS", "").lower() in {
    "1",
    "true",
    "yes",
}


# ── API Keys ───────────────────────────────────────────────────────

FIRECRAWL_API_KEY: str = os.getenv("FIRECRAWL_API_KEY", "")

# Optional NLP layer for --ai mode. DeepSeek exposes an OpenAI-compatible
# chat completions API, so these settings are intentionally configurable.
DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")


# ── Scraper Registry ──────────────────────────────────────────────

# Valid source identifiers (used for --sources CLI filter)
VALID_SOURCES: set[str] = {"naukri", "remoteok", "wellfound"}


# ── Logging ────────────────────────────────────────────────────────

LOG_LEVEL: str = os.getenv("JOB_AGENT_LOG_LEVEL", "INFO").upper()
