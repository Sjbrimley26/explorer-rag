"""Folder watcher: debounce filesystem events, then run the idempotent incremental indexer."""

from __future__ import annotations

import threading
import time


class Debouncer:
    """Collapse bursts of events into one callback ``quiet`` seconds after the last event."""

    def __init__(self, fn, quiet: float = 1.0):
        self.fn, self.quiet = fn, quiet
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def poke(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self.quiet, self.fn)
            self._timer.daemon = True
            self._timer.start()

    def cancel(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()


def _start_observer(handler, root: str):
    """Native observer; on an inotify instance/watch limit fall back to stat polling."""
    from watchdog.observers import Observer
    from watchdog.observers.polling import PollingObserver

    for cls, kw in ((Observer, {}), (PollingObserver, {"timeout": 1})):
        obs = cls(**kw)
        try:
            obs.schedule(handler, root, recursive=True)
            obs.start()
            return obs
        except OSError:
            obs.stop() if obs.is_alive() else None
    raise OSError(f"cannot watch {root}")


class FolderWatcher:
    """One observer per root; every event burst triggers ``reindex(root)`` after ``quiet`` seconds."""

    def __init__(self, reindex, quiet: float = 1.0):
        self.reindex, self.quiet = reindex, quiet
        self._watches: dict[str, tuple] = {}
        self.backend: dict[str, str] = {}

    def add(self, root: str) -> None:
        from watchdog.events import FileSystemEventHandler

        if root in self._watches:
            return
        deb = Debouncer(lambda r=root: self.reindex(r), self.quiet)

        class H(FileSystemEventHandler):
            def on_any_event(self, event):
                if event.event_type in ("opened", "closed_no_write"):
                    return
                deb.poke()

        obs = _start_observer(H(), root)
        self._watches[root] = (obs, deb)
        self.backend[root] = type(obs).__name__

    def remove(self, root: str) -> None:
        obs, deb = self._watches.pop(root, (None, None))
        if obs:
            deb.cancel()
            obs.stop()
            obs.join(timeout=5)

    def stop(self) -> None:
        for root in list(self._watches):
            self.remove(root)


def wait_for(cond, timeout: float = 10.0, step: float = 0.1) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False
