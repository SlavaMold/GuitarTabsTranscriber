from .backend import sd

from .models import AudioDevice


class AudioDeviceManager:

    def list_devices(self) -> list[AudioDevice]:
        devices = []

        for index, device in enumerate(sd.query_devices()):
            host_api = sd.query_hostapis(device["hostapi"])["name"]

            audio_device = AudioDevice(
                index=index,
                name=device["name"],
                host_api=host_api,
                max_input_channels=device["max_input_channels"],
                max_output_channels=device["max_output_channels"],
                default_samplerate=device["default_samplerate"],
            )

            devices.append(audio_device)

        return devices

    def find_device(self, search_name: str) -> AudioDevice | None:
        devices = self.list_devices()

        for device in devices:
            if (
                search_name in device.name
                and device.host_api == "ASIO"
                and device.max_input_channels >= 1
            ):
                return device

        return None