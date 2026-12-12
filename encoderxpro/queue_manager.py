"""
Concurrent Task Queue & Worker Pool (up to 15 simultaneous workers)
Enforces CPU/RAM/disk backpressure, isolated per-task temp directories,
and cleanup ONLY after storage confirmation succeeds.
"""

import asyncio
import logging
import os
import shutil
import time
import psutil

from .config import (
    MAX_CPU_PERCENT,
    MAX_RAM_PERCENT,
    MAX_WORKERS,
    MIN_FREE_DISK_GB,
    TASKS_DIR,
)
from .database import db
from .downloader import download_ddl, download_telegram_media
from .encoding import build_ffmpeg_command, run_ffmpeg_encode, validate_encoding_settings
from .mediainfo import probe_media
from .metadata import build_output_filename
from .storage import deliver_output
from .utils import humanbytes

logger = logging.getLogger("ENCODERXPRO")


def check_system_resources() -> tuple[bool, str]:
    cpu = psutil.cpu_percent(interval=0.1)
    ram = psutil.virtual_memory().percent
    free_gb = shutil.disk_usage(TASKS_DIR).free / (1024 ** 3)
    if free_gb < MIN_FREE_DISK_GB:
        return False, f"Low disk space ({free_gb:.2f} GB free < {MIN_FREE_DISK_GB:.2f} GB)"
    if ram > MAX_RAM_PERCENT:
        return False, f"High RAM usage ({ram:.1f}% > {MAX_RAM_PERCENT:.1f}%)"
    if cpu > MAX_CPU_PERCENT:
        return False, f"High CPU load ({cpu:.1f}% > {MAX_CPU_PERCENT:.1f}%)"
    return True, "OK"


class QueueManager:
    def __init__(self):
        self.semaphore = asyncio.Semaphore(MAX_WORKERS)
        self.active_tasks: dict[str, asyncio.Task] = {}
        self.cancel_events: dict[str, asyncio.Event] = {}

    def active_count(self) -> int:
        return sum(1 for t in self.active_tasks.values() if not t.done())

    def cancel_task(self, task_id: str) -> bool:
        ev = self.cancel_events.get(task_id)
        if ev:
            ev.set()
            return True
        return False

    def enqueue(self, task_id: str, bot_client, user_client, source_message=None, status_message=None):
        if task_id in self.active_tasks and not self.active_tasks[task_id].done():
            return
        cancel_ev = asyncio.Event()
        self.cancel_events[task_id] = cancel_ev
        db.update_task(task_id, status="QUEUED", stage="Waiting for Worker")
        t = asyncio.create_task(
            self._run_worker(task_id, bot_client, user_client, source_message, status_message, cancel_ev)
        )
        self.active_tasks[task_id] = t

    async def _update_status_msg(self, status_message, text: str, last_edit: list[float], force: bool = False):
        if not status_message:
            return
        now = time.time()
        if not force and (now - last_edit[0] < 3.5):
            return
        last_edit[0] = now
        try:
            await status_message.edit_text(text)
        except Exception:
            pass

    async def _run_worker(self, task_id: str, bot_client, user_client, source_message, status_message, cancel_ev: asyncio.Event):
        task_dir = os.path.join(TASKS_DIR, task_id)
        os.makedirs(task_dir, exist_ok=True)
        last_edit = [0.0]

        async with self.semaphore:
            try:
                # Wait briefly if system is under heavy CPU/RAM/Disk backpressure
                for _ in range(12):
                    if cancel_ev.is_set():
                        raise asyncio.CancelledError("Task cancelled.")
                    ok, reason = check_system_resources()
                    if ok:
                        break
                    db.update_task(task_id, status="QUEUED", stage=f"Backpressure: {reason}")
                    await self._update_status_msg(
                        status_message, f"⏳ **Task `{task_id}` Paused (Backpressure)**\n{reason}", last_edit
                    )
                    await asyncio.sleep(5)

                task_row = db.get_task(task_id)
                if not task_row:
                    return
                settings = task_row["settings"]
                owner_id = task_row["owner_id"]

                # 1. Download
                db.update_task(task_id, status="DOWNLOADING", stage="Downloading Input")
                input_path = os.path.join(task_dir, f"input_{task_row['input_name']}")

                async def _dl_prog(done: int, total: int, speed: float):
                    pct = (done / total * 100.0) if total else 0.0
                    db.update_task(task_id, progress=pct)
                    await self._update_status_msg(
                        status_message,
                        f"⬇️ **Downloading** `{task_id}`\nProgress: `{pct:.1f}%` ({humanbytes(done)} / {humanbytes(total)})\nSpeed: `{humanbytes(speed)}/s`",
                        last_edit,
                    )

                if task_row["source_type"] == "ddl":
                    await download_ddl(task_row["input_url"], input_path, on_progress=_dl_prog, cancel_event=cancel_ev)
                else:
                    await download_telegram_media(bot_client, source_message, input_path, on_progress=_dl_prog, cancel_event=cancel_ev)

                # 2. Inspect with FFprobe
                probe_data = await probe_media(input_path)
                total_duration = float((probe_data.get("format") or {}).get("duration") or 0.0)
                ok_cfg, cfg_notes = validate_encoding_settings(settings, probe_data)
                if not ok_cfg:
                    raise ValueError("; ".join(cfg_notes))

                # 3. Encode
                out_filename = build_output_filename(task_row["input_name"], settings)
                output_path = os.path.join(task_dir, out_filename)
                progress_file = os.path.join(task_dir, "ffmpeg_progress.txt")
                cmd = build_ffmpeg_command(input_path, output_path, settings, probe_data, progress_file=progress_file)

                db.update_task(task_id, status="ENCODING", stage="Encoding Video", progress=0.0)

                async def _enc_prog(pct: float, speed: str, fps: str):
                    db.update_task(task_id, progress=pct)
                    await self._update_status_msg(
                        status_message,
                        f"⚙️ **Encoding** `{task_id}`\nFile: `{out_filename}`\nProgress: `{pct:.1f}%` | Speed: `{speed}` | FPS: `{fps}`",
                        last_edit,
                    )

                await run_ffmpeg_encode(cmd, progress_file, total_duration, on_progress=_enc_prog, cancel_event=cancel_ev)

                if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                    raise RuntimeError("Encoded output file is missing or empty.")

                # 4. Upload / Deliver (Do NOT delete encoded output before storage confirmation)
                out_size = os.path.getsize(output_path)
                db.update_task(task_id, status="UPLOADING", stage="Delivering Output", output_path=output_path, output_size=out_size)
                await self._update_status_msg(
                    status_message,
                    f"📤 **Uploading / Storing** `{task_id}`\nFile: `{out_filename}` ({humanbytes(out_size)})",
                    last_edit,
                    force=True,
                )

                async def _up_prog(done: int, total: int):
                    pct = (done / total * 100.0) if total else 0.0
                    db.update_task(task_id, progress=pct)
                    await self._update_status_msg(
                        status_message,
                        f"📤 **Uploading / Storing** `{task_id}`\nFile: `{out_filename}`\nProgress: `{pct:.1f}%` ({humanbytes(done)} / {humanbytes(total)})",
                        last_edit,
                    )

                caption = f"**{out_filename}**\n• Size: `{humanbytes(out_size)}`\n• Task: `{task_id}`"
                storage_res = await deliver_output(
                    task_id=task_id,
                    file_path=output_path,
                    settings=settings,
                    caption=caption,
                    temp_dir=task_dir,
                    bot_client=bot_client,
                    user_client=user_client,
                    owner_id=owner_id,
                    on_progress=_up_prog,
                )

                # 5. Mark Completed ONLY after storage confirmation
                db.update_task(
                    task_id,
                    status="COMPLETED",
                    stage="Done",
                    progress=100.0,
                    delivery_method=storage_res.method,
                    delivery_ref=storage_res.primary_ref,
                )

                await self._update_status_msg(
                    status_message,
                    f"✅ **Task Completed** `{task_id}`\n"
                    f"• File: `{out_filename}` (`{humanbytes(out_size)}`)\n"
                    f"• Delivery: `{storage_res.method}`\n"
                    f"• Reference: {storage_res.primary_ref}\n"
                    f"• {storage_res.extra_note}",
                    last_edit,
                    force=True,
                )

                # Safe cleanup after storage confirmation
                shutil.rmtree(task_dir, ignore_errors=True)

            except asyncio.CancelledError:
                db.update_task(task_id, status="CANCELLED", stage="Cancelled by Owner")
                await self._update_status_msg(status_message, f"🛑 **Task `{task_id}` Cancelled.**", last_edit, force=True)
                shutil.rmtree(task_dir, ignore_errors=True)
            except Exception as e:
                logger.exception(f"Task {task_id} failed")
                db.update_task(task_id, status="FAILED", stage="Error", error_msg=str(e))
                await self._update_status_msg(
                    status_message, f"❌ **Task `{task_id}` Failed**\n`{str(e)[:400]}`", last_edit, force=True
                )
            finally:
                self.cancel_events.pop(task_id, None)


queue_manager = QueueManager()
