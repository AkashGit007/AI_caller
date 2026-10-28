"""Background dialer loop: every TICK_SECONDS it tops up free lines via run_once().

It starts only when you call POST /campaign/start, and stops on /campaign/stop. run_once already
enforces the calling window, MAX_CONCURRENT, attempt limits, suppression and the daily cap.
"""
import asyncio

from app import config
from app.campaign import run_once
from app.dialer import place_call
from app.leads_db import connect


class Dialer:
    def __init__(self):
        self.task = None
        self.last = None

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    def tick(self):
        conn = connect(config.DB_PATH)
        try:
            self.last = run_once(conn, place_call, limit=config.MAX_CONCURRENT,
                                 max_concurrent=config.MAX_CONCURRENT, dry_run=config.DRY_RUN,
                                 daily_cap=config.DAILY_CALL_CAP)
        finally:
            conn.close()
        return self.last

    async def _loop(self):
        while True:
            try:
                await asyncio.to_thread(self.tick)
            except Exception as exc:          # never let one bad tick kill the loop
                self.last = {"error": str(exc)}
            await asyncio.sleep(config.TICK_SECONDS)

    def start(self):
        if not self.running:
            self.task = asyncio.create_task(self._loop())

    def stop(self):
        if self.running:
            self.task.cancel()


dialer_loop = Dialer()
