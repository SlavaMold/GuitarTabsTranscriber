from PySide6.QtCore import Signal
from PySide6.QtMultimedia import QCamera, QCameraDevice, QMediaCaptureSession, QVideoFrame
from PySide6.QtMultimediaWidgets import QVideoWidget


class CameraPreview(QVideoWidget):
    failed = Signal(str)

    def __init__(self, session: QMediaCaptureSession) -> None:
        super().__init__()
        self._session = session
        self._camera: QCamera | None = None
        session.setVideoSink(self.videoSink())

    @property
    def device(self) -> QCameraDevice | None:
        return self._camera.cameraDevice() if self._camera is not None else None

    @property
    def active(self) -> bool:
        return self._camera is not None and self._camera.isActive()

    def select_device(self, device: QCameraDevice | None) -> None:
        if device is not None and device == self.device and self.active:
            return

        if self._camera is not None:
            self._camera.errorOccurred.disconnect(self._on_error)
            self._camera.stop()
            self._session.setCamera(None)
            self._camera.deleteLater()
            self._camera = None
        self.videoSink().setVideoFrame(QVideoFrame())

        if device is not None:
            self._camera = QCamera(device, self)
            self._camera.errorOccurred.connect(self._on_error)
            self._session.setCamera(self._camera)
            self._camera.start()

    def _on_error(self, _error: QCamera.Error, message: str) -> None:
        self.videoSink().setVideoFrame(QVideoFrame())
        self.failed.emit(message or "Камеру не удалось открыть.")
