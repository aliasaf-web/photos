"""Coalesce image loads and deliver only to widgets still awaiting the result."""

from concurrent.futures import ThreadPoolExecutor
import logging


class ImageJobs:
    def __init__(self, load, schedule, workers=2):
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.load = load
        self.schedule = schedule
        self.pending = {}

    def request(self, path, target, apply):
        self.cancel(target)
        if path in self.pending:
            self.pending[path][1][target] = apply
            return
        job = self.pool.submit(self.load, path)
        self.pending[path] = job, {target: apply}
        job.add_done_callback(lambda done: self.schedule(self._finish, path, done))

    def cancel(self, target):
        for path, (job, waiting) in list(self.pending.items()):
            if target in waiting:
                del waiting[target]
                if not waiting:
                    del self.pending[path]
                    job.cancel()
                break

    def _finish(self, path, job):
        if path not in self.pending or self.pending[path][0] is not job:
            return False
        _, waiting = self.pending.pop(path)
        try:
            result = job.result()
        except Exception:
            logging.exception("Image loading failed")
            result = None
        for target, apply in waiting.items():
            apply(target, result)
        return False

    def close(self):
        self.pending.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
