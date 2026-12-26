import logging
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QThread, Signal

from ..audio.models import AudioConfiguration
from ..audio.recorder import record_wav


class RecordingThread(QThread):
    capture_started = Signal()
    peak_changed = Signal(float)

    def __init__(
        self,
        configuration: AudioConfiguration,
        output_directory: Path,
        parent: QObject,
        *,
        stem: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._configuration = configuration
        self._output_directory = output_directory
        self._stem = stem
        self._stop_requested = Event()
        self.output_path: Path | None = None
        self.error: str | None = None

    def request_stop(self) -> None:
        self._stop_requested.set()

    def run(self) -> None:
        try:
            self.output_path = record_wav(
                self._configuration,
                self._output_directory,
                self._stop_requested,
                on_started=self.capture_started.emit,
                stem=self._stem,
                on_peak=self.peak_changed.emit,
            )
        except Exception as error:
            logging.exception("WAV recording failed")
            self.error = str(error)
