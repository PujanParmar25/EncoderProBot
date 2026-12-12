"""
Complete FFprobe MediaInfo Inspector
Produces structured media inspection reports (Text, HTML, and raw JSON).
"""

import asyncio
import html
import json
import os
from .utils import humanbytes, time_formatter


async def probe_media(source: str, timeout: int = 45) -> dict:
    """
    Run ffprobe on a local file path or HTTP/HTTPS URL and return parsed JSON.
    """
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        source,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("FFprobe timed out while inspecting media.")

    if proc.returncode != 0:
        err = stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFprobe failed (code {proc.returncode}): {err or 'invalid media'}")

    return json.loads(stdout.decode("utf-8", errors="replace") or "{}")


def _bit_depth_from_stream(st: dict) -> str:
    if st.get("bits_per_raw_sample"):
        return f"{st['bits_per_raw_sample']} bits"
    pix = (st.get("pix_fmt") or "").lower()
    if "10le" in pix or "10be" in pix or "p010" in pix:
        return "10 bits"
    if "12le" in pix or "12be" in pix:
        return "12 bits"
    return "8 bits"


def _parse_fps(rate_str: str | None) -> str:
    if not rate_str or rate_str == "0/0":
        return "N/A"
    try:
        num, den = rate_str.split("/")
        val = float(num) / float(den)
        return f"{val:.3f} ({rate_str})"
    except Exception:
        return str(rate_str)


def format_mediainfo_text(probe_data: dict, filename: str = "") -> str:
    fmt = probe_data.get("format") or {}
    streams = probe_data.get("streams") or []
    chapters = probe_data.get("chapters") or []
    fmt_tags = fmt.get("tags") or {}

    name = filename or os.path.basename(fmt.get("filename") or "media")
    size = int(float(fmt.get("size") or 0))
    duration = float(fmt.get("duration") or 0)
    bit_rate = int(float(fmt.get("bit_rate") or 0))

    lines = [
        f"MediaInfo: {name}",
        "",
        "[General]",
        f"Format        : {fmt.get('format_long_name') or fmt.get('format_name', 'Unknown')}",
        f"File Size     : {humanbytes(size)}",
        f"Duration      : {time_formatter(duration)}",
        f"Overall Bitrate: {bit_rate // 1000} kb/s" if bit_rate else "Overall Bitrate: N/A",
        f"Title         : {fmt_tags.get('title') or 'None'}",
        f"Author/Artist : {fmt_tags.get('artist') or fmt_tags.get('author') or 'None'}",
        f"Encoder       : {fmt_tags.get('encoder') or fmt_tags.get('writing_application') or 'None'}",
    ]

    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    s_streams = [s for s in streams if s.get("codec_type") == "subtitle"]
    att_streams = [s for s in streams if s.get("codec_type") == "attachment"]

    for i, s in enumerate(v_streams, 1):
        tags = s.get("tags") or {}
        lines += [
            "",
            f"[Video #{i}]",
            f"Codec         : {s.get('codec_long_name') or s.get('codec_name', 'N/A')} ({s.get('profile', 'N/A')})",
            f"Resolution    : {s.get('width', '?')}x{s.get('height', '?')} (DAR: {s.get('display_aspect_ratio', 'N/A')})",
            f"Frame Rate    : {_parse_fps(s.get('avg_frame_rate') or s.get('r_frame_rate'))}",
            f"Pixel Format  : {s.get('pix_fmt', 'N/A')} | Bit Depth: {_bit_depth_from_stream(s)}",
            f"Color / HDR   : {s.get('color_primaries', 'N/A')} / {s.get('color_transfer', 'N/A')} / {s.get('color_space', 'N/A')}",
            f"Language      : {tags.get('language', 'und')} | Title: {tags.get('title') or 'None'}",
        ]

    for i, s in enumerate(a_streams, 1):
        tags = s.get("tags") or {}
        br = int(float(s.get("bit_rate") or 0))
        lines += [
            "",
            f"[Audio #{i}]",
            f"Codec         : {s.get('codec_long_name') or s.get('codec_name', 'N/A')}",
            f"Channels      : {s.get('channels', '?')} ({s.get('channel_layout', 'N/A')})",
            f"Sample Rate   : {s.get('sample_rate', 'N/A')} Hz | Bitrate: {br // 1000 if br else 'N/A'} kb/s",
            f"Language      : {tags.get('language', 'und')} | Title: {tags.get('title') or 'None'}",
        ]

    if s_streams:
        lines += ["", f"[Subtitles ({len(s_streams)})]"]
        for i, s in enumerate(s_streams, 1):
            tags = s.get("tags") or {}
            lines.append(
                f"#{i}: {s.get('codec_name', 'sub')} | Lang: {tags.get('language', 'und')} | Title: {tags.get('title') or 'None'}"
            )

    if chapters:
        lines += ["", f"[Chapters ({len(chapters)})]"]
        for i, ch in enumerate(chapters[:20], 1):
            ch_title = (ch.get("tags") or {}).get("title") or f"Chapter {i}"
            lines.append(f"#{i}: {ch_title} ({ch.get('start_time', '?')}s - {ch.get('end_time', '?')}s)")

    if att_streams:
        lines += ["", f"[Attachments ({len(att_streams)})]"]
        for i, att in enumerate(att_streams, 1):
            tags = att.get("tags") or {}
            lines.append(f"#{i}: {tags.get('filename', 'attachment')} ({tags.get('mimetype', 'unknown')})")

    return "\n".join(lines)


def format_mediainfo_html(probe_data: dict, filename: str = "") -> str:
    text = format_mediainfo_text(probe_data, filename)
    escaped = html.escape(text)
    raw_json = html.escape(json.dumps(probe_data, indent=2))
    title = html.escape(filename or "MediaInfo Report")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title} - MediaInfo</title>
<style>
  body {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #14161a; color: #e6edf3; padding: 24px; max-width: 960px; margin: auto; }}
  h1 {{ font-size: 18px; color: #58a6ff; border-bottom: 1px solid #30363d; padding-bottom: 8px; }}
  pre {{ background: #1d2128; border: 1px solid #30363d; border-radius: 8px; padding: 16px; overflow-x: auto; line-height: 1.5; }}
  details {{ margin-top: 16px; }}
  summary {{ cursor: pointer; color: #79c0ff; font-weight: bold; }}
</style>
</head>
<body>
  <h1>{title} — ENCODERXPRO MediaInfo</h1>
  <pre>{escaped}</pre>
  <details>
    <summary>Raw FFprobe JSON</summary>
    <pre>{raw_json}</pre>
  </details>
</body>
</html>"""
