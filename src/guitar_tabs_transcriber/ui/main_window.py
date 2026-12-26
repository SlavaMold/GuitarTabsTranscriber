import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtMultimedia import QMediaCaptureSession, QMediaDevices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..audio.backend import sd
from ..audio.device import AudioDeviceManager
from ..audio.models import AudioConfiguration
from ..recording_session import reserve_session_name
from ..video.recorder import VideoRecorder
from .camera_preview import CameraPreview
from .devices_dialog import DevicesDialog
from .recording_thread import RecordingThread
from .styles import WORKSPACE_STYLE
from .tracks_panel import TracksPanel


@dataclass
class SessionRecording:
    name: str
    stopping: bool = False
    audio_path: Path | None = None
    video_path: Path | None = None
    errors: list[str] = field(default_factory=list)


class MainWindow(QMainWindow):
    def __init__(self, output_directory: Path) -> None:
        super().__init__()
        self.setWindowTitle("GuitarToTabs Transcriber")
        self.resize(1080, 760)
        self.setMinimumSize(720, 560)
        self._output_directory = output_directory
        self._configuration: AudioConfiguration | None = None
        self._recording: RecordingThread | None = None
        self._session_recording: SessionRecording | None = None
        self._close_after_recording = False

        self._session = QMediaCaptureSession(self)
        self._preview = CameraPreview(self._session)
        self._preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._preview.failed.connect(self._on_camera_error)
        self._video = VideoRecorder(self._session, output_directory.parent / "video")
        self._video.changed.connect(self._update_video_controls)
        self._video.finished.connect(self._video_finished)

        options = self.menuBar().addMenu("&Параметры")
        self._devices_action = options.addAction("&Устройства…")
        self._devices_action.triggered.connect(self._select_devices)
        self._devices_button = QPushButton("Устройства…")
        self._devices_button.clicked.connect(self._select_devices)

        self._audio_button = QPushButton("Начать аудиозапись")
        self._audio_button.clicked.connect(self._toggle_audio)
        self._video_button = QPushButton("Начать видеозапись")
        self._video_button.setObjectName("videoButton")
        self._video_button.clicked.connect(self._toggle_video)
        self._session_button = QPushButton("Начать общую запись")
        self._session_button.setObjectName("sessionButton")
        self._session_button.clicked.connect(self._toggle_session_recording)
        self._status = QLabel()
        self._status.setObjectName("recordingStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)

        self._build_workspace()

    def _build_workspace(self) -> None:
        workspace = QWidget(self)
        workspace.setObjectName("workspace")
        workspace.setStyleSheet(WORKSPACE_STYLE)
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        monitor = QFrame(workspace)
        monitor.setObjectName("section")
        monitor_layout = QVBoxLayout(monitor)
        monitor_layout.setContentsMargins(14, 12, 14, 14)
        monitor_layout.setSpacing(10)
        monitor_header = QHBoxLayout()
        monitor_title = QLabel("Мониторинг")
        monitor_title.setObjectName("sectionTitle")
        monitor_header.addWidget(monitor_title)
        monitor_header.addStretch()
        monitor_header.addWidget(self._devices_button)
        monitor_layout.addLayout(monitor_header)

        cameras = QHBoxLayout()
        cameras.setSpacing(12)
        for name, preview in (("Камера 1", self._preview), ("Камера 2", None)):
            panel = QVBoxLayout()
            panel.setSpacing(6)
            title = QLabel(name)
            title.setObjectName("cameraTitle")
            panel.addWidget(title)
            canvas = QFrame()
            canvas.setObjectName("cameraCanvas")
            canvas.setMinimumHeight(100)
            if preview is not None:
                canvas_layout = QVBoxLayout(canvas)
                canvas_layout.setContentsMargins(2, 2, 2, 2)
                canvas_layout.addWidget(preview)
            panel.addWidget(canvas, 1)
            cameras.addLayout(panel, 1)
        monitor_layout.addLayout(cameras, 1)
        layout.addWidget(monitor, 1)

        tracks = QFrame(workspace)
        tracks.setObjectName("section")
        tracks_layout = QVBoxLayout(tracks)
        tracks_layout.setContentsMargins(14, 12, 14, 14)
        tracks_layout.setSpacing(10)
        self._tracks = TracksPanel(self._output_directory, self._output_directory.parent / "video")
        tracks_layout.addWidget(self._tracks, 1)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        controls.addWidget(self._audio_button)
        controls.addWidget(self._video_button)
        controls.addWidget(self._session_button)
        controls.addWidget(self._status, 1)
        tracks_layout.addLayout(controls)
        layout.addWidget(tracks, 1)
        self.setCentralWidget(workspace)

    def _show_status(self, message: str, details: str = "") -> None:
        self._status.setText(message)
        self._status.setToolTip(details or message)

    def _show_recording_error(self, message: str, details: str = "") -> None:
        self._show_status(message, details)
        if self._close_after_recording:
            self._close_after_recording = False
            self._audio_button.setEnabled(self._recording is None)
            self._update_video_controls()

    def _update_shared_controls(self) -> None:
        session = self._session_recording
        idle = self._recording is None and not self._video.busy and session is None
        self._devices_action.setEnabled(idle and not self._close_after_recording)
        self._devices_button.setEnabled(idle and not self._close_after_recording)
        self._tracks.set_editing_enabled(idle and not self._close_after_recording)

        if session is None:
            text = "Начать общую запись"
        elif session.stopping:
            text = "Сохранение сеанса…"
        else:
            text = "Завершить общую запись"
        self._session_button.setText(text)
        can_stop = session is not None and not session.stopping
        self._session_button.setEnabled((idle or can_stop) and not self._close_after_recording)
        self._set_recording_style(self._session_button, session is not None)

    @staticmethod
    def _set_recording_style(button: QPushButton, recording: bool) -> None:
        if button.property("recording") != recording:
            button.setProperty("recording", recording)
            button.style().unpolish(button)
            button.style().polish(button)

    @Slot()
    def _select_devices(self) -> None:
        if self._recording is not None or self._video.busy or self._session_recording is not None:
            self._show_status("Заверши запись, чтобы изменить устройства.")
            return
        try:
            devices = [
                device for device in AudioDeviceManager().list_devices()
                if device.host_api == "ASIO" and device.max_input_channels > 0
            ]
        except sd.PortAudioError as error:
            devices = []
            self._show_status("Не удалось получить список входов ASIO.", str(error))

        dialog = DevicesDialog(
            devices, QMediaDevices.videoInputs(), self._configuration, self._preview.device, self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if devices:
                self._configuration = dialog.audio_configuration()
            self._preview.select_device(dialog.camera_device())
        dialog.deleteLater()

    @Slot()
    def _toggle_audio(self) -> None:
        if self._session_recording is not None:
            return
        if self._recording is not None:
            self._stop_audio()
            return
        if self._configuration is None:
            self._select_devices()
        if self._configuration is not None:
            self._show_status("")
            self._start_audio(self._configuration)

    def _start_audio(self, configuration: AudioConfiguration, *, stem: str | None = None) -> None:
        self._audio_button.setEnabled(False)
        self._audio_button.setText("Запуск аудиозаписи…")
        worker = RecordingThread(configuration, self._output_directory, self, stem=stem)
        worker.capture_started.connect(self._audio_started)
        worker.peak_changed.connect(self._tracks.set_live_audio_peak)
        worker.finished.connect(self._audio_finished)
        self._recording = worker
        self._update_shared_controls()
        worker.start()

    @Slot()
    def _audio_started(self) -> None:
        session = self._session_recording
        if self._close_after_recording or (session is not None and session.stopping):
            return
        self._audio_button.setText("Завершить аудиозапись")
        self._audio_button.setEnabled(session is None)
        self._set_recording_style(self._audio_button, True)
        if session is not None:
            if not self._preview.active:
                self._stop_session_recording("Камера отключилась во время запуска.")
                return
            try:
                self._video.start(stem=session.name)
            except (RuntimeError, OSError) as error:
                self._stop_session_recording(f"Видео: {error}")
            else:
                if not session.stopping:
                    self._show_status(f"Идёт запись сеанса {session.name}")

    def _stop_audio(self) -> None:
        if self._recording is not None:
            self._audio_button.setText("Сохранение аудио…")
            self._audio_button.setEnabled(False)
            self._recording.request_stop()

    @Slot()
    def _audio_finished(self) -> None:
        worker = self._recording
        if worker is None:
            return
        self._recording = None
        self._tracks.set_live_audio_peak(None)
        self._audio_button.setText("Начать аудиозапись")
        session = self._session_recording
        self._audio_button.setEnabled(session is None and not self._close_after_recording)
        self._set_recording_style(self._audio_button, False)
        self._update_shared_controls()
        worker.deleteLater()

        if session is not None:
            session.audio_path = worker.output_path
            if worker.error is not None:
                self._stop_session_recording(f"Аудио: {worker.error}")
            else:
                self._finish_session_recording()
            return

        if worker.error is not None:
            self._show_recording_error(f"Аудио: {worker.error}")
        elif worker.output_path is not None:
            self._show_status(f"Аудио сохранено: {worker.output_path.name}", str(worker.output_path))
        self._close_when_ready()

    @Slot()
    def _toggle_video(self) -> None:
        if self._session_recording is not None:
            return
        if self._video.busy:
            self._video.stop()
            return
        if self._preview.device is None:
            self._select_devices()
        if self._preview.device is None:
            return
        if not self._preview.active:
            self._show_status("Камера ещё не открыта. Проверь разрешение и предпросмотр.")
            return

        self._show_status("")
        try:
            self._video.start()
        except (RuntimeError, OSError) as error:
            self._show_status(f"Видео: {error}")

    @Slot()
    def _update_video_controls(self) -> None:
        if self._video.stopping:
            text = "Сохранение видео…"
        elif self._video.busy:
            text = "Завершить видеозапись"
        else:
            text = "Начать видеозапись"
        self._video_button.setText(text)
        self._video_button.setEnabled(
            self._session_recording is None and not self._video.stopping and not self._close_after_recording
        )
        self._set_recording_style(self._video_button, self._video.busy)
        self._update_shared_controls()

    @Slot(object, str)
    def _video_finished(self, output_path: Path | None, error: str) -> None:
        session = self._session_recording
        if session is not None:
            session.video_path = output_path
            if error:
                self._stop_session_recording(f"Видео: {error}")
            elif not session.stopping:
                self._stop_session_recording("Видеопоток завершился раньше остановки сеанса.")
            else:
                self._finish_session_recording()
            return

        if error:
            self._show_recording_error(f"Видео: {error}")
        elif output_path is not None:
            self._show_status(f"Видео сохранено: {output_path.name}", str(output_path))
        self._close_when_ready()

    @Slot(str)
    def _on_camera_error(self, message: str) -> None:
        if self._session_recording is not None:
            self._stop_session_recording(f"Камера: {message}")
            return
        self._show_status(f"Камера: {message}")
        self._video.stop()

    @Slot()
    def _toggle_session_recording(self) -> None:
        if self._session_recording is not None:
            self._stop_session_recording()
            return
        if self._recording is not None or self._video.busy:
            return
        if self._configuration is None or self._preview.device is None:
            self._select_devices()
        if self._configuration is None or not self._preview.active:
            self._show_status("Выбери аудиовход и дождись изображения с камеры 1.")
            return

        choice = QMessageBox.question(
            self,
            "Новый дубль",
            "После успешной записи все клипы будут убраны со сцены. "
            "В дорожки попадут файлы нового дубля. Начать запись?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return

        try:
            name = reserve_session_name(self._output_directory.parent)
        except (OSError, sqlite3.Error) as error:
            self._show_status(f"Не удалось создать сеанс: {error}")
            return

        self._session_recording = SessionRecording(name)
        self._show_status("Ожидание сигнала с аудиовхода…")
        self._update_video_controls()
        self._start_audio(self._configuration, stem=name)

    def _stop_session_recording(self, error: str = "") -> None:
        session = self._session_recording
        if session is None:
            return
        if error:
            session.errors.append(error)
        if not session.stopping:
            session.stopping = True
            self._update_shared_controls()
            self._stop_audio()
            self._video.stop()
        self._finish_session_recording()

    def _finish_session_recording(self) -> None:
        session = self._session_recording
        if session is None or self._recording is not None or self._video.busy:
            return
        self._session_recording = None
        self._audio_button.setEnabled(not self._close_after_recording)
        self._update_video_controls()

        paths = [path for path in (session.audio_path, session.video_path) if path is not None]
        if session.audio_path is not None and session.video_path is not None and not session.errors:
            self._tracks.show_take(session.audio_path, session.video_path)
            self._show_status(f"Сеанс сохранён: {session.name}", "\n".join(map(str, paths)))
        else:
            message = f"Сеанс {session.name} неполный. {' '.join(session.errors)}".strip()
            if paths:
                message += " Сохранено: " + ", ".join(path.suffix.lstrip(".").upper() for path in paths)
            self._show_recording_error(message, "\n".join([message, *map(str, paths)]))
        self._close_when_ready()

    def _close_when_ready(self) -> None:
        if (
            self._close_after_recording
            and self._session_recording is None
            and self._recording is None
            and not self._video.busy
        ):
            self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._session_recording is None and self._recording is None and not self._video.busy:
            self._preview.select_device(None)
            super().closeEvent(event)
            return
        event.ignore()
        self._close_after_recording = True
        self._audio_button.setEnabled(False)
        self._video_button.setEnabled(False)
        self._update_shared_controls()
        if self._session_recording is not None:
            self._stop_session_recording()
        else:
            self._stop_audio()
            self._video.stop()
