from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, Qt, Slot
from PySide6.QtGui import QColor, QCloseEvent, QFont, QPaintEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..audio.live_pitch import LiveNote
from ..audio.models import AudioConfiguration
from ..audio.pitch import PitchReading, nearest_notes
from .styles import DIVIDER, EDITOR, MUTED, WORKSPACE_STYLE
from .tuner_thread import TunerThread

IN_TUNE_CENTS = 5
TUNED_COLOR = "#72c892"
DETUNED_COLOR = "#e5af70"


class TunerScale(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(70)
        self.cents: float | None = None

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(event.rect(), QColor(EDITOR))
        left, right = 27, self.width() - 27
        width = right - left
        painter.setPen(QPen(QColor(DIVIDER), 4))
        painter.drawLine(left, 27, right, 27)
        painter.setPen(QPen(QColor(TUNED_COLOR).darker(160), 4))
        center = (left + right) / 2
        zone = width * IN_TUNE_CENTS / 100
        painter.drawLine(QPointF(center - zone, 27), QPointF(center + zone, 27))

        for cents in (-50, -25, 0, 25, 50):
            x = left + (cents + 50) * width / 100
            painter.setPen(QColor(TUNED_COLOR if cents == 0 else MUTED))
            painter.drawLine(QPointF(x, 21), QPointF(x, 37))
            text = f"{cents:+d}" if cents else "0"
            painter.drawText(QRectF(x - 25, 42, 50, 19), Qt.AlignmentFlag.AlignCenter, text)
        if self.cents is not None:
            cents = min(50.0, max(-50.0, self.cents))
            x = left + (cents + 50) * width / 100
            painter.setPen(Qt.PenStyle.NoPen)
            color = TUNED_COLOR if abs(self.cents) <= IN_TUNE_CENTS else DETUNED_COLOR
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(x, 27), 7, 7)


class TunerDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("workspace")
        self.setStyleSheet(WORKSPACE_STYLE)
        self.setWindowTitle("Тюнер")
        self.resize(650, 505)
        self._configuration: AudioConfiguration | None = None
        self._worker: TunerThread | None = None
        self._stopping = False
        self._close_result: int | None = None
        self._starts: list[int] = []

        self._input = QLabel()
        self._mode = QComboBox()
        self._mode.setAccessibleName("Режим распознавания")
        self._mode.addItem("Одна нота · тюнер", False)
        self._mode.addItem("Несколько нот · эксперимент", True)
        self._mode.currentIndexChanged.connect(self._change_mode)
        self._status = QLabel("Готов к проверке")
        self._status.setWordWrap(True)
        for label in (self._input, self._status):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self._note = QLabel("—", alignment=Qt.AlignmentFlag.AlignCenter)
        self._note.setFont(QFont(self.font().family(), 40, QFont.Weight.Bold))
        self._detail = QLabel("Сыграй одну ноту после запуска проверки.", alignment=Qt.AlignmentFlag.AlignCenter)
        self._scale = TunerScale()
        self._neighbors = QLabel("Ближайшие ноты · —", alignment=Qt.AlignmentFlag.AlignCenter)
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(("Начало, мс", "Длительность, мс", "Нота", "Частота, Гц", "Центы"))
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._toggle = QPushButton("Начать проверку")
        self._toggle.clicked.connect(self._toggle_check)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self._toggle)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(self._input, 1)
        header.addWidget(self._mode)
        layout.addLayout(header)
        layout.addWidget(self._note)
        layout.addWidget(self._detail)
        layout.addWidget(self._scale)
        layout.addWidget(self._neighbors)
        layout.addWidget(self._status)
        layout.addWidget(self._table, 1)
        layout.addLayout(buttons)

    def set_configuration(self, configuration: AudioConfiguration) -> None:
        self._configuration = configuration
        self._input.setText(f"{configuration.device.name} · вход {configuration.input_channel}")

    @Slot()
    def _change_mode(self) -> None:
        polyphonic = self._mode.currentData()
        self._scale.setVisible(not polyphonic)
        self._neighbors.setVisible(not polyphonic)
        self._display_readings(())
        self._status.setText("Готов к проверке")

    @Slot()
    def _toggle_check(self) -> None:
        if self._worker is not None:
            self._stop()
        elif self._configuration is not None:
            self._table.setRowCount(0)
            self._starts.clear()
            self._display_readings(())
            self._status.setText("Открываю аудиовход…")
            worker = TunerThread(self._configuration, self, polyphonic=self._mode.currentData())
            worker.capture_started.connect(self._started)
            worker.pitch_changed.connect(self._display_readings)
            worker.notes_detected.connect(self._append_notes)
            worker.finished.connect(self._finished)
            self._worker = worker
            self._mode.setEnabled(False)
            self._toggle.setText("Завершить проверку")
            worker.start()

    @Slot()
    def _started(self) -> None:
        if not self._stopping:
            self._status.setText("Слушаю вход")
            self._status.setStyleSheet(f"color: {TUNED_COLOR};")

    def _stop(self) -> None:
        if self._worker is not None and not self._stopping:
            self._stopping = True
            self._toggle.setEnabled(False)
            self._status.setText("Завершаю проверку…")
            self._worker.request_stop()

    @Slot(object)
    def _display_readings(self, readings: tuple[PitchReading, ...]) -> None:
        if self._mode.currentData():
            self._note.setText("  ·  ".join(pitch.name for pitch in readings) if readings else "—")
            self._note.setStyleSheet(f"color: {TUNED_COLOR if readings else MUTED};")
            text = "   ·   ".join(f"{pitch.name} {pitch.frequency:.1f} Гц" for pitch in readings)
            self._detail.setText(text if readings else "Сыграй басовую струну, затем добавь верхнюю ноту.")
        else:
            self._display(readings[0] if readings else None)

    def _display(self, pitch: PitchReading | None) -> None:
        self._scale.cents = pitch.cents if pitch is not None else None
        self._scale.update()
        if pitch is None:
            self._note.setText("—")
            self._note.setStyleSheet(f"color: {MUTED};")
            self._detail.setText("Жду устойчивый звук струны.")
            self._neighbors.setText("Ближайшие ноты · —")
            return
        cents = pitch.cents
        in_tune = abs(cents) <= IN_TUNE_CENTS
        color = TUNED_COLOR if in_tune else DETUNED_COLOR
        direction = "В строю" if in_tune else "Выше" if cents > 0 else "Ниже"
        self._note.setText(pitch.name)
        self._note.setStyleSheet(f"color: {color};")
        self._detail.setText(f"{pitch.frequency:.2f} Гц · {direction} · {cents:+.1f} центов ({cents / 100:+.2f} полутона)")
        neighbors = "   ·   ".join(f"{item.name} {item.cents:+.0f} ц" for item in nearest_notes(pitch.frequency))
        self._neighbors.setText(f"Ближайшие ноты · {neighbors}")

    @Slot(list)
    def _append_notes(self, notes: list[LiveNote]) -> None:
        for note in notes:
            row = bisect_right(self._starts, note.start_ms)
            self._starts.insert(row, note.start_ms)
            self._table.insertRow(row)
            fields = (str(note.start_ms), str(note.end_ms - note.start_ms), note.pitch.name,
                      f"{note.pitch.frequency:.2f}", f"{note.pitch.cents:+.1f}")
            for column, value in enumerate(fields):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(row, column, item)
        self._table.scrollToBottom()

    @Slot()
    def _finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        self._display_readings(worker.last_readings)
        if not worker.last_readings:
            self._detail.setText("За эту проверку устойчивые ноты не найдены.")
        self._status.setStyleSheet("")
        losses = worker.stats is not None and (worker.stats.dropped_blocks or worker.stats.input_overflows)
        if worker.error:
            self._status.setText(f"Ошибка аудиовхода: {worker.error}")
        elif losses:
            self._status.setText("Проверка завершена. В аудиопотоке были пропуски.")
        else:
            self._status.setText("Проверка завершена")
        self._toggle.setText("Начать проверку")
        self._toggle.setEnabled(True)
        self._mode.setEnabled(True)
        self._stopping = False
        worker.deleteLater()
        result, self._close_result = self._close_result, None
        if result is not None:
            super().done(result)

    def done(self, result: int) -> None:
        if self._worker is not None:
            self._close_result = result
            self._stop()
        else:
            super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None:
            event.ignore()
            self.done(QDialog.DialogCode.Rejected)
        else:
            super().closeEvent(event)
