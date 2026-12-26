from dataclasses import dataclass, replace

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QPolygon
from PySide6.QtWidgets import QMenu, QWidget

from ..rhythm import SECOND, ProjectSettings
from ..timeline import Clip, overlaps, snap_time, trim_clip
from .styles import ACCENT, DIVIDER, EDITOR, MUTED, PANEL, TEXT
from .track_row import TRACK_HEIGHT, TrackRow

RULER_HEIGHT = 29
PIXELS_PER_SECOND = 100


@dataclass
class RecordingSpan:
    start: int
    end: int
    started_ns: int | None = None


def time_label(position: int) -> str:
    seconds, milliseconds = divmod(position // 1000, 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


class TimelineCanvas(QWidget):
    seek_requested = Signal("qlonglong")
    drag_started = Signal()
    drag_finished = Signal()
    clip_moved = Signal()
    split_requested = Signal(object, object, "qlonglong")
    delete_requested = Signal(object, object)
    step_requested = Signal(int, bool)

    def __init__(self, rows: list[TrackRow]) -> None:
        super().__init__()
        self.rows = rows
        self.recording: dict[TrackRow, RecordingSpan] = {}
        self.position = 0
        self.settings = ProjectSettings()
        self.editing_enabled = True
        self._pressed: TrackRow | None = None
        self._clip: Clip | None = None
        self._original: Clip | None = None
        self._edge = ""
        self._press_x = 0
        self._press_y = 0
        self._drag_offset = 0
        self._dragging = False
        self._scrubbing = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.update_extent()

    @staticmethod
    def x_at(position: int) -> int:
        return round(position * PIXELS_PER_SECOND / SECOND)

    @staticmethod
    def time_at(x: int) -> int:
        return max(0, round(x * SECOND / PIXELS_PER_SECOND))

    def update_extent(self) -> None:
        last = max((clip.end for row in self.rows for clip in row.clips), default=0)
        width = min(16_777_215, max(320, self.x_at(max(last, self.position)) + 120))
        self.setMinimumSize(width, RULER_HEIGHT + len(self.rows) * TRACK_HEIGHT)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(EDITOR))
        painter.fillRect(0, 0, self.width(), RULER_HEIGHT, QColor(PANEL))
        self._paint_grid(painter, event.rect())
        painter.setPen(QColor(DIVIDER))
        for index, row in enumerate(self.rows):
            y = RULER_HEIGHT + index * TRACK_HEIGHT
            painter.drawLine(0, y, self.width(), y)
            if row.kind == "tab":
                painter.setPen(QColor("#65727c"))
                for string in range(6):
                    string_y = y + 15 + string * 8
                    painter.drawLine(event.rect().left(), string_y, event.rect().right(), string_y)
            for clip in row.clips:
                self._paint_clip(painter, row, clip, index, event.rect())
            span = self.recording.get(row)
            if span is not None:
                self._paint_recording(painter, span, index, event.rect())
            painter.setPen(QColor(DIVIDER))
        y = RULER_HEIGHT + len(self.rows) * TRACK_HEIGHT
        painter.drawLine(0, y, self.width(), y)

        x = self.x_at(self.position)
        if event.rect().left() - 5 <= x <= event.rect().right() + 5:
            cursor = QColor("#f48784") if self.recording else QColor(ACCENT).lighter(145)
            painter.setPen(QPen(cursor, 1))
            painter.setBrush(cursor)
            painter.drawPolygon(QPolygon([QPoint(x - 5, 18), QPoint(x + 5, 18), QPoint(x, 25)]))
            painter.drawLine(x, 24, x, self.height())

    def _paint_grid(self, painter: QPainter, visible: QRect) -> None:
        first, last = self.time_at(visible.left() - 1), self.time_at(visible.right() + 1)
        grid, beat = self.settings.grid, self.settings.beat
        painter.setPen(QColor(DIVIDER))
        for tick in grid.indices(first, last):
            x = self.x_at(grid.at(tick))
            painter.drawLine(x, RULER_HEIGHT - 4, x, self.height())
        for tick in beat.indices(first, last):
            x = self.x_at(beat.at(tick))
            bar = tick % self.settings.beats_per_bar == 0
            painter.setPen(QColor("#535c68" if bar else "#383b3c"))
            painter.drawLine(x, RULER_HEIGHT - (11 if bar else 7), x, self.height())

        painter.setPen(QColor(MUTED))
        for second in range(max(0, (first - SECOND) // SECOND), last // SECOND + 1):
            time = second * SECOND
            painter.drawText(self.x_at(time) + 4, 15, time_label(time)[:-4])

    def _clip_rect(self, clip: Clip, index: int) -> QRect:
        return self._span_rect(clip.start, clip.end, index)

    def _span_rect(self, start: int, end: int, index: int) -> QRect:
        x = min(16_777_215, self.x_at(start))
        end = min(16_777_215, self.x_at(end))
        return QRect(x, RULER_HEIGHT + index * TRACK_HEIGHT + 4, max(3, end - x), TRACK_HEIGHT - 8)

    def _paint_recording(self, painter: QPainter, span: RecordingSpan, index: int, visible: QRect) -> None:
        rect = self._span_rect(span.start, span.end, index)
        if not rect.intersects(visible):
            return
        painter.fillRect(rect, QColor("#442a31"))
        painter.setPen(QColor("#f48784"))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        label = "Запись" if span.started_ns is not None else "Запись…"
        if rect.width() >= painter.fontMetrics().horizontalAdvance(label) + 12:
            painter.drawText(rect.x() + 6, rect.y() + 15, label)

    def _paint_clip(self, painter: QPainter, row: TrackRow, clip: Clip, index: int, visible: QRect) -> None:
        rect = self._clip_rect(clip, index)
        if not rect.intersects(visible):
            return
        video = row.kind == "video"
        painter.fillRect(rect, QColor("#173750" if video else "#173b32"))
        painter.setPen(QColor("#317bb1" if video else "#32836b"))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QColor(TEXT).lighter(115))
        text = clip.path.name + (" · Ошибка" if clip.problem else "")
        label = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, rect.width() - 12))
        painter.drawText(rect.x() + 6, rect.y() + 15, label)
        if clip.waveform:
            self._paint_waveform(painter, rect, visible, clip)
        painter.restore()

    @staticmethod
    def _paint_waveform(painter: QPainter, rect: QRect, visible: QRect, clip: Clip) -> None:
        area = rect.adjusted(0, 20, 0, -4).intersected(visible)
        center = rect.center().y() + 9
        waveform = clip.waveform
        scale = len(waveform) / clip.source_duration
        increment = clip.duration / rect.width() * scale
        origin = clip.source_start * scale
        painter.setPen(QColor("#62bfa2"))
        for x in range(area.left(), area.right() + 1):
            first = min(len(waveform) - 1, int(origin + (x - rect.left()) * increment))
            end = int(origin + (x - rect.left() + 1) * increment)
            peak = max(waveform[first:max(first + 1, end)])
            height = round(min(1, peak) * 16)
            painter.drawLine(x, center - height, x, center + height)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.editing_enabled:
            return
        self.setFocus()
        point = event.position().toPoint()
        hit = self._hit_clip(point)
        if hit is not None:
            index, self._pressed, self._clip = hit
            self._original = replace(self._clip)
            self._press_x = point.x()
            self._press_y = point.y()
            self._drag_offset = self.time_at(point.x()) - self._clip.start
            self._edge = self._hit_edge(point.x(), self._clip_rect(self._clip, index))
            return
        self._scrubbing = True
        self.seek_requested.emit(self.time_at(point.x()))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        if self._scrubbing:
            self.seek_requested.emit(self.time_at(point.x()))
        elif self._pressed is not None:
            if not self._dragging:
                if max(abs(point.x() - self._press_x), abs(point.y() - self._press_y)) < 5:
                    return
                self._dragging = True
                self.drag_started.emit()
            self._move_clip(point, bool(event.modifiers() & Qt.KeyboardModifier.AltModifier))
        else:
            hit = self._hit_clip(point)
            if hit is None:
                self.unsetCursor()
                self.setToolTip("")
            else:
                index, _, clip = hit
                self.setToolTip(f"{clip.path}\n{clip.problem}" if clip.problem else str(clip.path))
                edge = self._hit_edge(point.x(), self._clip_rect(clip, index))
                self.setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.OpenHandCursor)

    def _move_clip(self, point: QPoint, free: bool) -> None:
        row, clip, original = self._pressed, self._clip, self._original
        if row is None or clip is None or original is None:
            return
        others = [other for track in self.rows if track.kind == row.kind for other in track.clips if other is not clip]
        if self._edge:
            base = original.start if self._edge == "left" else original.end
            position = base + self.time_at(point.x()) - self.time_at(self._press_x)
            if not free:
                edges = [edge for other in others for edge in (other.start, other.end)]
                position = snap_time(position, edges, self.settings.grid)
            updated = trim_clip(original, self._edge, position, others)
            clip.start, clip.duration, clip.source_start = updated.start, updated.duration, updated.source_start
        else:
            index = (point.y() - RULER_HEIGHT) // TRACK_HEIGHT
            target = self.rows[index] if 0 <= index < len(self.rows) else row
            position = max(0, self.time_at(point.x()) - self._drag_offset)
            if not free:
                edges = [edge for other in others for edge in (other.end, other.start - clip.duration) if edge >= 0]
                position = snap_time(position, edges, self.settings.grid)
            if target.kind != row.kind or overlaps(position, position + clip.duration, others):
                self.setCursor(Qt.CursorShape.ForbiddenCursor)
                return
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if target is not row:
                row.clips.remove(clip)
                target.clips.append(clip)
                self._pressed = target
            clip.start = position
        self.update_extent()
        self.clip_moved.emit()

    def _hit_clip(self, point: QPoint) -> tuple[int, TrackRow, Clip] | None:
        index = (point.y() - RULER_HEIGHT) // TRACK_HEIGHT
        if 0 <= index < len(self.rows):
            row = self.rows[index]
            for clip in reversed(row.clips):
                if self._clip_rect(clip, index).contains(point):
                    return index, row, clip
        return None

    @staticmethod
    def _hit_edge(x: int, rect: QRect) -> str:
        width = min(5, rect.width() // 4)
        if 0 <= x - rect.left() < width:
            return "left"
        if 0 <= rect.right() - x < width:
            return "right"
        return ""

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        hit = self._hit_clip(event.pos())
        if hit is None or not self.editing_enabled:
            return
        _, row, clip = hit
        position = self.time_at(event.pos().x())
        menu = QMenu(self)
        split = menu.addAction("Разрезать здесь")
        split.setEnabled(clip.start < position < clip.end)
        split.triggered.connect(lambda: self.split_requested.emit(row, clip, position))
        at_cursor = menu.addAction("Разрезать по курсору")
        at_cursor.setEnabled(clip.start < self.position < clip.end)
        at_cursor.triggered.connect(lambda: self.split_requested.emit(row, clip, self.position))
        remove = menu.addAction("Удалить")
        remove.triggered.connect(lambda: self.delete_requested.emit(row, clip))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPos())
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._pressed is not None and not self._dragging:
                self.seek_requested.emit(self.time_at(event.position().toPoint().x()))
            elif self._dragging:
                self.drag_finished.emit()
            self._pressed = None
            self._clip = None
            self._original = None
            self._edge = ""
            self._dragging = False
            self._scrubbing = False
            self.unsetCursor()

    def keyPressEvent(self, event) -> None:
        if self.editing_enabled and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            direction = 1 if event.key() == Qt.Key.Key_Right else -1
            self.step_requested.emit(direction, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
        else:
            super().keyPressEvent(event)
