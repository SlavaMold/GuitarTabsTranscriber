from PySide6.QtMultimedia import QCameraDevice
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QWidget

from ..audio.models import AudioConfiguration, AudioDevice


class DevicesDialog(QDialog):
    def __init__(
        self,
        audio_devices: list[AudioDevice],
        cameras: list[QCameraDevice],
        audio_choice: AudioConfiguration | None,
        camera_choice: QCameraDevice | None,
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Устройства записи")
        self.setMinimumWidth(440)
        self._device_choice = QComboBox(self)
        self._input_choice = QComboBox(self)
        self._camera_choice = QComboBox(self)
        self._device_choice.addItem("Не выбрано" if audio_devices else "Нет входов ASIO")
        for device in audio_devices:
            self._device_choice.addItem(device.name, device)
        self._device_choice.setEnabled(bool(audio_devices))

        self._camera_choice.addItem("Не выбрана" if cameras else "Камеры не найдены")
        for index, camera in enumerate(cameras, start=1):
            self._camera_choice.addItem(camera.description(), camera)
            if camera_choice is not None and camera.id() == camera_choice.id():
                self._camera_choice.setCurrentIndex(index)
        self._camera_choice.setEnabled(bool(cameras))

        self._update_inputs()
        self._device_choice.currentIndexChanged.connect(self._update_inputs)
        if audio_choice is not None:
            for index, device in enumerate(audio_devices, start=1):
                if device.index == audio_choice.device.index and device.name == audio_choice.device.name:
                    self._device_choice.setCurrentIndex(index)
                    input_index = self._input_choice.findData(audio_choice.input_channel)
                    if input_index >= 0:
                        self._input_choice.setCurrentIndex(input_index)
                    break

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QFormLayout(self)
        layout.addRow("Устройство ASIO", self._device_choice)
        layout.addRow("Входной канал", self._input_choice)
        layout.addRow("Камера 1", self._camera_choice)
        layout.addRow(buttons)

    def audio_configuration(self) -> AudioConfiguration | None:
        device: AudioDevice | None = self._device_choice.currentData()
        if device is None:
            return None
        channel: int = self._input_choice.currentData()
        return AudioConfiguration(device, channel)

    def camera_device(self) -> QCameraDevice | None:
        return self._camera_choice.currentData()

    def _update_inputs(self) -> None:
        device: AudioDevice | None = self._device_choice.currentData()
        self._input_choice.clear()
        self._input_choice.setEnabled(device is not None)
        if device is not None:
            for channel in range(1, device.max_input_channels + 1):
                self._input_choice.addItem(str(channel), channel)
