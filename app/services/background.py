"""Lightweight in-process scheduler; DB row locks coordinate multiple API workers."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

from app.database import SessionLocal
from app.services.job_worker import run_daily_s3_cleanup, run_job_once
from app.services.stt_worker import run_stt_once
from app.tasks.letter_expiry import expire_opened_letters
from app.tasks.notification_retention import purge_expired_notifications
from app.tasks.request_closing import close_expired_requests, notify_expiring_requests, purge_expired_requests

logger = logging.getLogger(__name__)
_last_letter_maintenance = 0.0
_last_notification_purge = 0.0


def _tick() -> None:
    global _last_letter_maintenance, _last_notification_purge
    db = SessionLocal()
    try:
        run_stt_once(db)
        for _ in range(20):
            if not run_job_once(db):
                break
        maintenance_interval = max(60, int(os.getenv("LETTER_TASK_INTERVAL_SECONDS", "300")))
        now = time.monotonic()
        if now - _last_letter_maintenance >= maintenance_interval:
            expire_opened_letters(db)
            close_expired_requests(db)
            notify_expiring_requests(db)
            purge_expired_requests(db)
            _last_letter_maintenance = now
        if now - _last_notification_purge >= 86400:
            purge_expired_notifications(db)
            _last_notification_purge = now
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
