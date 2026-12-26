from pathlib import Path

from PySide6.QtCore import QFile, Qt, Slot
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .track_row import TrackKind, TrackRow


class TracksPanel(QWidget):
    def __init__(self, audio_directory: Path, video_directory: Path) -> None:
        super().__init__()
        self._directories = {"audio": audio_directory, "video": video_directory}
        self._numbers = {"audio": 0, "video": 0}
        self._rows: list[TrackRow] = []
        self._editing_enabled = True

        title = QLabel("Дорожки")
        title.setObjectName("sectionTitle")
        self._add = QPushButton("+")
        self._add.setObjectName("addTrackButton")
        self._add.setAccessibleName("Добавить дорожку")
        self._add.setToolTip("Добавить дорожку")
        menu = QMenu(self._add)
        menu.addAction("Аудиодорожка", lambda: self.add_track("audio"))
        menu.addAction("Видеодорожка", lambda: self.add_track("video"))
        self._add.setMenu(menu)

        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self._add)

        content = QWidget()
        content.setObjectName("tracksContent")
        self._row_layout = QVBoxLayout(content)
        self._row_layout.setContentsMargins(8, 8, 8, 8)
        self._row_layout.setSpacing(6)
        self._row_layout.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("tracksArea")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(scroll, 1)

    def add_track(self, kind: TrackKind) -> TrackRow:
        self._numbers[kind] += 1
        row = TrackRow(kind, self._numbers[kind], self._directories[kind])
        row.remove_requested.connect(lambda: self._remove_track(row))
        self._row_layout.insertWidget(len(self._rows), row)
        self._rows.append(row)
        row.set_editing_enabled(self._editing_enabled)
        return row

    def set_editing_enabled(self, enabled: bool) -> None:
        self._editing_enabled = enabled
        self._add.setEnabled(enabled)
        for row in self._rows:
            row.set_editing_enabled(enabled)

    def show_take(self, audio_path: Path, video_path: Path) -> None:
        for row in self._rows:
            row.set_clip(None)
        for kind, path in (("video", video_path), ("audio", audio_path)):
            row = self._first_track(kind)
            if row is None:
                row = self.add_track(kind)
            row.set_clip(path)

    @Slot(float)
    def set_live_audio_peak(self, peak: float | None) -> None:
        row = self._first_track("audio")
        if row is not None:
            row.set_live_peak(peak)

    def _first_track(self, kind: TrackKind) -> TrackRow | None:
        return next((row for row in self._rows if row.kind == kind), None)

    def _remove_track(self, row: TrackRow) -> None:
        if row.path is not None:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Удалить дорожку")
            dialog.setText(f"На дорожке открыт файл\n{row.path.name}")
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            if sum(other.path == row.path for other in self._rows) > 1:
                dialog.setInformativeText("Файл открыт и на других дорожках. Перемещение в корзину уберёт его с каждой.")
            only_track = dialog.addButton("Только дорожку", QMessageBox.ButtonRole.AcceptRole)
            trash = dialog.addButton("Дорожку и файл в корзину", QMessageBox.ButtonRole.DestructiveRole)
            cancel = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel)
            dialog.setEscapeButton(cancel)
            dialog.exec()
            choice = dialog.clickedButton()
            if choice is trash and not self._trash_clip(row.path):
                return
            if choice is not trash and choice is not only_track:
                return
        row.cancel_scan()
        self._rows.remove(row)
        self._row_layout.removeWidget(row)
        row.hide()
        row.deleteLater()

    def _trash_clip(self, path: Path) -> bool:
        matching_rows = [row for row in self._rows if row.path == path]
        for row in matching_rows:
            row.cancel_scan()
        file = QFile(str(path))
        if not file.moveToTrash():
            for row in matching_rows:
                row.set_clip(path)
            QMessageBox.warning(
                self, "Удаление файла", f"Не удалось переместить файл в корзину.\n{file.errorString()}"
            )
            return False

        for row in matching_rows:
            row.set_clip(None)
        return True
