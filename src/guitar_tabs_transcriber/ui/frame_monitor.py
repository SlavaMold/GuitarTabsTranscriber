from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget

from .styles import EDITOR


class FrameMonitor(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._frame = QImage()

    def set_frame(self, image: QImage) -> None:
        self._frame = image
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(EDITOR))
        if not self._frame.isNull():
            size = self._frame.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            destination = QRect(
                (self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                size.width(), size.height(),
            )
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(destination, self._frame)
