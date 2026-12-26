from math import isfinite, log10
from pathlib import Path
from typing import Literal

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
)

from ..audio.file_peak import FilePeakReader

TrackKind = Literal["audio", "video"]
LIVE_CLIP_THRESHOLD = 1 - 2 ** -23


class TrackRow(QFrame):
    remove_requested = Signal()

    def __init__(self, kind: TrackKind, number: int, media_directory: Path) -> None:
        super().__init__()
        self.kind = kind
        self.path: Path | None = None
        self._media_directory = media_directory
        self._file_peak: float | None = None
        self._file_status = ""
        self._live_peak: float | None = None
        self._reader: FilePeakReader | None = None

        self.setObjectName("trackRow")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        title = QLabel(f"{'Аудио' if kind == 'audio' else 'Видео'} {number}")
        title.setObjectName("trackTitle")
        self._volume = QSlider(Qt.Orientation.Horizontal)
        self._volume.setRange(0, 200)
        self._volume.setValue(100)
        self._volume.setAccessibleName(f"Громкость дорожки {title.text()}")
        self._volume_value = QLabel("100 %")
        self._volume_value.setFixedWidth(42)
        self._level = QProgressBar()
        self._level.setObjectName("trackMeter")
        self._level.setRange(0, 60)
        self._level.setTextVisible(False)
        self._level.setFixedHeight(8)
        self._level.setAccessibleName(f"Уровень сигнала дорожки {title.text()}")
        self._level.setToolTip("Пиковый уровень относительно цифрового максимума")
        self._level_text = QLabel()
        self._level_text.setObjectName("trackLevel")
        self._level_text.setFixedWidth(119)
        self._clip_timer = QTimer(self)
        self._clip_timer.setSingleShot(True)
        self._clip_timer.timeout.connect(self._render_peak)
        self._volume.valueChanged.connect(self._volume_changed)

        volume_row = QHBoxLayout()
        volume_row.addWidget(QLabel("Громкость"))
        volume_row.addWidget(self._volume, 1)
        volume_row.addWidget(self._volume_value)
        meter_row = QHBoxLayout()
        meter_row.addWidget(self._level, 1)
        meter_row.addWidget(self._level_text)
        levels = QVBoxLayout()
        levels.setSpacing(4)
        levels.addWidget(title)
        levels.addLayout(volume_row)
        levels.addLayout(meter_row)

        self._clip = QLabel("Файл не открыт")
        self._clip.setObjectName("trackClip")
        self._clip.setTextFormat(Qt.TextFormat.PlainText)
        self._clip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._clip.setMinimumWidth(70)
        self._clip.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._open = QPushButton("Открыть…")
        self._open.clicked.connect(self._choose_file)
        self._detach = QPushButton("Убрать файл")
        self._detach.setToolTip("Убрать файл с дорожки")
        self._detach.clicked.connect(lambda: self.set_clip(None))
        self._delete = QPushButton("Удалить")
        self._delete.setToolTip("Удалить дорожку")
        self._delete.clicked.connect(self.remove_requested.emit)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)
        layout.addLayout(levels, 2)
        layout.addWidget(self._clip, 3)
        layout.addWidget(self._open)
        layout.addWidget(self._detach)
        layout.addWidget(self._delete)
        self._editing_enabled = True
        self.set_clip(None)

    def set_editing_enabled(self, enabled: bool) -> None:
        self._editing_enabled = enabled
        self._open.setEnabled(enabled)
        self._detach.setEnabled(enabled and self.path is not None)
        self._delete.setEnabled(enabled)

    def set_clip(self, path: Path | None) -> None:
        self.cancel_scan()
        self.path = path.absolute() if path is not None else None
        self._file_peak = None
        self._file_status = "Измерение…" if self.path is not None else ""
        self._clip.setText(self.path.name if self.path is not None else "Файл не открыт")
        self._clip.setToolTip(str(self.path) if self.path is not None else "")
        self._level_text.setToolTip("")
        self._detach.setEnabled(self._editing_enabled and self.path is not None)
        self._render_peak()
        if self.path is not None:
            reader = FilePeakReader(self)
            reader.finished.connect(self._file_peak_ready)
            self._reader = reader
            reader.start(self.path)

    def cancel_scan(self) -> None:
        if self._reader is not None:
            self._reader.finished.disconnect(self._file_peak_ready)
            self._reader.stop()
            self._reader.deleteLater()
            self._reader = None

    def set_live_peak(self, peak: float | None) -> None:
        self._live_peak = peak
        if peak is None:
            self._clip_timer.stop()
        elif peak >= LIVE_CLIP_THRESHOLD or peak * self._volume.value() / 100 >= 1:
            self._clip_timer.start(450)
        self._render_peak()

    def _choose_file(self) -> None:
        formats = "Аудио (*.wav *.vaw)" if self.kind == "audio" else "Видео (*.mp4)"
        folder = self.path.parent if self.path is not None else self._media_directory
        filename, _ = QFileDialog.getOpenFileName(self, "Открыть файл", str(folder), formats)
        if not filename:
            return
        path = Path(filename)
        extensions = {".wav", ".vaw"} if self.kind == "audio" else {".mp4"}
        if path.suffix.lower() in extensions and path.is_file():
            self.set_clip(path)
        else:
            QMessageBox.warning(self, "Открытие файла", "Выбери существующий файл нужного формата.")

    def _file_peak_ready(self, peak: float | None, error: str) -> None:
        self.cancel_scan()
        self._file_peak = peak if peak is not None and isfinite(peak) else None
        self._file_status = "Ошибка чтения" if error else "Без звука"
        self._level_text.setToolTip(error)
        self._render_peak()

    def _volume_changed(self, value: int) -> None:
        self._volume_value.setText(f"{value} %")
        self._render_peak()

    def _render_peak(self) -> None:
        live = self._live_peak is not None
        source_peak = self._live_peak if live else self._file_peak
        peak = (source_peak or 0.0) * self._volume.value() / 100
        clipping = peak >= 1 or self._clip_timer.isActive()
        if live and source_peak is not None:
            clipping = clipping or source_peak >= LIVE_CLIP_THRESHOLD

        db = 20 * log10(peak) if peak > 0 else float("-inf")
        self._level.setValue(60 if clipping else round(min(60, max(0, db + 60))))
        if self._level.property("clipping") != clipping:
            self._level.setProperty("clipping", clipping)
            self._level.style().unpolish(self._level)
            self._level.style().polish(self._level)

        if clipping:
            label = "Клиппинг"
        elif source_peak is None:
            label = self._file_status
        else:
            kind = "Вход" if live else "Пик"
            label = f"{kind} {db:.1f} дБ" if peak > 0 else f"{kind} −∞ дБ"
        self._level_text.setText(label)
