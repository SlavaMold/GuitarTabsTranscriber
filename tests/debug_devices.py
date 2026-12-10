import os

os.environ["SD_ENABLE_ASIO"] = "1"

import sounddevice as sd


print("HOST APIS")
print("=" * 60)

for index, host_api in enumerate(sd.query_hostapis()):
    print(index, host_api)

print()
print("DEVICES")
print("=" * 60)

for index, device in enumerate(sd.query_devices()):
    host_api = sd.query_hostapis(device["hostapi"])["name"]

    print(f"Index: {index}")
    print(f"Name: {device['name']}")
    print(f"Raw hostapi index: {device['hostapi']}")
    print(f"Resolved hostapi: {host_api}")
    print(f"Inputs: {device['max_input_channels']}")
    print(f"Outputs: {device['max_output_channels']}")
    print("-" * 60)