from math import log10
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QProgressBar,
    QSlider, QToolButton, QVBoxLayout,
)

from ..scene import TrackKind
from ..timeline import Clip

TRACK_HEIGHT = 70
TRACK_TITLES = {"audio": "Аудио", "video": "Видео", "tab": "Tab"}


class TrackRow(QFrame):
    remove_requested = Signal()
    file_requested = Signal(object)
    gain_edited = Signal()

    def __init__(self, kind: TrackKind, number: int, media_directory: Path | None = None) -> None:
        super().__init__()
        self.kind = kind
        self.number = number
        self.clips: list[Clip] = []
        self._live_peak: float | None = None
        self._media_directory = media_directory

        self.setObjectName("trackRow")
        self.setFixedHeight(TRACK_HEIGHT)
        title = QLabel(f"{TRACK_TITLES[kind]} {number}")
        title.setObjectName("trackTitle")
        self._actions = QToolButton()
        self._actions.setText("⋯")
        self._actions.setAccessibleName(f"Управление дорожкой {title.text()}")
        self._actions.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self._actions)
        if kind != "tab":
            menu.addAction("Открыть файл…", self._choose_file)
        menu.addAction("Удалить дорожку…", self.remove_requested.emit)
        self._actions.setMenu(menu)
        title_row = QHBoxLayout()
        title_row.addWidget(title, 1)
        title_row.addWidget(self._actions)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 4)
        layout.setSpacing(2)
        layout.addLayout(title_row)
        if kind != "audio":
            layout.addStretch()
            return

        self._volume = QSlider(Qt.Orientation.Horizontal)
        self._volume.setRange(0, 200)
        self._volume.setValue(100)
        self._volume.setAccessibleName(f"Громкость дорожки {title.text()}")
        self._volume_value = QLabel("100 %")
        self._volume_value.setFixedWidth(40)
        self._level = QProgressBar()
        self._level.setObjectName("trackMeter")
        self._level.setRange(0, 60)
        self._level.setValue(0)
        self._level.setTextVisible(False)
        self._level.setFixedHeight(7)
        self._level.setToolTip("Пиковый уровень относительно цифрового максимума")
        self._level_text = QLabel()
        self._level_text.setObjectName("trackLevel")
        self._level_text.setFixedWidth(82)
        self._clip_timer = QTimer(self, singleShot=True)
        self._clip_timer.timeout.connect(self._render_peak)
        self._volume.valueChanged.connect(self._volume_changed)
        self._volume.sliderReleased.connect(self.gain_edited.emit)

        volume = QHBoxLayout()
        self._volume.setToolTip("Громкость дорожки")
        decrease = QToolButton()
        decrease.setText("−")
        decrease.setAccessibleName("Уменьшить громкость на 1 %")
        decrease.setToolTip(decrease.accessibleName())
        decrease.clicked.connect(lambda: self.set_volume(self.volume - 1))
        increase = QToolButton()
        increase.setText("+")
        increase.setAccessibleName("Увеличить громкость на 1 %")
        increase.setToolTip(increase.accessibleName())
        increase.clicked.connect(lambda: self.set_volume(self.volume + 1))
        volume.addWidget(decrease)
        volume.addWidget(self._volume, 1)
        volume.addWidget(increase)
        volume.addWidget(self._volume_value)
        meter = QHBoxLayout()
        meter.addWidget(self._level, 1)
        meter.addWidget(self._level_text)
        layout.addLayout(volume)
        layout.addLayout(meter)

    def gain(self) -> float:
        return self.volume / 100

    @property
    def volume(self) -> int:
        return self._volume.value() if self.kind == "audio" else 100

    def set_volume(self, value: int) -> None:
        if self.kind == "audio":
            self._volume.setValue(value)

    def set_editing_enabled(self, enabled: bool) -> None:
        self._actions.setEnabled(enabled)

    def update_media(self) -> None:
        self._render_peak()

    def set_live_peak(self, peak: float | None) -> None:
        if self.kind != "audio":
            return
        self._live_peak = peak
        if peak is None:
            self._clip_timer.stop()
        elif peak >= 1 - 2 ** -23 or peak * self.gain() >= 1:
            self._clip_timer.start(450)
        self._render_peak()

    def _choose_file(self) -> None:
        formats = "Аудио (*.wav *.vaw)" if self.kind == "audio" else "Видео (*.mp4)"
        folder = self.clips[-1].path.parent if self.clips else self._media_directory
        filename, _ = QFileDialog.getOpenFileName(self, "Открыть файл", str(folder), formats)
        if not filename:
            return
        path = Path(filename)
        extensions = {".wav", ".vaw"} if self.kind == "audio" else {".mp4"}
        if path.suffix.lower() in extensions and path.is_file():
            self.file_requested.emit(path)
        else:
            QMessageBox.warning(self, "Открытие файла", "Выбери существующий файл нужного формата.")

    def _volume_changed(self, value: int) -> None:
        self._volume_value.setText(f"{value} %")
        self._render_peak()
        if not self._volume.isSliderDown():
            self.gain_edited.emit()

    def _render_peak(self) -> None:
        if self.kind != "audio":
            return
        live = self._live_peak is not None
        source = self._live_peak if live else max((clip.peak for clip in self.clips), default=0.0)
        peak = source * self.gain()
        clipping = peak >= 1 or self._clip_timer.isActive()
        clipping = clipping or (live and source >= 1 - 2 ** -23)
        clipping = clipping or (not live and self.gain() >= 1 and source >= 32767 / 32768)
        db = 20 * log10(peak) if peak > 0 else float("-inf")
        self._level.setValue(60 if clipping else round(min(60, max(0, db + 60))))
        if self._level.property("clipping") != clipping:
            self._level.setProperty("clipping", clipping)
            self._level.style().unpolish(self._level)
            self._level.style().polish(self._level)
        if clipping:
            label = "Клиппинг"
        elif live or self.clips:
            label = f"{db:.1f} дБ" if peak > 0 else "−∞ дБ"
        else:
            label = ""
        self._level_text.setText(label)
