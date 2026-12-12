"""
ENCODERXPRO Application Bootstrap & Lifecycle Runner
"""

import asyncio
import logging
import os
import signal

from pyrogram import Client

from .config import (
    API_HASH,
    API_ID,
    BOT_TOKEN,
    DATABASE_CHANNEL_ID,
    ENABLE_DDL_SERVER,
    LOGS_DIR,
    OWNER_ID,
    SESSION_NAME,
    USER_SESSION,
    WORK_DIR,
)
from .database import db
from .handlers import register_handlers
from .storage import start_ddl_server

LOG_FILE = os.path.join(LOGS_DIR, "encoderxpro.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%d-%b-%y %H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
logger = logging.getLogger("ENCODERXPRO")


async def run_bot():
    if not API_ID or not API_HASH or not BOT_TOKEN:
        raise RuntimeError("API_ID, API_HASH, and BOT_TOKEN must be configured in config.env or environment.")
    if not OWNER_ID:
        raise RuntimeError("OWNER_ID must be configured with your numeric Telegram user ID.")

    interrupted = db.mark_interrupted_on_startup()
    if interrupted:
        logger.warning(f"Marked {interrupted} prior active task(s) as INTERRUPTED after restart.")

    app = Client(
        name=SESSION_NAME,
        api_id=API_ID,
        api_hash=API_HASH,
        bot_token=BOT_TOKEN,
        workdir=WORK_DIR,
        workers=16,
    )

    user_client = None
    if USER_SESSION:
        user_client = Client(
            name=f"{SESSION_NAME}_USER",
            api_id=API_ID,
            api_hash=API_HASH,
            session_string=USER_SESSION,
            workdir=WORK_DIR,
        )

    register_handlers(app, user_client=user_client)

    ddl_runner = None
    if ENABLE_DDL_SERVER:
        ddl_runner = await start_ddl_server()

    logger.info("Starting ENCODERXPRO Bot...")
    await app.start()
    me = await app.get_me()
    logger.info(f"Bot started as @{me.username} ({me.id})")
    if DATABASE_CHANNEL_ID:
        try:
            ch = await app.get_chat(DATABASE_CHANNEL_ID)
            logger.info(f"Database Channel connected: {ch.title} ({DATABASE_CHANNEL_ID})")
        except Exception as e:
            logger.warning(f"Database Channel ({DATABASE_CHANNEL_ID}) check failed: {e}")

    if user_client:
        try:
            await user_client.start()
            logger.info("Optional USER_SESSION started for 2GB-4GB Telegram uploads.")
        except Exception as e:
            logger.warning(f"USER_SESSION failed to start: {e}")
            user_client = None

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        logger.info("Stopping ENCODERXPRO...")
        if user_client:
            await user_client.stop()
        await app.stop()
        if ddl_runner:
            await ddl_runner.cleanup()


def main():
    asyncio.run(run_bot())
