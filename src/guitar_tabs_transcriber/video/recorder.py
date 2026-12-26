from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QMediaCaptureSession, QMediaFormat, QMediaRecorder


class VideoRecorder(QObject):
    changed = Signal()
    finished = Signal(object, str)

    def __init__(self, session: QMediaCaptureSession, output_directory: Path) -> None:
        super().__init__(session)
        self._output_directory = output_directory.resolve()
        self._recorder = QMediaRecorder(self)
        self._recorder.setAutoStop(True)
        session.setRecorder(self._recorder)
        self._recorder.recorderStateChanged.connect(self._on_state_changed)
        self._recorder.errorOccurred.connect(self._on_error)
        self._destination: Path | None = None
        self._stopping = False
        self._error = ""

    @property
    def busy(self) -> bool:
        return self._destination is not None

    @property
    def stopping(self) -> bool:
        return self._stopping

    @property
    def recording(self) -> bool:
        return (
            self.busy and not self.stopping
            and self._recorder.recorderState() == QMediaRecorder.RecorderState.RecordingState
        )

    def start(self, *, stem: str | None = None) -> None:
        if self.busy:
            raise RuntimeError("Видеозапись уже запущена.")

        media_format = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
        media_format.setVideoCodec(QMediaFormat.VideoCodec.H264)
        if not media_format.isSupported(QMediaFormat.ConversionMode.Encode):
            raise RuntimeError("Qt не может записывать MP4 с видео H.264 на этом компьютере.")

        self._output_directory.mkdir(parents=True, exist_ok=True)
        if stem is None:
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            stem = f"take-{timestamp}-{uuid4().hex[:8]}"
        destination = self._output_directory / f"{stem}.mp4"
        if destination.exists():
            raise FileExistsError(destination)
        self._destination = destination
        self._stopping = False
        self._error = ""
        self._recorder.setMediaFormat(media_format)
        self._recorder.setOutputLocation(QUrl.fromLocalFile(str(self._temporary_path(destination))))
        self.changed.emit()
        if not self._error:
            self._recorder.record()

    def stop(self) -> None:
        if not self.busy or self._stopping:
            return

        self._stopping = True
        self.changed.emit()
        if self._recorder.recorderState() == QMediaRecorder.RecorderState.StoppedState:
            QTimer.singleShot(0, self._finish)
        else:
            self._recorder.stop()

    def _on_state_changed(self, state: QMediaRecorder.RecorderState) -> None:
        if not self.busy:
            return
        self.changed.emit()
        if state == QMediaRecorder.RecorderState.StoppedState:
            # The backend can report an encoder error alongside this state change.
            QTimer.singleShot(0, self._finish)

    def _on_error(self, _error: QMediaRecorder.Error, message: str) -> None:
        if self.busy:
            self._error = message or "Ошибка видеозаписи."
            self.stop()

    def _finish(self) -> None:
        destination = self._destination
        if (
            destination is None
            or self._recorder.recorderState() != QMediaRecorder.RecorderState.StoppedState
        ):
            return

        temporary = self._temporary_path(destination)
        saved = None
        error = self._error
        try:
            if not error:
                if self._recorder.duration() <= 0 or not temporary.is_file():
                    raise RuntimeError("Камера не передала кадры для записи.")
                if destination.exists():
                    raise FileExistsError(destination)
                temporary.rename(destination)
                saved = destination
        except (OSError, RuntimeError) as cause:
            error = str(cause)

        if saved is None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cause:
                error = f"{error}\n{cause}"

        self._destination = None
        self._stopping = False
        self._error = ""
        self.changed.emit()
        self.finished.emit(saved, error)

    @staticmethod
    def _temporary_path(destination: Path) -> Path:
        return destination.with_name(f".{destination.stem}.part.mp4")
