from pathlib import Path
from threading import Event, Lock

import av
from PySide6.QtCore import QObject, QRunnable, Signal

from ..timeline import inspect_clip


class ClipLoadResult(QObject):
    ready = Signal(int, object, str)


class ClipLoader(QRunnable):
    def __init__(self, path: Path, *, video: bool, serial: int) -> None:
        super().__init__()
        self.path = path
        self.video = video
        self.serial = serial
        self.cancelled = Event()
        self._source_closed = Event()
        self._source_closed.set()
        self._source_lock = Lock()
        self.result = ClipLoadResult()

    def cancel(self) -> None:
        with self._source_lock:
            self.cancelled.set()
        # On Windows the media file must be closed before it can be moved to the trash.
        self._source_closed.wait(timeout=2.0)

    def run(self) -> None:
        with self._source_lock:
            if self.cancelled.is_set():
                return
            self._source_closed.clear()
        try:
            clip = inspect_clip(self.path, video=self.video, cancelled=self.cancelled)
        except (av.error.FFmpegError, OSError, ValueError) as error:
            clip = None
            problem = str(error)
        else:
            problem = ""
        finally:
            self._source_closed.set()
        if not self.cancelled.is_set():
            self.result.ready.emit(self.serial, clip, problem)
