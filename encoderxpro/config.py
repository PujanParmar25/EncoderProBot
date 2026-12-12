"""
ENCODERXPRO Configuration
Loads environment variables and defines system, encoding, and storage limits.
"""

import os
import time
from dotenv import load_dotenv

BOT_START_TIME = time.time()

if os.path.exists("config.env"):
    load_dotenv("config.env")
elif os.path.exists(".env"):
    load_dotenv(".env")

# Telegram API & Bot Credentials
API_ID = int(os.environ.get("API_ID", "0") or 0)
API_HASH = os.environ.get("API_HASH", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
SESSION_NAME = os.environ.get("SESSION_NAME", "ENCODERXPRO").strip()

# Optional Telegram Premium User Session (for 2GB-4GB Telegram uploads)
USER_SESSION = os.environ.get("USER_SESSION", "").strip()

# Owner & Channels (Numeric IDs only)
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)
DATABASE_CHANNEL_ID = int(os.environ.get("DATABASE_CHANNEL_ID", "0") or 0)

# Working & Persistent Storage Directories
WORK_DIR = os.path.abspath(os.environ.get("WORK_DIR", "workdir"))
TASKS_DIR = os.path.join(WORK_DIR, "tasks")
DDL_STORAGE_DIR = os.path.join(WORK_DIR, "ddl_files")
LOGS_DIR = os.path.join(WORK_DIR, "logs")
DB_PATH = os.path.abspath(os.environ.get("DB_PATH", os.path.join(WORK_DIR, "encoderxpro.db")))

for _d in (WORK_DIR, TASKS_DIR, DDL_STORAGE_DIR, LOGS_DIR):
    os.makedirs(_d, exist_ok=True)

# Size Thresholds & Upload Limits
TG_MAX_BOT_SIZE = 2 * 1024 * 1024 * 1024          # 2 GiB standard Telegram Bot API limit
TG_MAX_PREMIUM_SIZE = 4 * 1024 * 1024 * 1024      # 4 GiB Telegram Premium limit
LARGE_FILE_THRESHOLD = int(os.environ.get("LARGE_FILE_THRESHOLD", str(TG_MAX_PREMIUM_SIZE)))
PART_SPLIT_SIZE = int(os.environ.get("PART_SPLIT_SIZE", str(1900 * 1024 * 1024)))  # 1.9 GiB safe TG part size

# Concurrency & Resource Limits (up to 15 simultaneous workers)
MAX_WORKERS = max(1, min(15, int(os.environ.get("MAX_WORKERS", "4"))))
MAX_CPU_PERCENT = float(os.environ.get("MAX_CPU_PERCENT", "95.0"))
MAX_RAM_PERCENT = float(os.environ.get("MAX_RAM_PERCENT", "90.0"))
MIN_FREE_DISK_GB = float(os.environ.get("MIN_FREE_DISK_GB", "2.0"))

# Built-in HTTP DDL Server (supports HTTP Range requests)
ENABLE_DDL_SERVER = os.environ.get("ENABLE_DDL_SERVER", "true").lower() in ("true", "1", "yes")
DDL_HOST = os.environ.get("DDL_HOST", "0.0.0.0").strip()
DDL_PORT = int(os.environ.get("DDL_PORT", "8080"))
DDL_BASE_URL = os.environ.get("DDL_BASE_URL", f"http://localhost:{DDL_PORT}").strip().rstrip("/")

# Optional S3-Compatible External Object Storage (Cloudflare R2, AWS S3, Backblaze B2, MinIO, Wasabi)
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "").strip()
S3_BUCKET = os.environ.get("S3_BUCKET", "").strip()
S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "").strip()
S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "").strip()
S3_REGION = os.environ.get("S3_REGION", "auto").strip()
S3_PUBLIC_URL = os.environ.get("S3_PUBLIC_URL", "").strip().rstrip("/")

# Optional Google Drive Storage
DRIVE_DIR = os.environ.get("DRIVE_DIR", "").strip()
INDEX_URL = os.environ.get("INDEX_URL", "").strip().rstrip("/")

# Default Metadata
DEFAULT_META_TITLE = os.environ.get("DEFAULT_META_TITLE", "Encoded by ENCODERXPRO").strip()
DEFAULT_META_AUTHOR = os.environ.get("DEFAULT_META_AUTHOR", "ENCODERXPRO").strip()

VIDEO_MIMETYPES = {
    "video/x-flv",
    "video/mp4",
    "application/x-mpegURL",
    "video/MP2T",
    "video/3gpp",
    "video/quicktime",
    "video/x-msvideo",
    "video/x-ms-wmv",
    "video/x-matroska",
    "video/webm",
    "video/x-m4v",
    "video/mpeg",
}
