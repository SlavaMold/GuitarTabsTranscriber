from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from ..rhythm import BEAT_UNITS, GRID_DIVISIONS, MAX_BEATS, MAX_BPM, MIN_BPM, ProjectSettings
from .metronome import MetronomeSounds, check_click_file


class ProjectSettingsDialog(QDialog):
    def __init__(
        self, project: ProjectSettings, sounds: MetronomeSounds, sounds_directory: Path, parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Параметры проекта")
        self.setMinimumWidth(430)
        self._sounds = sounds_directory
        self._files = {"beat": sounds.beat, "accent": sounds.accent}
        self._sound_buttons: dict[str, QPushButton] = {}
        self._bpm = QSpinBox()
        self._bpm.setRange(MIN_BPM, MAX_BPM)
        self._bpm.setValue(project.bpm)
        self._bpm.setToolTip("BPM — количество четвертных нот в минуту")
        self._beats = QSpinBox()
        self._beats.setRange(1, MAX_BEATS)
        self._beats.setValue(project.beats_per_bar)
        self._beats.setAccessibleName("Долей в такте")
        self._unit = QComboBox()
        self._unit.setAccessibleName("Длительность доли")
        for division in BEAT_UNITS:
            self._unit.addItem(str(division), division)
        self._unit.setCurrentIndex(self._unit.findData(project.beat_unit))
        self._grid = QComboBox()
        for division in GRID_DIVISIONS:
            self._grid.addItem(f"1/{division}" if division else "0,1 с", division)
        self._grid.setCurrentIndex(self._grid.findData(project.grid_division))

        form = QFormLayout()
        form.addRow("Темп (BPM)", self._bpm)
        signature = QHBoxLayout()
        signature.addWidget(self._beats)
        signature.addWidget(QLabel("/"))
        signature.addWidget(self._unit)
        signature.addStretch()
        form.addRow("Размер такта", signature)
        form.addRow("Шаг сетки", self._grid)

        metro = QGroupBox("Метроном")
        choice = QFormLayout(metro)
        self._volume = QSpinBox()
        self._volume.setRange(0, 100)
        self._volume.setSuffix(" %")
        self._volume.setValue(sounds.volume)
        choice.addRow("Громкость", self._volume)
        for kind, label in (("beat", "Обычная доля"), ("accent", "Первая доля")):
            pick = QPushButton()
            pick.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            pick.clicked.connect(lambda checked=False, kind=kind: self._choose_sound(kind))
            reset = QPushButton("Сбросить")
            reset.clicked.connect(lambda checked=False, kind=kind: self._set_sound(kind, None))
            row = QHBoxLayout()
            row.addWidget(pick, 1)
            row.addWidget(reset)
            self._sound_buttons[kind] = pick
            self._set_sound(kind, self._files[kind])
            choice.addRow(label, row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(metro)
        layout.addWidget(buttons)

    def _set_sound(self, kind: str, path: Path | None) -> None:
        self._files[kind] = path
        self._sound_buttons[kind].setText(path.name if path else "По умолчанию · выбрать WAV…")
        self._sound_buttons[kind].setToolTip(str(path) if path else "Выбрать свой WAV для этой доли")

    def _choose_sound(self, kind: str) -> None:
        try:
            self._sounds.mkdir(parents=True, exist_ok=True)
            current = self._files[kind] or self._sounds
        except OSError:
            current = self._files[kind] or self._sounds.parent
        filename, _ = QFileDialog.getOpenFileName(self, "Выбрать щелчок", str(current), "WAV (*.wav)")
        if filename:
            path = Path(filename).resolve()
            try:
                check_click_file(path)
            except ValueError as error:
                QMessageBox.warning(self, "Щелчок метронома", str(error))
            else:
                self._set_sound(kind, path)

    def project(self) -> ProjectSettings:
        return ProjectSettings(self._bpm.value(), self._beats.value(), self._unit.currentData(), self._grid.currentData())

    def sounds(self) -> MetronomeSounds:
        return MetronomeSounds(self._volume.value(), self._files["beat"], self._files["accent"])
