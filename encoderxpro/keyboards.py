"""
Inline Keyboards & Stage Text Builders for ENCODERXPRO
4-Stage Configuration Workflow:
  Stage 1: Video Encoding
  Stage 2: Audio Encoding
  Stage 3: Metadata Configuration
  Stage 4: Extras & Output Configuration
"""

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

EXT_OPTIONS = ["MKV", "MP4"]
BITS_OPTIONS = ["8", "10"]
CODEC_OPTIONS = ["H.264", "H.265"]
QUALITY_OPTIONS = ["Source", "1080p", "720p", "576p", "480p"]
TUNE_OPTIONS = ["Film", "Animation"]
PRESET_OPTIONS = ["UltraFast", "SuperFast", "VeryFast", "Fast", "Medium", "Slow"]
FPS_OPTIONS = ["Source", "NTSC", "PAL", "FILM", "23.976", "30", "60", "90"]
ASPECT_OPTIONS = ["Source", "16:9"]
REFRAME_OPTIONS = ["PASS", "4", "8", "16"]

AUDIO_CODEC_OPTIONS = ["Source", "E-AC3", "AC3", "AAC", "OPUS", "ALAC"]
AUDIO_BITRATE_OPTIONS = ["Source", "400", "320", "256", "224", "192", "160", "128"]
SAMPLE_RATE_OPTIONS = ["Source", "44.1 kHz", "48 kHz"]
CHANNEL_OPTIONS = ["Source", "1.0", "2.0", "2.1", "5.1", "7.1"]

UPLOAD_AS_OPTIONS = ["Automatic", "Telegram File", "DDL URL"]
TG_TYPE_OPTIONS = ["Document", "Video"]


def cycle_option(current, options: list):
    try:
        idx = options.index(current)
        return options[(idx + 1) % len(options)]
    except ValueError:
        return options[0]


def start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📊 Stats", callback_data="nav|stats"),
                InlineKeyboardButton("📕 Help", callback_data="nav|help"),
            ]
        ]
    )


def back_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅ Back", callback_data="nav|home")]])


def stage1_video_text(task_id: str, input_name: str, cfg: dict) -> str:
    cabac_str = "Enabled ✅" if cfg.get("cabac") else "Disabled ❌"
    return (
        f"🎬 **Stage 1/4 — Video Encoding** (`{task_id}`)\n"
        f"**Input:** `{input_name}`\n\n"
        f"• **EXT:** `{cfg['ext']}` | **BITS:** `{cfg['bits']}-bit` | **CODEC:** `{cfg['codec']}`\n"
        f"• **CRF:** `{cfg['crf']}` | **QUALITY:** `{cfg['quality']}` | **TURN:** `{cfg['tune']}`\n"
        f"• **PRESET:** `{cfg['preset']}` | **FPS:** `{cfg['fps']}` | **ASPECT:** `{cfg['aspect']}`\n"
        f"• **CABAC:** `{cabac_str}` | **REFRAME:** `{cfg['reframe']}`\n\n"
        "_Tap any button below to change its value, then press Next._"
    )


def stage1_video_keyboard(task_id: str, cfg: dict) -> InlineKeyboardMarkup:
    cabac_lbl = "Enabled ✅" if cfg.get("cabac") else "Disabled ❌"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"EXT: {cfg['ext']}", callback_data=f"v|{task_id}|ext"),
                InlineKeyboardButton(f"BITS: {cfg['bits']}-bit", callback_data=f"v|{task_id}|bits"),
            ],
            [
                InlineKeyboardButton(f"CODEC: {cfg['codec']}", callback_data=f"v|{task_id}|codec"),
                InlineKeyboardButton(f"CRF: {cfg['crf']}", callback_data=f"v|{task_id}|crf_menu"),
            ],
            [
                InlineKeyboardButton(f"QUALITY: {cfg['quality']}", callback_data=f"v|{task_id}|quality"),
                InlineKeyboardButton(f"TURN: {cfg['tune']}", callback_data=f"v|{task_id}|tune"),
            ],
            [
                InlineKeyboardButton(f"PRESET: {cfg['preset']}", callback_data=f"v|{task_id}|preset"),
                InlineKeyboardButton(f"FPS: {cfg['fps']}", callback_data=f"v|{task_id}|fps"),
            ],
            [
                InlineKeyboardButton(f"ASPECT: {cfg['aspect']}", callback_data=f"v|{task_id}|aspect"),
                InlineKeyboardButton(f"CABAC: {cabac_lbl}", callback_data=f"v|{task_id}|cabac"),
            ],
            [
                InlineKeyboardButton(f"REFRAME: {cfg['reframe']}", callback_data=f"v|{task_id}|reframe"),
            ],
            [
                InlineKeyboardButton("❌ Cancel", callback_data=f"x|{task_id}|cancel"),
                InlineKeyboardButton("Next ➡ Audio", callback_data=f"st|{task_id}|2"),
            ],
        ]
    )


def crf_picker_keyboard(task_id: str, current_crf: int) -> InlineKeyboardMarkup:
    rows = []
    vals = list(range(18, 31))
    for i in range(0, len(vals), 4):
        row = []
        for v in vals[i:i + 4]:
            lbl = f"✅ {v}" if v == current_crf else str(v)
            row.append(InlineKeyboardButton(lbl, callback_data=f"crf|{task_id}|{v}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("⬅ Back to Video", callback_data=f"st|{task_id}|1")])
    return InlineKeyboardMarkup(rows)


def stage2_audio_text(task_id: str, input_name: str, cfg: dict) -> str:
    return (
        f"🎧 **Stage 2/4 — Audio Encoding** (`{task_id}`)\n"
        f"**Input:** `{input_name}`\n\n"
        f"• **CODEC:** `{cfg['audio_codec']}`\n"
        f"• **BITRATE:** `{cfg['audio_bitrate']}` {'Kbps' if str(cfg['audio_bitrate']).isdigit() else ''}\n"
        f"• **SAMPLE RATE:** `{cfg['sample_rate']}`\n"
        f"• **CHANNELS:** `{cfg['channels']}`\n\n"
        "_Multiple audio tracks and language tags are preserved automatically._"
    )


def stage2_audio_keyboard(task_id: str, cfg: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"CODEC: {cfg['audio_codec']}", callback_data=f"a|{task_id}|audio_codec"),
                InlineKeyboardButton(f"BITRATE: {cfg['audio_bitrate']}", callback_data=f"a|{task_id}|audio_bitrate"),
            ],
            [
                InlineKeyboardButton(f"SAMPLE RATE: {cfg['sample_rate']}", callback_data=f"a|{task_id}|sample_rate"),
                InlineKeyboardButton(f"CHANNELS: {cfg['channels']}", callback_data=f"a|{task_id}|channels"),
            ],
            [
                InlineKeyboardButton("⬅ Back", callback_data=f"st|{task_id}|1"),
                InlineKeyboardButton("Next ➡ Metadata", callback_data=f"st|{task_id}|3"),
            ],
        ]
    )


def stage3_metadata_text(task_id: str, input_name: str, cfg: dict) -> str:
    return (
        f"🏷 **Stage 3/4 — Metadata Configuration** (`{task_id}`)\n"
        f"**Input:** `{input_name}`\n\n"
        f"• **File Name:** `{cfg.get('meta_filename') or 'Auto (_ENCODERXPRO)'}`\n"
        f"• **Title:** `{cfg.get('meta_title') or 'None'}`\n"
        f"• **Author:** `{cfg.get('meta_author') or 'None'}`\n"
        f"• **Video Stream:** `{cfg.get('meta_video') or 'Source / Auto'}`\n"
        f"• **Prefix (Audio & Subs):** `{cfg.get('meta_prefix') or 'None'}`\n"
        f"• **Suffix (Audio & Subs):** `{cfg.get('meta_suffix') or 'None'}`\n\n"
        "_Tap a button to enter a custom value, or Clear to reset._"
    )


def stage3_metadata_keyboard(task_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✏️ File Name", callback_data=f"m|{task_id}|meta_filename"),
                InlineKeyboardButton("✏️ Title", callback_data=f"m|{task_id}|meta_title"),
            ],
            [
                InlineKeyboardButton("✏️ Author", callback_data=f"m|{task_id}|meta_author"),
                InlineKeyboardButton("✏️ Video Stream", callback_data=f"m|{task_id}|meta_video"),
            ],
            [
                InlineKeyboardButton("✏️ Prefix", callback_data=f"m|{task_id}|meta_prefix"),
                InlineKeyboardButton("✏️ Suffix", callback_data=f"m|{task_id}|meta_suffix"),
            ],
            [
                InlineKeyboardButton("🧹 Clear Tags", callback_data=f"m|{task_id}|clear"),
            ],
            [
                InlineKeyboardButton("⬅ Back", callback_data=f"st|{task_id}|2"),
                InlineKeyboardButton("Next ➡ Extras", callback_data=f"st|{task_id}|4"),
            ],
        ]
    )


def stage4_extras_text(task_id: str, input_name: str, cfg: dict) -> str:
    return (
        f"🚀 **Stage 4/4 — Extras & Output** (`{task_id}`)\n"
        f"**Input:** `{input_name}`\n\n"
        f"• **UPLOAD AS:** `{cfg['upload_as']}`\n"
        f"• **TG TYPE:** `{cfg['tg_type']}`\n\n"
        "**Summary:**\n"
        f"• Video: `{cfg['codec']} {cfg['bits']}-bit | CRF {cfg['crf']} | {cfg['quality']} | {cfg['preset']}`\n"
        f"• Audio: `{cfg['audio_codec']} | {cfg['audio_bitrate']} | {cfg['sample_rate']} | {cfg['channels']}`\n"
        f"• Output: `{cfg['ext']}` (`{cfg['tg_type']}`)\n\n"
        "_Press Proceed to queue and start encoding._"
    )


def stage4_extras_keyboard(task_id: str, cfg: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"UPLOAD AS: {cfg['upload_as']}", callback_data=f"e|{task_id}|upload_as"),
                InlineKeyboardButton(f"TG TYPE: {cfg['tg_type']}", callback_data=f"e|{task_id}|tg_type"),
            ],
            [
                InlineKeyboardButton("⬅ Back", callback_data=f"st|{task_id}|3"),
                InlineKeyboardButton("✅ PROCEED", callback_data=f"go|{task_id}"),
            ],
        ]
    )
