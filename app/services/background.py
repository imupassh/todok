"""Lightweight in-process scheduler; DB row locks coordinate multiple API workers."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from app.database import SessionLocal
from app.services.job_worker import run_daily_s3_cleanup, run_job_once
from app.services.stt_worker import run_stt_once

logger = logging.getLogger(__name__)


def _tick() -> None:
    db = SessionLocal()
    try:
        run_stt_once(db)
        for _ in range(20):
            if not run_job_once(db):
                break
        run_daily_s3_cleanup(db)
    finally:
        db.close()


async def _poll() -> None:
    interval = max(2, int(os.getenv("BACKGROUND_WORKER_INTERVAL_SECONDS", "5")))
    while True:
        try:
            await asyncio.to_thread(_tick)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Background worker tick failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app):
    enabled = os.getenv("ENABLE_BACKGROUND_WORKERS", "false").lower() == "true"
    task = asyncio.create_task(_poll()) if enabled else None
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
