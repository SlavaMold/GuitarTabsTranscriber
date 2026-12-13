"""Monitor one physical input from the terminal without writing audio files."""

import argparse
from math import isfinite, sqrt
from time import monotonic, sleep

import numpy as np

from guitar_tabs_transcriber.audio.backend import sd
from guitar_tabs_transcriber.audio.device import AudioDeviceManager
from guitar_tabs_transcriber.audio.models import AudioConfiguration
from guitar_tabs_transcriber.audio.stream import AudioStream


def report_level(stream: AudioStream) -> int:
    frames = 0
    sum_squares = 0.0
    peak = 0.0
    while (block := stream.read()) is not None:
        samples = block.samples[:, 0]
        frames += samples.size
        sum_squares += float(np.dot(samples, samples))
        peak = max(peak, float(np.max(np.abs(samples))))
    if frames:
        print(f"RMS={sqrt(sum_squares / frames):.6f}  Peak={peak:.6f}", flush=True)
    return frames


def monitor(stream: AudioStream, seconds: float) -> int:
    frames = 0
    stream.start()
    try:
        deadline = monotonic() + seconds
        while (remaining := deadline - monotonic()) > 0:
            sleep(min(0.25, remaining))
            if not stream.active:
                raise RuntimeError("Audio stream stopped unexpectedly.")
            frames += report_level(stream)
    finally:
        stream.stop()
    return frames + report_level(stream)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="Part of the ASIO device name")
    parser.add_argument("--input", required=True, type=int, help="Physical input number (starting at 1)")
    parser.add_argument("--seconds", type=float, default=5.0, help="Capture time (default: 5)")
    args = parser.parse_args()
    if not isfinite(args.seconds) or args.seconds <= 0:
        parser.error("--seconds must be a positive finite number.")

    try:
        device = AudioDeviceManager().find_device(args.device)
        if device is None:
            parser.exit(1, f"ASIO input device matching {args.device!r} was not found.\n")

        config = AudioConfiguration(device, args.input, samplerate=44100, channels=1, blocksize=256)
        print(f"{device.name}, input {config.input_channel}, {config.samplerate} Hz", flush=True)
        stream = AudioStream(config)
        frames = monitor(stream, args.seconds)
    except (ValueError, RuntimeError, sd.PortAudioError) as error:
        parser.exit(1, f"Capture failed: {error}\n")
    except KeyboardInterrupt:
        return 130

    stats = stream.stats
    print(
        f"Read {frames}/{stats.received_frames} frames. "
        f"ASIO input overflows: {stats.input_overflows}. "
        f"Buffer drops: {stats.dropped_blocks} blocks ({stats.dropped_frames} frames)."
    )
    return int(frames == 0 or stats.input_overflows > 0 or stats.dropped_blocks > 0)


if __name__ == "__main__":
    raise SystemExit(main())
