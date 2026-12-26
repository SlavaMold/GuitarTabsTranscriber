from pathlib import Path
from threading import Condition

import av
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from ..timeline import SECOND


class VideoFrameReader:
    def __init__(self, path: Path) -> None:
        self.file = av.open(str(path))
        self.stream = self.file.streams.video[0]
        self._frames = iter(self.file.decode(self.stream))
        self._current = None
        self._next = None
        self._image = QImage()

    def close(self) -> None:
        self.file.close()

    @staticmethod
    def _time(frame: av.VideoFrame) -> int:
        return round(frame.pts * frame.time_base * SECOND)

    def _read_frame(self) -> av.VideoFrame | None:
        return next((frame for frame in self._frames if frame.pts is not None), None)

    def image_at(self, timestamp: int) -> QImage:
        if self._current is None or not self._time(self._current) <= timestamp <= self._time(self._current) + SECOND:
            offset = int(timestamp / (self.stream.time_base * SECOND))
            self.file.seek(offset, stream=self.stream, backward=True)
            self._frames = iter(self.file.decode(self.stream))
            self._next = None
            self._current = self._read_frame()
            self._image = QImage()
        if self._current is None:
            return QImage()
        if self._next is None:
            self._next = self._read_frame()
        while self._next is not None and self._time(self._next) <= timestamp:
            self._current = self._next
            self._next = self._read_frame()
            self._image = QImage()
        if self._image.isNull():
            frame = np.ascontiguousarray(self._current.to_ndarray(format="rgb24"))
            height, width, _ = frame.shape
            self._image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_RGB888).copy()
        return self._image


class TimelinePreview(QThread):
    frame_ready = Signal(int, QImage)
    failed = Signal(int, str)

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self._condition = Condition()
        self._request: tuple[int, Path | None, int] | None = None
        self._stopping = False
        self._released_revision = -1

    def request(self, revision: int, path: Path | None, timestamp: int = 0) -> None:
        with self._condition:
            self._request = (revision, path, timestamp)
            self._condition.notify()
        if not self.isRunning():
            self.start()

    def shutdown(self) -> None:
        with self._condition:
            self._stopping = True
            self._condition.notify()
        self.wait()

    def release(self, revision: int) -> None:
        with self._condition:
            if self.isRunning():
                self._request = (revision, None, 0)
                self._condition.notify()
                self._condition.wait_for(lambda: self._released_revision == revision, timeout=2.0)

    def run(self) -> None:
        reader = None
        current_path = None
        try:
            while True:
                with self._condition:
                    self._condition.wait_for(lambda: self._request is not None or self._stopping)
                    if self._stopping:
                        return
                    revision, path, timestamp = self._request
                    self._request = None
                try:
                    if path != current_path:
                        if reader is not None:
                            reader.close()
                        reader = None
                        current_path = None
                        if path is not None:
                            reader = VideoFrameReader(path)
                            current_path = path
                    if path is None:
                        with self._condition:
                            self._released_revision = revision
                            self._condition.notify_all()
                    image = reader.image_at(timestamp) if reader is not None else QImage()
                    self.frame_ready.emit(revision, image)
                except (av.error.FFmpegError, OSError, ValueError, IndexError, BufferError) as error:
                    self.failed.emit(revision, str(error))
        finally:
            if reader is not None:
                reader.close()
