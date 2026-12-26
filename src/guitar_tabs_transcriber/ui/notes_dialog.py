from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..audio.pitch import DetectedNote, detect_notes
from ..scene import ClipState
from .timeline_canvas import time_label


class NotesResult(QObject):
    ready = Signal(list, list)


class NotesJob(QRunnable):
    def __init__(self, clips: tuple[ClipState, ...]) -> None:
        super().__init__()
        self.clips = clips
        self.cancelled = Event()
        self.result = NotesResult()

    def run(self) -> None:
        notes, errors = [], []
        for clip in self.clips:
            if self.cancelled.is_set():
                return
            try:
                notes.extend(detect_notes(clip, self.cancelled))
            except (OSError, ValueError, EOFError) as error:
                errors.append(f"{clip.path.name}: {error}")
        if not self.cancelled.is_set():
            self.result.ready.emit(notes, errors)


class NotesDialog(QDialog):
    def __init__(self, clips: tuple[ClipState, ...], parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Определение нот")
        self.resize(550, 400)
        self._message = QLabel("Анализ аудиоклипов…")
        self._message.setTextFormat(Qt.TextFormat.PlainText)
        self._message.setWordWrap(True)
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(("Начало", "Длительность", "Нота", "Частота, Гц"))
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self._message)
        layout.addWidget(self._table)
        layout.addWidget(buttons)
        self._job = NotesJob(clips)
        self.finished.connect(lambda _: self._job.cancelled.set())
        self._job.result.ready.connect(self._results)
        QThreadPool.globalInstance().start(self._job)

    @Slot(list, list)
    def _results(self, notes: list[DetectedNote], errors: list[str]) -> None:
        summary = f"Найдено нот: {len(notes)}" if notes else "Устойчивые одиночные ноты не найдены."
        self._message.setText("\n".join([summary, *errors]))
        self._table.setRowCount(len(notes))
        for index, note in enumerate(notes):
            values = (time_label(note.start), time_label(note.end - note.start), note.name, f"{note.frequency:.1f}")
            for column, value in enumerate(values):
                self._table.setItem(index, column, QTableWidgetItem(value))
