from guitar_tabs_transcriber.audio.device import AudioDeviceManager


manager = AudioDeviceManager()

devices = manager.list_devices()

print("Available ASIO input devices:")
print()

for device in devices:
    if device.host_api == "ASIO" and device.max_input_channels >= 1:
        print(device)

print()
print("Search result:")

device = manager.find_device("Focusrite")

if device is None:
    print("Device not found")
else:
    print(device)