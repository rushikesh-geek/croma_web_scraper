"""Central configuration for the Croma LED TV scraper."""

import os

# Target catalog configuration (Category 392 = LED TVs on Croma)
BASE_WEB_URL = "https://www.croma.com"
BASE_API_URL = "https://api.croma.com"
LED_TV_CATEGORY_CODE = "392"
CATALOG_PAGE_URL = f"{BASE_WEB_URL}/televisions-accessories/led-tvs/c/{LED_TV_CATEGORY_CODE}"
CATALOG_API_URL = f"{BASE_API_URL}/searchservices/v1/category/{LED_TV_CATEGORY_CODE}"
WARMUP_URL = f"{BASE_WEB_URL}/robots.txt"
DEFAULT_CHANNEL_CODE = os.getenv("CROMA_CHANNEL_CODE", "400049")

# HTTP client settings
REQUEST_TIMEOUT = int(os.getenv("CROMA_REQUEST_TIMEOUT", "20"))
MAX_RETRIES = int(os.getenv("CROMA_MAX_RETRIES", "3"))
RETRY_BACKOFF_SECONDS = float(os.getenv("CROMA_RETRY_BACKOFF", "1.5"))
REQUEST_DELAY_SECONDS = float(os.getenv("CROMA_REQUEST_DELAY", "0.25"))
DEFAULT_WORKERS = int(os.getenv("CROMA_WORKERS", "3"))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": BASE_WEB_URL,
    "Referer": f"{BASE_WEB_URL}/",
    "sec-ch-ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}

# MongoDB settings
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "croma_led_tv_db")
MONGO_COLLECTION_NAME = os.getenv("MONGO_COLLECTION_NAME", "led_tv_products")

# Output & logging paths
LOG_DIR = os.getenv("CROMA_LOG_DIR", "logs")
LOG_FILE = os.path.join(LOG_DIR, "scraper.log")
DEFAULT_EXPORT_FILE = "sample_output.json"
