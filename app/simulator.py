import asyncio
import logging
import os

from . import commerce

STEP_SECONDS = int(os.getenv("STATUS_STEP_SECONDS", "15"))


async def run():
    while True:
        try:
            commerce.advance_orders(STEP_SECONDS)
        except Exception:
            logging.exception("order simulator tick failed")
        await asyncio.sleep(3)
