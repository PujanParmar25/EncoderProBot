"""
Provider-Independent Storage, Routing, Part-Splitting & HTTP Range DDL Server
Supports:
1. Telegram DATABASE_CHANNEL_ID + Owner delivery (<= 2GB Bot API, or <= 4GB with USER_SESSION)
2. S3-Compatible Object Storage (Cloudflare R2, AWS S3, Backblaze B2, MinIO, Wasabi)
3. Built-in aiohttp HTTP Range DDL Server
4. Telegram Part-Splitting Fallback (< 2GB parts + SHA-256 manifest.json + reassembly HTML)
"""

import asyncio
import hashlib
import html
import json
import logging
import mimetypes
import os
import shutil
from dataclasses import dataclass
from urllib.parse import quote

from aiohttp import web

from .config import (
    DATABASE_CHANNEL_ID,
    DDL_BASE_URL,
    DDL_HOST,
    DDL_PORT,
    DDL_STORAGE_DIR,
    DRIVE_DIR,
    INDEX_URL,
    LARGE_FILE_THRESHOLD,
    PART_SPLIT_SIZE,
    S3_ACCESS_KEY,
    S3_BUCKET,
    S3_ENDPOINT_URL,
    S3_PUBLIC_URL,
    S3_REGION,
    S3_SECRET_KEY,
    TG_MAX_BOT_SIZE,
    TG_MAX_PREMIUM_SIZE,
)
from .mediainfo import probe_media
from .utils import humanbytes, sanitize_filename

logger = logging.getLogger("ENCODERXPRO")


@dataclass
class StorageResult:
    method: str                 # telegram | s3 | gdrive | ddl_local | telegram_parts
    primary_ref: str            # URL or Telegram link/message summary
    size_bytes: int
    parts: list[dict] | None = None
    manifest_path: str | None = None
    extra_note: str = ""


def s3_is_configured() -> bool:
    return bool(S3_BUCKET and S3_ACCESS_KEY and S3_SECRET_KEY)


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            buf = f.read(4 * 1024 * 1024)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def split_file_into_parts(file_path: str, out_dir: str, part_size: int = PART_SPLIT_SIZE) -> tuple[list[dict], str, str]:
    """
    Split a large file into <2GB parts with SHA-256 verification manifest and HTML instructions.
    Returns (parts_list, manifest_json_path, reassembly_html_path).
    """
    os.makedirs(out_dir, exist_ok=True)
    filename = os.path.basename(file_path)
    total_size = os.path.getsize(file_path)
    full_sha256 = compute_sha256(file_path)

    parts: list[dict] = []
    idx = 1
    with open(file_path, "rb") as src:
        while True:
            part_name = f"{filename}.part{idx:04d}"
            part_path = os.path.join(out_dir, part_name)
            written = 0
            h = hashlib.sha256()
            with open(part_path, "wb") as dst:
                while written < part_size:
                    to_read = min(4 * 1024 * 1024, part_size - written)
                    chunk = src.read(to_read)
                    if not chunk:
                        break
                    dst.write(chunk)
                    h.update(chunk)
                    written += len(chunk)
            if written == 0:
                os.remove(part_path)
                break
            parts.append(
                {
                    "index": idx,
                    "filename": part_name,
                    "path": part_path,
                    "size": written,
                    "sha256": h.hexdigest(),
                }
            )
            idx += 1

    manifest = {
        "original_filename": filename,
        "total_size": total_size,
        "full_sha256": full_sha256,
        "part_count": len(parts),
        "parts": [{k: v for k, v in p.items() if k != "path"} for p in parts],
        "reassembly_commands": {
            "linux_macos": f"cat {filename}.part* > \"{filename}\" && sha256sum \"{filename}\"",
            "windows_cmd": f"copy /b \"{filename}.part*\" \"{filename}\" && certutil -hashfile \"{filename}\" SHA256",
            "windows_powershell": f"Get-Content \"{filename}.part*\" -Encoding Byte -ReadCount 0 | Set-Content \"{filename}\" -Encoding Byte",
        },
    }
    manifest_path = os.path.join(out_dir, f"{filename}.manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump(manifest, mf, indent=2)

    html_path = os.path.join(out_dir, f"{filename}.reassemble.html")
    part_rows = "\n".join(
        f"<tr><td>{p['index']}</td><td>{html.escape(p['filename'])}</td><td>{humanbytes(p['size'])}</td><td><code>{p['sha256'][:16]}...</code></td></tr>"
        for p in parts
    )
    with open(html_path, "w", encoding="utf-8") as hf:
        hf.write(
            f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(filename)} - Reassembly Guide</title>
<style>body{{font-family:system-ui,sans-serif;background:#111;color:#eee;padding:24px;max-width:860px;margin:auto}}
table{{width:100%;border-collapse:collapse;margin:16px 0}}th,td{{border:1px solid #333;padding:8px;text-align:left}}
pre{{background:#1c1f26;padding:12px;border-radius:6px;overflow-x:auto}}</style></head>
<body>
<h2>{html.escape(filename)} ({humanbytes(total_size)})</h2>
<p><strong>Full SHA-256:</strong> <code>{full_sha256}</code></p>
<p>Download all {len(parts)} parts into the same folder, then run one of the commands below to reassemble the original file:</p>
<h3>Linux / macOS</h3><pre>{html.escape(manifest['reassembly_commands']['linux_macos'])}</pre>
<h3>Windows (CMD)</h3><pre>{html.escape(manifest['reassembly_commands']['windows_cmd'])}</pre>
<table><tr><th>#</th><th>Part Filename</th><th>Size</th><th>SHA-256</th></tr>{part_rows}</table>
</body></html>"""
        )

    return parts, manifest_path, html_path


async def _upload_s3(file_path: str, task_id: str) -> StorageResult:
    import boto3
    from botocore.config import Config

    filename = os.path.basename(file_path)
    key = f"encoderxpro/{task_id}/{filename}"
    size = os.path.getsize(file_path)

    def _do_upload():
        client = boto3.client(
            "s3",
            endpoint_url=S3_ENDPOINT_URL or None,
            aws_access_key_id=S3_ACCESS_KEY,
            aws_secret_access_key=S3_SECRET_KEY,
            region_name=S3_REGION or "auto",
            config=Config(signature_version="s3v4"),
        )
        client.upload_file(file_path, S3_BUCKET, key)
        if S3_PUBLIC_URL:
            return f"{S3_PUBLIC_URL}/{quote(key)}"
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": S3_BUCKET, "Key": key},
            ExpiresIn=7 * 24 * 3600,
        )

    url = await asyncio.to_thread(_do_upload)
    return StorageResult(
        method="s3",
        primary_ref=url,
        size_bytes=size,
        extra_note="Stored on S3-compatible object storage.",
    )


async def _extract_video_meta_and_thumb(file_path: str, temp_dir: str) -> tuple[int, int, int, str | None]:
    duration = 0
    width = 0
    height = 0
    thumb_path = None
    try:
        info = await probe_media(file_path)
        duration = int(float((info.get("format") or {}).get("duration") or 0))
        v = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "video"), {})
        width = int(v.get("width") or 0)
        height = int(v.get("height") or 0)
        if duration > 1:
            candidate = os.path.join(temp_dir, "thumb.jpg")
            seek = min(max(1, duration // 5), 30)
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", str(seek), "-i", file_path, "-vframes", "1", "-q:v", "4", candidate,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            await proc.communicate()
            if os.path.exists(candidate) and os.path.getsize(candidate) > 0:
                thumb_path = candidate
    except Exception as e:
        logger.debug(f"Thumbnail/probe extraction skipped: {e}")
    return duration, width, height, thumb_path


async def _upload_telegram(
    bot_client,
    user_client,
    owner_id: int,
    file_path: str,
    settings: dict,
    caption: str,
    temp_dir: str,
    on_progress=None,
) -> StorageResult:
    size = os.path.getsize(file_path)
    use_user = size > TG_MAX_BOT_SIZE and user_client is not None
    uploader = user_client if use_user else bot_client

    ext = settings.get("ext", "MKV").upper()
    tg_type = settings.get("tg_type") or ("Document" if ext == "MKV" else "Video")
    as_video = (tg_type == "Video")

    duration, width, height, thumb_path = await _extract_video_meta_and_thumb(file_path, temp_dir)

    target_chat = owner_id
    used_db_channel = False
    db_note = "Uploaded directly to Owner."

    if DATABASE_CHANNEL_ID:
        try:
            await uploader.get_chat(DATABASE_CHANNEL_ID)
            target_chat = DATABASE_CHANNEL_ID
            used_db_channel = True
            db_note = "Uploaded to Telegram Database Channel & Owner."
        except Exception as e:
            logger.warning(f"DATABASE_CHANNEL_ID ({DATABASE_CHANNEL_ID}) unreachable: {e}. Falling back to Owner DM.")
            db_note = f"Database channel unreachable ({e}); delivered directly to Owner."

    last_cb = [0.0]

    async def _tg_prog(current: int, total: int):
        if not on_progress:
            return
        import time as _t
        now = _t.time()
        if now - last_cb[0] >= 3.0 or current >= total:
            last_cb[0] = now
            await on_progress(current, total)

    async def _send_to(chat_id: int):
        if as_video:
            return await uploader.send_video(
                chat_id=chat_id,
                video=file_path,
                caption=caption,
                duration=duration,
                width=width,
                height=height,
                thumb=thumb_path,
                supports_streaming=True,
                progress=_tg_prog,
            )
        return await uploader.send_document(
            chat_id=chat_id,
            document=file_path,
            caption=caption,
            thumb=thumb_path,
            force_document=True,
            progress=_tg_prog,
        )

    try:
        msg = await _send_to(target_chat)
    except Exception as e:
        if used_db_channel and target_chat != owner_id:
            logger.warning(f"Upload to DATABASE_CHANNEL_ID ({target_chat}) failed: {e}. Falling back to Owner DM.")
            used_db_channel = False
            db_note = f"Database channel upload failed ({e}); delivered directly to Owner."
            msg = await _send_to(owner_id)
        else:
            raise

    # Mirror/forward to owner if uploaded to DATABASE_CHANNEL_ID
    if used_db_channel and target_chat != owner_id:
        try:
            await bot_client.copy_message(chat_id=owner_id, from_chat_id=target_chat, message_id=msg.id)
        except Exception as e:
            logger.warning(f"Failed to copy from DATABASE_CHANNEL_ID to owner: {e}")

    link = getattr(msg, "link", None) or f"Telegram Message #{msg.id}"
    return StorageResult(
        method="telegram",
        primary_ref=link,
        size_bytes=size,
        extra_note=db_note,
    )


async def deliver_output(
    task_id: str,
    file_path: str,
    settings: dict,
    caption: str,
    temp_dir: str,
    bot_client,
    user_client,
    owner_id: int,
    on_progress=None,
) -> StorageResult:
    """
    Route encoded output based on actual encoded file size and Stage 4 UPLOAD AS setting.
    """
    size = os.path.getsize(file_path)
    upload_as = settings.get("upload_as", "Automatic")
    max_tg = TG_MAX_PREMIUM_SIZE if user_client is not None else TG_MAX_BOT_SIZE
    effective_tg_limit = min(LARGE_FILE_THRESHOLD, max_tg)

    if upload_as == "Telegram File":
        if size <= effective_tg_limit:
            return await _upload_telegram(bot_client, user_client, owner_id, file_path, settings, caption, temp_dir, on_progress=on_progress)
        # Exceeds Telegram single-file limit -> split into <2GB parts
        parts_dir = os.path.join(temp_dir, "parts")
        parts, manifest_path, html_path = await asyncio.to_thread(split_file_into_parts, file_path, parts_dir)
        target_chat = DATABASE_CHANNEL_ID if DATABASE_CHANNEL_ID else owner_id
        for p in parts:
            await bot_client.send_document(
                chat_id=target_chat,
                document=p["path"],
                caption=f"{os.path.basename(file_path)} — Part {p['index']}/{len(parts)}\nSHA-256: `{p['sha256']}`",
                force_document=True,
            )
        await bot_client.send_document(chat_id=owner_id, document=manifest_path, caption="SHA-256 Part Manifest (JSON)")
        await bot_client.send_document(chat_id=owner_id, document=html_path, caption="Part Reassembly Guide (HTML)")
        return StorageResult(
            method="telegram_parts",
            primary_ref=f"{len(parts)} Telegram Parts + Manifest",
            size_bytes=size,
            parts=parts,
            manifest_path=manifest_path,
            extra_note="File exceeded Telegram single-file limit and was split into <2GB parts with SHA-256 verification.",
        )

    if upload_as == "DDL URL" or size >= LARGE_FILE_THRESHOLD or size > effective_tg_limit:
        # Prefer S3-compatible object storage if configured
        if s3_is_configured():
            return await _upload_s3(file_path, task_id)

        # Optional Google Drive / rclone local mount
        if DRIVE_DIR and os.path.isdir(DRIVE_DIR):
            dest = os.path.join(DRIVE_DIR, sanitize_filename(os.path.basename(file_path)))
            await asyncio.to_thread(shutil.copy2, file_path, dest)
            url = f"{INDEX_URL}/{quote(os.path.basename(dest))}" if INDEX_URL else dest
            return StorageResult(
                method="gdrive",
                primary_ref=url,
                size_bytes=size,
                extra_note="Stored in configured Google Drive directory.",
            )

        # Built-in HTTP Range DDL server
        task_ddl_dir = os.path.join(DDL_STORAGE_DIR, task_id)
        os.makedirs(task_ddl_dir, exist_ok=True)
        fname = sanitize_filename(os.path.basename(file_path))
        ddl_path = os.path.join(task_ddl_dir, fname)
        await asyncio.to_thread(shutil.copy2, file_path, ddl_path)
        url = f"{DDL_BASE_URL}/dl/{task_id}/{quote(fname)}"
        return StorageResult(
            method="ddl_local",
            primary_ref=url,
            size_bytes=size,
            extra_note="Hosted on built-in HTTP Range DDL server.",
        )

    # Automatic mode and fits within Telegram limit
    return await _upload_telegram(bot_client, user_client, owner_id, file_path, settings, caption, temp_dir, on_progress=on_progress)


# ---- Built-in HTTP Range DDL Server ----
async def _handle_health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "service": "ENCODERXPRO-DDL"})


async def _handle_download(request: web.Request) -> web.StreamResponse:
    task_id = sanitize_filename(request.match_info["task_id"], "")
    filename = sanitize_filename(request.match_info["filename"], "")
    file_path = os.path.join(DDL_STORAGE_DIR, task_id, filename)
    if not task_id or not filename or not os.path.isfile(file_path):
        raise web.HTTPNotFound(text="File not found.")

    file_size = os.path.getsize(file_path)
    ctype = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    range_hdr = request.headers.get("Range")

    start = 0
    end = file_size - 1
    status = 200

    if range_hdr and range_hdr.startswith("bytes="):
        spec = range_hdr.replace("bytes=", "").split(",")[0].strip()
        parts = spec.split("-")
        if parts[0]:
            start = int(parts[0])
        if len(parts) > 1 and parts[1]:
            end = min(file_size - 1, int(parts[1]))
        if start > end or start >= file_size:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{file_size}"})
        status = 206

    length = end - start + 1
    headers = {
        "Content-Type": ctype,
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": f'attachment; filename="{filename}"',
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    resp = web.StreamResponse(status=status, headers=headers)
    await resp.prepare(request)

    with open(file_path, "rb") as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            chunk = f.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            await resp.write(chunk)
            remaining -= len(chunk)

    await resp.write_eof()
    return resp


async def start_ddl_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/health", _handle_health)
    app.router.add_get("/dl/{task_id}/{filename}", _handle_download)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, DDL_HOST, DDL_PORT)
    await site.start()
    logger.info(f"DDL Server listening on http://{DDL_HOST}:{DDL_PORT} (public: {DDL_BASE_URL})")
    return runner
