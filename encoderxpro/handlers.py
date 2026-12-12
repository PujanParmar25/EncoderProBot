"""
Pyrogram Command, Media, DDL URL, and Interactive Callback Handlers
Strict OWNER_ID-only access control for all bot operations.
"""

import logging
import os
import re
import shutil
import sys
import tempfile

from pyrogram import Client, filters
from pyrogram.types import CallbackQuery, Message

from .auth import is_authorized, is_owner
from .config import DDL_STORAGE_DIR, LOGS_DIR, TASKS_DIR
from .database import db, default_task_settings
from .downloader import inspect_ddl_url
from .keyboards import (
    ASPECT_OPTIONS,
    AUDIO_BITRATE_OPTIONS,
    AUDIO_CODEC_OPTIONS,
    BITS_OPTIONS,
    CHANNEL_OPTIONS,
    CODEC_OPTIONS,
    EXT_OPTIONS,
    FPS_OPTIONS,
    PRESET_OPTIONS,
    QUALITY_OPTIONS,
    REFRAME_OPTIONS,
    SAMPLE_RATE_OPTIONS,
    TG_TYPE_OPTIONS,
    TUNE_OPTIONS,
    UPLOAD_AS_OPTIONS,
    back_home_keyboard,
    crf_picker_keyboard,
    cycle_option,
    stage1_video_keyboard,
    stage1_video_text,
    stage2_audio_keyboard,
    stage2_audio_text,
    stage3_metadata_keyboard,
    stage3_metadata_text,
    stage4_extras_keyboard,
    stage4_extras_text,
    start_keyboard,
)
from .mediainfo import format_mediainfo_html, format_mediainfo_text, probe_media
from .queue_manager import queue_manager
from .stats import build_stats_text
from .telegraph import publish_mediainfo_telegraph
from .utils import generate_task_id, humanbytes, sanitize_filename, sanitize_metadata, validate_ddl_url

logger = logging.getLogger("ENCODERXPRO")

URL_REGEX = re.compile(r"https?://[^\s]+", re.IGNORECASE)

# Stores in-memory references to Telegram media messages and pending metadata text prompts
SOURCE_MESSAGES: dict[str, Message] = {}
PENDING_META_INPUT: dict[int, tuple[str, str, Message]] = {}  # user_id -> (task_id, field, config_message)

HELP_TEXT = (
    "📕 **ENCODERXPRO Owner Guide**\n\n"
    "**How to Encode:**\n"
    "1. Send any **Video / MKV / MP4 Document**, or paste a **Direct Download Link (DDL URL)**.\n"
    "2. Configure **Video**, **Audio**, **Metadata** (File Name, Title, Author, Video Stream, Audio/Sub Prefix & Suffix), and **Output**.\n"
    "3. Press **PROCEED** to start encoding.\n\n"
    "**Owner Commands:**\n"
    "• `/start` — Main greeting & menu\n"
    "• `/mediainfo` — Reply to a video or pass a DDL URL for full FFprobe report\n"
    "• `/queue` — View active & queued tasks\n"
    "• `/cancel <task_id>` — Cancel a running/queued task\n"
    "• `/stats` — System, worker & storage stats\n"
    "• `/clean` / `/clear` — Clean temporary task files & DDL cache\n"
    "• `/logs` — Fetch bot log file\n"
    "• `/restart` — Restart the bot process\n"
    "• `/addauth <id>` / `/rmauth <id>` — Grant/revoke authorized user\n"
    "• `/addsudo <id>` / `/rmsudo <id>` — Grant/revoke sudo user"
)


def _render_stage(task_id: str, stage_num: int):
    t = db.get_task(task_id)
    if not t:
        return "Task not found.", None
    cfg = t["settings"]
    name = t["input_name"]
    if stage_num == 1:
        return stage1_video_text(task_id, name, cfg), stage1_video_keyboard(task_id, cfg)
    if stage_num == 2:
        return stage2_audio_text(task_id, name, cfg), stage2_audio_keyboard(task_id, cfg)
    if stage_num == 3:
        return stage3_metadata_text(task_id, name, cfg), stage3_metadata_keyboard(task_id)
    return stage4_extras_text(task_id, name, cfg), stage4_extras_keyboard(task_id, cfg)


def register_handlers(app: Client, user_client=None):
    @app.on_message(filters.command("start") & filters.private)
    async def cmd_start(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            await message.reply_text("🔒 **Access Denied.** This is a private personal bot.")
            return
        await message.reply_text(
            "👋🏻 **HELLO OWNER**\n\n"
            "Send a **Video/Document** or a **Direct Download Link (DDL URL)** to begin encoding.",
            reply_markup=start_keyboard(),
        )

    @app.on_message(filters.command("help") & filters.private)
    async def cmd_help(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return
        await message.reply_text(HELP_TEXT, reply_markup=back_home_keyboard())

    @app.on_message(filters.command("stats") & filters.private)
    async def cmd_stats(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return
        await message.reply_text(build_stats_text(), reply_markup=back_home_keyboard())

    @app.on_message(filters.command("queue") & filters.private)
    async def cmd_queue(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return
        tasks = db.list_tasks(limit=15)
        if not tasks:
            await message.reply_text("📭 **Queue is empty.**")
            return
        lines = ["📋 **Recent & Active Tasks:**\n"]
        for t in tasks:
            lines.append(
                f"• `{t['task_id']}` — **{t['status']}** ({t['stage']} {t['progress']:.0f}%)\n  `{t['input_name']}`"
            )
        await message.reply_text("\n".join(lines))

    @app.on_message(filters.command("cancel") & filters.private)
    async def cmd_cancel(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply_text("Usage: `/cancel <task_id>`")
            return
        tid = parts[1].strip().upper()
        if queue_manager.cancel_task(tid):
            await message.reply_text(f"🛑 Cancellation requested for `{tid}`.")
        else:
            await message.reply_text(f"Task `{tid}` is not currently running.")

    @app.on_message(filters.command(["clean", "clear"]) & filters.private)
    async def cmd_clean(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_owner(uid):
            return
        removed = 0
        for d in (TASKS_DIR, DDL_STORAGE_DIR):
            for entry in os.listdir(d):
                if entry in queue_manager.active_tasks and not queue_manager.active_tasks[entry].done():
                    continue
                p = os.path.join(d, entry)
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
                removed += 1
        await message.reply_text(f"🧹 Cleaned `{removed}` temporary/cached items.")

    @app.on_message(filters.command("logs") & filters.private)
    async def cmd_logs(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_owner(uid):
            return
        log_file = os.path.join(LOGS_DIR, "encoderxpro.log")
        if os.path.exists(log_file) and os.path.getsize(log_file) > 0:
            await message.reply_document(log_file, caption="📄 ENCODERXPRO Logs")
        else:
            await message.reply_text("No log file entries found yet.")

    @app.on_message(filters.command("restart") & filters.private)
    async def cmd_restart(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_owner(uid):
            return
        await message.reply_text("🔄 Restarting ENCODERXPRO...")
        os.execl(sys.executable, sys.executable, "-m", "encoderxpro")

    @app.on_message(filters.command(["addauth", "rmauth", "addsudo", "rmsudo"]) & filters.private)
    async def cmd_auth_manage(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_owner(uid):
            await message.reply_text("🔒 Only OWNER_ID can manage authorized users.")
            return
        parts = message.text.split()
        if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
            await message.reply_text(f"Usage: `/{message.command[0]} <numeric_user_id>`")
            return
        target = int(parts[1])
        cmd = message.command[0].lower()
        if cmd == "addauth":
            db.add_auth_user(target, "auth")
            await message.reply_text(f"✅ Added `{target}` as authorized user.")
        elif cmd == "addsudo":
            db.add_auth_user(target, "sudo")
            await message.reply_text(f"✅ Added `{target}` as sudo user.")
        elif cmd == "rmauth":
            db.remove_auth_user(target, "auth")
            await message.reply_text(f"🗑 Removed `{target}` from auth users.")
        elif cmd == "rmsudo":
            db.remove_auth_user(target, "sudo")
            await message.reply_text(f"🗑 Removed `{target}` from sudo users.")

    @app.on_message(filters.command("mediainfo") & filters.private)
    async def cmd_mediainfo(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return

        status = await message.reply_text("🔍 Inspecting media with FFprobe...")
        tmp_dir = tempfile.mkdtemp(prefix="ex_mi_")
        try:
            parts = message.text.split(maxsplit=1)
            filename = "media"
            if len(parts) > 1 and URL_REGEX.match(parts[1].strip()):
                url = parts[1].strip()
                ok, clean = validate_ddl_url(url)
                if not ok:
                    await status.edit_text(f"❌ Invalid URL: {clean}")
                    return
                info_meta = await inspect_ddl_url(clean)
                filename = info_meta["filename"]
                probe_data = await probe_media(clean)
            elif message.reply_to_message and (message.reply_to_message.video or message.reply_to_message.document):
                rep = message.reply_to_message
                media = rep.video or rep.document
                filename = sanitize_filename(getattr(media, "file_name", None) or "video.mkv")
                local_path = os.path.join(tmp_dir, filename)
                # Stream only first chunk or full file via stream_media
                with open(local_path, "wb") as f:
                    async for chunk in client.stream_media(rep):
                        f.write(chunk)
                        if f.tell() >= 32 * 1024 * 1024 and filename.lower().endswith((".mp4", ".mkv", ".mov")):
                            # Usually moov/header is within first 32MB; if probe fails we can fallback
                            break
                try:
                    probe_data = await probe_media(local_path)
                except Exception:
                    with open(local_path, "wb") as f:
                        async for chunk in client.stream_media(rep):
                            f.write(chunk)
                    probe_data = await probe_media(local_path)
                if getattr(media, "file_size", 0):
                    probe_data.setdefault("format", {})["size"] = str(media.file_size)
            else:
                await status.edit_text("Reply to a video/document with `/mediainfo` or send `/mediainfo <DDL_URL>`.")
                return

            text_report = format_mediainfo_text(probe_data, filename)
            tg_url = await publish_mediainfo_telegraph(f"MediaInfo — {filename}", text_report)

            if tg_url:
                await status.edit_text(
                    f"📄 **MediaInfo:** `{filename}`\n🔗 **Telegraph:** {tg_url}\n\n"
                    f"```text\n{text_report[:1800]}\n```"
                )
            else:
                html_path = os.path.join(tmp_dir, f"{filename}.mediainfo.html")
                with open(html_path, "w", encoding="utf-8") as hf:
                    hf.write(format_mediainfo_html(probe_data, filename))
                await status.edit_text(
                    f"📄 **MediaInfo:** `{filename}` _(Telegraph unreachable; attached full HTML report)_\n\n"
                    f"```text\n{text_report[:2500]}\n```"
                )
                await message.reply_document(html_path, caption=f"Full MediaInfo + Raw JSON: {filename}")
        except Exception as e:
            await status.edit_text(f"❌ MediaInfo failed: `{e}`")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.on_message((filters.video | filters.document) & filters.private)
    async def on_media_upload(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            await message.reply_text("🔒 **Access Denied.**")
            return

        media = message.video or message.document
        mime = (getattr(media, "mime_type", "") or "").lower()
        fname = sanitize_filename(getattr(media, "file_name", None) or "video.mkv")
        is_vid = bool(message.video) or mime.startswith("video/") or fname.lower().endswith(
            (".mkv", ".mp4", ".mov", ".avi", ".webm", ".flv", ".ts", ".m4v")
        )
        if not is_vid:
            await message.reply_text("❌ Unsupported file type. Please send a video file.")
            return

        task_id = generate_task_id()
        cfg = default_task_settings()
        if fname.lower().endswith(".mp4"):
            cfg["ext"] = "MP4"
            cfg["tg_type"] = "Video"
        else:
            cfg["ext"] = "MKV"
            cfg["tg_type"] = "Document"

        SOURCE_MESSAGES[task_id] = message
        db.create_task(
            task_id=task_id,
            owner_id=uid,
            source_type="telegram",
            input_name=fname,
            chat_id=message.chat.id,
            message_id=message.id,
            settings=cfg,
        )

        txt, kb = _render_stage(task_id, 1)
        await message.reply_text(txt, reply_markup=kb)

    @app.on_message(filters.text & filters.private & ~filters.command(
        ["start", "help", "stats", "queue", "cancel", "clean", "clear", "logs", "restart", "addauth", "rmauth", "addsudo", "rmsudo", "mediainfo"]
    ))
    async def on_text_message(client: Client, message: Message):
        uid = message.from_user.id if message.from_user else 0
        if not is_authorized(uid):
            return

        text = (message.text or "").strip()

        # Check if owner is answering a Metadata input prompt
        if uid in PENDING_META_INPUT:
            task_id, field, cfg_msg = PENDING_META_INPUT.pop(uid)
            task_row = db.get_task(task_id)
            if task_row:
                cfg = task_row["settings"]
                cfg[field] = sanitize_filename(text) if field == "meta_filename" else sanitize_metadata(text)
                db.update_task(task_id, settings=cfg)
                st_txt, st_kb = _render_stage(task_id, 3)
                try:
                    await cfg_msg.edit_text(st_txt, reply_markup=st_kb)
                except Exception:
                    await message.reply_text(st_txt, reply_markup=st_kb)
                await message.reply_text(f"✅ Updated `{field}` for `{task_id}`.")
            return

        # Check if text is a Direct Download Link (DDL URL)
        m = URL_REGEX.search(text)
        if not m:
            return
        url = m.group(0)
        status = await message.reply_text("🔗 Validating Direct Download Link...")
        try:
            meta = await inspect_ddl_url(url)
            task_id = generate_task_id()
            cfg = default_task_settings()
            fname = meta["filename"]
            if fname.lower().endswith(".mp4"):
                cfg["ext"] = "MP4"
                cfg["tg_type"] = "Video"
            db.create_task(
                task_id=task_id,
                owner_id=uid,
                source_type="ddl",
                input_name=fname,
                chat_id=message.chat.id,
                message_id=message.id,
                input_url=meta["url"],
                settings=cfg,
            )
            size_str = humanbytes(meta["size"]) if meta["size"] else "Unknown size"
            await status.edit_text(
                f"🔗 **DDL Validated** (`{task_id}`)\n"
                f"• File: `{fname}`\n"
                f"• Size: `{size_str}` | Range Resume: `{'Yes' if meta['accept_ranges'] else 'No'}`"
            )
            txt, kb = _render_stage(task_id, 1)
            await message.reply_text(txt, reply_markup=kb)
        except Exception as e:
            await status.edit_text(f"❌ DDL validation failed: `{e}`")

    @app.on_callback_query()
    async def on_callback(client: Client, cb: CallbackQuery):
        uid = cb.from_user.id if cb.from_user else 0
        if not is_authorized(uid):
            await cb.answer("Access Denied.", show_alert=True)
            return

        data = cb.data or ""
        parts = data.split("|")
        action = parts[0]

        if action == "nav":
            sub = parts[1]
            if sub == "home":
                await cb.message.edit_text(
                    "👋🏻 **HELLO OWNER**\n\nSend a **Video/Document** or a **Direct Download Link (DDL URL)** to begin encoding.",
                    reply_markup=start_keyboard(),
                )
            elif sub == "stats":
                await cb.message.edit_text(build_stats_text(), reply_markup=back_home_keyboard())
            elif sub == "help":
                await cb.message.edit_text(HELP_TEXT, reply_markup=back_home_keyboard())
            await cb.answer()
            return

        if len(parts) < 2:
            await cb.answer()
            return
        task_id = parts[1]
        task_row = db.get_task(task_id)
        if not task_row:
            await cb.answer("Task expired or not found.", show_alert=True)
            return
        cfg = task_row["settings"]

        if action == "st":
            stage_num = int(parts[2])
            txt, kb = _render_stage(task_id, stage_num)
            await cb.message.edit_text(txt, reply_markup=kb)
            await cb.answer()
            return

        if action == "v":
            key = parts[2]
            if key == "crf_menu":
                await cb.message.edit_text(
                    f"🎚 **Select CRF (18–30)** for `{task_id}`\nLower = higher quality, larger file.",
                    reply_markup=crf_picker_keyboard(task_id, int(cfg.get("crf", 24))),
                )
                await cb.answer()
                return
            if key == "ext":
                cfg["ext"] = cycle_option(cfg["ext"], EXT_OPTIONS)
                cfg["tg_type"] = "Document" if cfg["ext"] == "MKV" else "Video"
            elif key == "bits":
                cfg["bits"] = cycle_option(cfg["bits"], BITS_OPTIONS)
            elif key == "codec":
                cfg["codec"] = cycle_option(cfg["codec"], CODEC_OPTIONS)
            elif key == "quality":
                cfg["quality"] = cycle_option(cfg["quality"], QUALITY_OPTIONS)
            elif key == "tune":
                cfg["tune"] = cycle_option(cfg["tune"], TUNE_OPTIONS)
            elif key == "preset":
                cfg["preset"] = cycle_option(cfg["preset"], PRESET_OPTIONS)
            elif key == "fps":
                cfg["fps"] = cycle_option(cfg["fps"], FPS_OPTIONS)
            elif key == "aspect":
                cfg["aspect"] = cycle_option(cfg["aspect"], ASPECT_OPTIONS)
            elif key == "cabac":
                cfg["cabac"] = not bool(cfg.get("cabac", False))
            elif key == "reframe":
                cfg["reframe"] = cycle_option(cfg["reframe"], REFRAME_OPTIONS)

            db.update_task(task_id, settings=cfg)
            txt, kb = _render_stage(task_id, 1)
            await cb.message.edit_text(txt, reply_markup=kb)
            await cb.answer()
            return

        if action == "crf":
            cfg["crf"] = int(parts[2])
            db.update_task(task_id, settings=cfg)
            txt, kb = _render_stage(task_id, 1)
            await cb.message.edit_text(txt, reply_markup=kb)
            await cb.answer(f"CRF set to {cfg['crf']}")
            return

        if action == "a":
            key = parts[2]
            if key == "audio_codec":
                cfg["audio_codec"] = cycle_option(cfg["audio_codec"], AUDIO_CODEC_OPTIONS)
            elif key == "audio_bitrate":
                cfg["audio_bitrate"] = cycle_option(cfg["audio_bitrate"], AUDIO_BITRATE_OPTIONS)
            elif key == "sample_rate":
                cfg["sample_rate"] = cycle_option(cfg["sample_rate"], SAMPLE_RATE_OPTIONS)
            elif key == "channels":
                cfg["channels"] = cycle_option(cfg["channels"], CHANNEL_OPTIONS)
            db.update_task(task_id, settings=cfg)
            txt, kb = _render_stage(task_id, 2)
            await cb.message.edit_text(txt, reply_markup=kb)
            await cb.answer()
            return

        if action == "m":
            field = parts[2]
            if field == "clear":
                for k in ("meta_filename", "meta_title", "meta_author", "meta_video", "meta_prefix", "meta_suffix"):
                    cfg[k] = ""
                db.update_task(task_id, settings=cfg)
                txt, kb = _render_stage(task_id, 3)
                await cb.message.edit_text(txt, reply_markup=kb)
                await cb.answer("Metadata fields cleared.")
                return
            PENDING_META_INPUT[uid] = (task_id, field, cb.message)
            await cb.answer()
            await cb.message.reply_text(f"✏️ Send the new value for **{field}** (Task `{task_id}`):")
            return

        if action == "e":
            key = parts[2]
            if key == "upload_as":
                cfg["upload_as"] = cycle_option(cfg["upload_as"], UPLOAD_AS_OPTIONS)
            elif key == "tg_type":
                cfg["tg_type"] = cycle_option(cfg["tg_type"], TG_TYPE_OPTIONS)
            db.update_task(task_id, settings=cfg)
            txt, kb = _render_stage(task_id, 4)
            await cb.message.edit_text(txt, reply_markup=kb)
            await cb.answer()
            return

        if action == "x" and len(parts) > 2 and parts[2] == "cancel":
            db.update_task(task_id, status="CANCELLED", stage="Cancelled")
            await cb.message.edit_text(f"🛑 Task `{task_id}` cancelled.")
            await cb.answer()
            return

        if action == "go":
            src_msg = SOURCE_MESSAGES.get(task_id)
            if task_row["source_type"] == "telegram" and src_msg is None:
                await cb.answer("Original Telegram message reference expired. Please resend the video.", show_alert=True)
                return
            await cb.message.edit_text(f"⏳ **Task `{task_id}` Queued!**\nWaiting for an available worker slot...")
            queue_manager.enqueue(task_id, client, user_client, source_message=src_msg, status_message=cb.message)
            await cb.answer("Encoding started!")
            return
