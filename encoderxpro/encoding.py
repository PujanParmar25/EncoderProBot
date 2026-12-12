"""
FFmpeg Encoding Engine & Command Builder
Implements all Stage 1 (Video) and Stage 2 (Audio) options with parameter validation,
aspect-ratio preservation, no unintended upscaling, and async progress tracking.
"""

import asyncio
import logging
import os
import re
from typing import Awaitable, Callable
from .metadata import build_metadata_args

logger = logging.getLogger("ENCODERXPRO")

FPS_MAP = {
    "NTSC": "30000/1001",
    "PAL": "25",
    "FILM": "24000/1001",
    "23.976": "24000/1001",
    "30": "30",
    "60": "60",
    "90": "90",
}

QUALITY_HEIGHT_MAP = {
    "1080p": 1080,
    "720p": 720,
    "576p": 576,
    "480p": 480,
}

AUDIO_CODEC_MAP = {
    "E-AC3": "eac3",
    "AC3": "ac3",
    "AAC": "aac",
    "OPUS": "libopus",
    "ALAC": "alac",
}

CHANNEL_MAP = {
    "1.0": "1",
    "2.0": "2",
    "2.1": "3",
    "5.1": "6",
    "7.1": "8",
}

SAMPLE_RATE_MAP = {
    "44.1 kHz": "44100",
    "48 kHz": "48000",
}


def validate_encoding_settings(settings: dict, probe_data: dict | None = None) -> tuple[bool, list[str]]:
    """
    Validate requested encoding combinations and return (is_valid, warnings_or_errors).
    """
    warnings: list[str] = []
    ext = settings.get("ext", "MKV").upper()
    audio_codec = settings.get("audio_codec", "Source")
    codec = settings.get("codec", "H.265")
    tune = settings.get("tune", "Film")
    cabac = bool(settings.get("cabac", False))
    reframe = str(settings.get("reframe", "PASS"))

    if ext == "MP4" and audio_codec == "OPUS":
        warnings.append("OPUS in MP4 may have limited player compatibility; AAC/AC3/E-AC3 recommended.")
    if codec == "H.265" and tune == "Film":
        warnings.append("H.265 (libx265) does not support '-tune film'; tune omitted automatically.")
    if codec == "H.265" and (cabac or reframe != "PASS"):
        warnings.append("CABAC and Reframe options apply only to H.264 and are ignored for H.265.")
    if audio_codec == "ALAC" and settings.get("audio_bitrate", "Source") != "Source":
        warnings.append("ALAC is lossless; bitrate setting is ignored.")

    crf = int(settings.get("crf", 24))
    if not (18 <= crf <= 30):
        return False, [f"CRF must be between 18 and 30 (got {crf})."]

    return True, warnings


def build_ffmpeg_command(
    input_path: str,
    output_path: str,
    settings: dict,
    probe_data: dict,
    progress_file: str | None = None,
) -> list[str]:
    """
    Build a validated, array-based FFmpeg command (no shell injection).
    """
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    if progress_file:
        cmd += ["-progress", progress_file]
    cmd += ["-y", "-i", input_path]

    streams = probe_data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    src_height = int(v_stream.get("height") or 0)

    # Stream mapping: video, audio, subtitles (and attachments for MKV)
    ext = settings.get("ext", "MKV").upper()
    cmd += ["-map", "0:v:0", "-map", "0:a?"]
    if ext == "MKV":
        cmd += ["-map", "0:s?", "-map", "0:t?"]
    else:
        cmd += ["-map", "0:s?"]

    # Stage 1: Video Codec & Bit Depth
    codec = settings.get("codec", "H.265")
    bits = str(settings.get("bits", "8"))
    v_encoder = "libx265" if codec == "H.265" else "libx264"
    pix_fmt = "yuv420p10le" if bits == "10" else "yuv420p"

    crf = max(18, min(30, int(settings.get("crf", 24))))
    preset = str(settings.get("preset", "SuperFast")).lower()
    tune = str(settings.get("tune", "Film"))

    cmd += ["-c:v", v_encoder, "-pix_fmt", pix_fmt, "-preset", preset, "-crf", str(crf)]

    if codec == "H.264":
        if tune in ("Film", "Animation"):
            cmd += ["-tune", tune.lower()]
        cmd += ["-coder", "1" if settings.get("cabac", False) else "0"]
        reframe = str(settings.get("reframe", "PASS"))
        if reframe in ("4", "8", "16"):
            cmd += ["-refs", reframe]
    elif codec == "H.265":
        if tune == "Animation":
            cmd += ["-tune", "animation"]

    # Video Filters: Quality (prevent unintentional upscaling) & Aspect Ratio
    vf_filters: list[str] = []
    quality = settings.get("quality", "Source")
    if quality in QUALITY_HEIGHT_MAP:
        target_h = QUALITY_HEIGHT_MAP[quality]
        if src_height == 0 or src_height > target_h:
            # Force even width while preserving aspect ratio
            vf_filters.append(f"scale=-2:{target_h}")

    if vf_filters:
        cmd += ["-vf", ",".join(vf_filters)]

    aspect = settings.get("aspect", "Source")
    if aspect == "16:9":
        cmd += ["-aspect", "16:9"]

    fps = str(settings.get("fps", "Source"))
    if fps in FPS_MAP:
        cmd += ["-r", FPS_MAP[fps]]

    # Stage 2: Audio Encoding
    audio_codec = settings.get("audio_codec", "Source")
    if audio_codec == "Source":
        cmd += ["-c:a", "copy"]
    else:
        a_encoder = AUDIO_CODEC_MAP.get(audio_codec, "aac")
        cmd += ["-c:a", a_encoder]

        # Do not force lossy bitrate on lossless ALAC
        audio_br = str(settings.get("audio_bitrate", "Source"))
        if audio_codec != "ALAC" and audio_br.isdigit():
            cmd += ["-b:a", f"{audio_br}k"]

        sr = settings.get("sample_rate", "Source")
        if sr in SAMPLE_RATE_MAP:
            cmd += ["-ar", SAMPLE_RATE_MAP[sr]]

        ch = settings.get("channels", "Source")
        if ch in CHANNEL_MAP:
            cmd += ["-ac", CHANNEL_MAP[ch]]
        elif audio_codec == "AAC":
            # Normalize uncommon channel layouts/sample rates that cause FFmpeg 7 aac (-22 EINVAL)
            cmd += ["-af", "aformat=sample_rates=48000|44100|32000|24000|22050:channel_layouts=mono|stereo|3.0|4.0|5.0|5.1|7.1"]

    # Subtitles & Container Flags
    if ext == "MP4":
        cmd += ["-c:s", "mov_text", "-movflags", "+faststart"]
    else:
        cmd += ["-c:s", "copy"]

    # Stage 3: Metadata
    cmd += build_metadata_args(probe_data, settings)

    cmd += ["-max_muxing_queue_size", "4096", "-threads", "0", output_path]
    return cmd


def _parse_progress_file(progress_path: str, total_duration: float) -> tuple[float, str, str]:
    if not os.path.exists(progress_path):
        return 0.0, "N/A", "N/A"
    try:
        with open(progress_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()[-20:]
        data = {}
        for ln in lines:
            if "=" in ln:
                k, v = ln.strip().split("=", 1)
                data[k] = v
        out_us = int(data.get("out_time_us") or 0)
        speed = data.get("speed") or "N/A"
        fps = data.get("fps") or "N/A"
        if total_duration > 0 and out_us > 0:
            pct = min(99.5, (out_us / 1_000_000.0) / total_duration * 100.0)
            return pct, speed, fps
        return 0.0, speed, fps
    except Exception:
        return 0.0, "N/A", "N/A"


async def run_ffmpeg_encode(
    cmd: list[str],
    progress_file: str,
    total_duration: float,
    on_progress: Callable[[float, str, str], Awaitable[None]] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> None:
    """
    Execute FFmpeg asynchronously, stream progress updates, and support task cancellation.
    """
    logger.info("Running FFmpeg: %s", " ".join(cmd))
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    async def _monitor():
        while proc.returncode is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except asyncio.TimeoutError:
                    proc.kill()
                return
            if on_progress:
                pct, speed, fps = _parse_progress_file(progress_file, total_duration)
                await on_progress(pct, speed, fps)
            await asyncio.sleep(2.5)

    mon_task = asyncio.create_task(_monitor())
    try:
        _, stderr = await proc.communicate()
    finally:
        mon_task.cancel()
        try:
            await mon_task
        except asyncio.CancelledError:
            pass

    if cancel_event and cancel_event.is_set():
        raise asyncio.CancelledError("Encoding cancelled by owner.")

    if proc.returncode != 0:
        err = stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"FFmpeg exited with code {proc.returncode}: {err[-500:]}")
