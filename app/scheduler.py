from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

logger = logging.getLogger(__name__)


def start_scheduler(app) -> AsyncIOScheduler | None:
    settings = app.state.settings
    if settings.serverless:
        logger.info("Scheduler dinonaktifkan di serverless; gunakan Vercel Cron")
        return None
    if not settings.sync_enabled:
        logger.info("Scheduler sinkronisasi dinonaktifkan (SYNC_ENABLED=false)")
        return None

    manager = app.state.sync_manager
    interval = max(1, settings.sync_interval_hours)

    async def job() -> None:
        if manager.running:
            logger.info("Sinkronisasi terjadwal dilewati: masih berjalan")
            return
        try:
            await asyncio.to_thread(manager.run)
            logger.info("Sinkronisasi terjadwal selesai")
        except Exception:
            logger.exception("Sinkronisasi terjadwal gagal")

    scheduler = AsyncIOScheduler(timezone="Asia/Jakarta")
    scheduler.add_job(
        job,
        "interval",
        hours=interval,
        id="dataset-sync",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.start()
    logger.info("Scheduler sinkronisasi aktif (setiap %s jam)", interval)
    return scheduler
