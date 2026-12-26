from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioBuffer, QAudioDecoder, QAudioFormat


def buffer_peak(buffer: QAudioBuffer) -> float:
    sample_format = buffer.format().sampleFormat()
    if sample_format == QAudioFormat.SampleFormat.Float:
        samples = np.frombuffer(buffer.constData(), dtype=np.float32)
        return float(np.max(np.abs(samples), initial=0))

    integer_formats = {
        QAudioFormat.SampleFormat.UInt8: (np.uint8, 128, 128),
        QAudioFormat.SampleFormat.Int16: (np.int16, 0, 32768),
        QAudioFormat.SampleFormat.Int32: (np.int32, 0, 2147483648),
    }
    dtype, midpoint, scale = integer_formats[sample_format]
    samples = np.frombuffer(buffer.constData(), dtype=dtype)
    return max(
        (int(samples.max()) - midpoint) / (scale - 1),
        (midpoint - int(samples.min())) / scale,
    )


class FilePeakReader(QObject):
    """Read the maximum sample level without routing audio to a speaker."""

    finished = Signal(object, str)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._decoder = QAudioDecoder(self)
        self._decoder.bufferReady.connect(self._read_buffer)
        self._decoder.finished.connect(self._finish)
        self._decoder.error.connect(self._on_error)
        self._peak: float | None = None
        self._running = False

    def start(self, path: Path) -> None:
        self._running = True
        self._decoder.setSource(QUrl.fromLocalFile(str(path)))
        if self._running:
            self._decoder.start()

    def stop(self) -> None:
        self._running = False
        self._decoder.stop()
        self._decoder.setSource(QUrl())

    def _read_buffer(self) -> None:
        buffer = self._decoder.read()
        if not self._running or not buffer.isValid() or buffer.sampleCount() == 0:
            return
        try:
            peak = buffer_peak(buffer)
        except (KeyError, ValueError):
            self._deliver_result(None, "Формат аудио не поддерживается для измерения уровня.")
            return
        self._peak = max(self._peak or 0.0, peak)

    def _finish(self) -> None:
        if self._running:
            self._deliver_result(self._peak, "")

    def _on_error(self, _error: QAudioDecoder.Error) -> None:
        if self._running:
            message = self._decoder.errorString()
            detail = message.casefold()
            no_audio = "no audio" in detail or "doesn't contain an audio stream" in detail
            self._deliver_result(None, "" if no_audio else (message or "Не удалось прочитать аудио."))

    def _deliver_result(self, peak: float | None, error: str) -> None:
        self._running = False
        # The recipient can release the decoder once Qt has unwound the current callback.
        QTimer.singleShot(0, self, lambda: self.finished.emit(peak, error))
