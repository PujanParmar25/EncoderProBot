"""
Metadata Configuration & FFmpeg Stream Tagging Builder
Supports container metadata, video stream title, and independent audio/subtitle prefix & suffix tagging.
"""

import os
from .utils import sanitize_filename, sanitize_metadata


def format_stream_title(existing_title: str, prefix: str = "", suffix: str = "", fallback_base: str = "") -> str:
    """
    Build a stream title by applying prefix and suffix independently.
    Example:
      prefix='@CINEMINES', base='English AAC 5.1' -> '@CINEMINES - English AAC 5.1'
      suffix='@CINEMINES', base='English AAC 5.1' -> 'English AAC 5.1 - @CINEMINES'
    """
    base = sanitize_metadata(existing_title) or sanitize_metadata(fallback_base)
    p = sanitize_metadata(prefix)
    s = sanitize_metadata(suffix)

    parts = []
    if p:
        parts.append(p)
    if base:
        parts.append(base)
    if s:
        parts.append(s)
    return " - ".join(parts)


def _audio_stream_fallback_name(stream: dict, index: int) -> str:
    tags = stream.get("tags") or {}
    lang = (tags.get("language") or "und").upper()
    codec = (stream.get("codec_name") or "audio").upper()
    channels = stream.get("channels") or 2
    ch_label = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 8: "7.1"}.get(channels, f"{channels}ch")
    return f"{lang} {codec} {ch_label}"


def _subtitle_stream_fallback_name(stream: dict, index: int) -> str:
    tags = stream.get("tags") or {}
    lang = (tags.get("language") or "und").upper()
    codec = (stream.get("codec_name") or "sub").upper()
    return f"{lang} ({codec})"


def _video_stream_fallback_name(stream: dict) -> str:
    codec = stream.get("codec_name") or "video"
    w = stream.get("width") or "?"
    h = stream.get("height") or "?"
    pix = stream.get("pix_fmt") or "yuv420p"
    lang = (stream.get("tags") or {}).get("language") or "und"
    return f"{codec} ({w}x{h}, {pix}) [{lang}]"


def build_metadata_args(probe_data: dict, settings: dict) -> list[str]:
    """
    Build safe array-based FFmpeg -metadata arguments without overwriting unrelated metadata.
    Preserves existing chapters, global metadata, and stream language tags.
    """
    args: list[str] = ["-map_metadata", "0", "-map_chapters", "0"]

    title = sanitize_metadata(settings.get("meta_title", ""))
    author = sanitize_metadata(settings.get("meta_author", ""))
    video_title = sanitize_metadata(settings.get("meta_video", ""))
    prefix = sanitize_metadata(settings.get("meta_prefix", ""))
    suffix = sanitize_metadata(settings.get("meta_suffix", ""))

    if title:
        args += ["-metadata", f"title={title}"]
    if author:
        args += ["-metadata", f"artist={author}", "-metadata", f"author={author}", "-metadata", f"encoded_by={author}"]

    streams = probe_data.get("streams") or []
    v_idx = 0
    a_idx = 0
    s_idx = 0

    for st in streams:
        ctype = st.get("codec_type")
        tags = st.get("tags") or {}
        existing_title = tags.get("title") or ""
        lang = tags.get("language")

        if ctype == "video":
            if video_title:
                args += [f"-metadata:s:v:{v_idx}", f"title={video_title}"]
            elif prefix or suffix:
                v_label = format_stream_title(existing_title, prefix, suffix, _video_stream_fallback_name(st))
                if v_label:
                    args += [f"-metadata:s:v:{v_idx}", f"title={v_label}"]
            if lang:
                args += [f"-metadata:s:v:{v_idx}", f"language={sanitize_metadata(lang, 16)}"]
            v_idx += 1

        elif ctype == "audio":
            if prefix or suffix:
                a_label = format_stream_title(existing_title, prefix, suffix, _audio_stream_fallback_name(st, a_idx))
                if a_label:
                    args += [f"-metadata:s:a:{a_idx}", f"title={a_label}"]
            if lang:
                args += [f"-metadata:s:a:{a_idx}", f"language={sanitize_metadata(lang, 16)}"]
            a_idx += 1

        elif ctype == "subtitle":
            if prefix or suffix:
                s_label = format_stream_title(existing_title, prefix, suffix, _subtitle_stream_fallback_name(st, s_idx))
                if s_label:
                    args += [f"-metadata:s:s:{s_idx}", f"title={s_label}"]
            if lang:
                args += [f"-metadata:s:s:{s_idx}", f"language={sanitize_metadata(lang, 16)}"]
            s_idx += 1

    return args


def build_output_filename(input_name: str, settings: dict) -> str:
    ext = "mp4" if settings.get("ext", "MKV").upper() == "MP4" else "mkv"
    custom_name = settings.get("meta_filename", "").strip()
    if custom_name:
        base = os.path.splitext(sanitize_filename(custom_name))[0]
    else:
        stem = os.path.splitext(sanitize_filename(input_name))[0]
        base = f"{stem}_ENCODERXPRO"
    return sanitize_filename(f"{base}.{ext}", f"output.{ext}")


def summarize_metadata(probe_data: dict, settings: dict) -> str:
    lines = [
        f"• **File Name:** `{build_output_filename('video', settings)}` (custom: `{settings.get('meta_filename') or 'Auto'}`)",
        f"• **Title:** `{settings.get('meta_title') or 'Source'}`",
        f"• **Author:** `{settings.get('meta_author') or 'Source'}`",
        f"• **Video Stream:** `{settings.get('meta_video') or 'Source / Auto'}`",
        f"• **Prefix:** `{settings.get('meta_prefix') or 'None'}`",
        f"• **Suffix:** `{settings.get('meta_suffix') or 'None'}`",
    ]
    return "\n".join(lines)
