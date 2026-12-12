"""
Bot, System, Worker & Storage Statistics Formatter
"""

import os
import shutil
import time
import psutil

from .config import BOT_START_TIME, DDL_STORAGE_DIR, MAX_WORKERS, WORK_DIR
from .database import db
from .queue_manager import queue_manager
from .storage import s3_is_configured
from .utils import humanbytes, time_formatter


def build_stats_text() -> str:
    uptime = time_formatter(time.time() - BOT_START_TIME)
    counts = db.count_by_status()
    cpu = psutil.cpu_percent(interval=0.1)
    vm = psutil.virtual_memory()
    disk = shutil.disk_usage(WORK_DIR)
    ddl_disk = sum(
        os.path.getsize(os.path.join(dp, f))
        for dp, _, fns in os.walk(DDL_STORAGE_DIR)
        for f in fns
    )

    return (
        "📊 **ENCODERXPRO System & Bot Statistics**\n\n"
        f"**Bot Uptime:** `{uptime}`\n"
        f"**Worker Pool:** `{queue_manager.active_count()} / {MAX_WORKERS}` active slots\n\n"
        "**Task Counts:**\n"
        f"• Completed: `{counts.get('COMPLETED', 0)}`\n"
        f"• Active (DL/Enc/Up): `{counts.get('DOWNLOADING', 0) + counts.get('ENCODING', 0) + counts.get('UPLOADING', 0)}`\n"
        f"• Queued: `{counts.get('QUEUED', 0)}`\n"
        f"• Failed: `{counts.get('FAILED', 0)}` | Cancelled: `{counts.get('CANCELLED', 0)}` | Interrupted: `{counts.get('INTERRUPTED', 0)}`\n\n"
        "**System Resources:**\n"
        f"• CPU Usage: `{cpu:.1f}%`\n"
        f"• RAM Usage: `{vm.percent:.1f}%` (`{humanbytes(vm.used)} / {humanbytes(vm.total)}`)\n"
        f"• Disk Free: `{humanbytes(disk.free)} / {humanbytes(disk.total)}`\n"
        f"• Local DDL Cache: `{humanbytes(ddl_disk)}`\n"
        f"• External S3 Storage: `{'Configured' if s3_is_configured() else 'Not Configured'}`"
    )
