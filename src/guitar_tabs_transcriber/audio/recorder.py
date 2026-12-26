import wave
from collections.abc import Callable
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from time import monotonic

import numpy as np

from .backend import asio_driver_thread
from .models import AudioConfiguration
from .stream import AudioStream


def record_wav(
    configuration: AudioConfiguration,
    output_directory: Path,
    stop_requested: Event,
    on_started: Callable[[], None] | None = None,
    *,
    stem: str | None = None,
    on_peak: Callable[[float], None] | None = None,
) -> Path:
    """Capture until requested to stop, then publish a complete PCM WAV file."""
    stream = AudioStream(configuration)
    output_directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    temporary_file = NamedTemporaryFile(
        mode="w+b",
        prefix=f"take-{timestamp}-",
        suffix=".part",
        dir=output_directory,
        delete=False,
    )
    temporary_path = Path(temporary_file.name)
    destination = output_directory / f"{stem}.wav" if stem else temporary_path.with_suffix(".wav")

    try:
        with temporary_file, wave.open(temporary_file, "wb") as output, asio_driver_thread():
            output.setnchannels(configuration.channels)
            output.setsampwidth(2)
            output.setframerate(configuration.samplerate)
            frames_written = 0

            stream.start()
            try:
                first_block_deadline = monotonic() + 5.0
                while not stop_requested.is_set():
                    if not stream.active:
                        raise RuntimeError("Поток захвата неожиданно остановился.")
                    frames_written += _write_pending(stream, output, limit=32, on_peak=on_peak)
                    if frames_written and on_started is not None:
                        on_started()
                        on_started = None
                    if frames_written == 0 and monotonic() >= first_block_deadline:
                        raise RuntimeError("Аудиовход не передал отсчёты за 5 секунд.")
                    stop_requested.wait(0.02)
            finally:
                stream.stop()

            # After stopping, the driver can no longer add blocks to the buffer.
            frames_written += _write_pending(stream, output)
            stats = stream.stats
            if (
                stats.input_overflows
                or stats.dropped_blocks
                or frames_written != stats.received_frames
            ):
                raise RuntimeError("При захвате потеряна часть отсчётов.")
            if frames_written == 0:
                raise RuntimeError("Запись завершилась до получения первого блока звука.")

        if destination.exists():
            raise FileExistsError(destination)
        temporary_path.rename(destination)
        return destination
    finally:
        temporary_path.unlink(missing_ok=True)


def _write_pending(
    stream: AudioStream,
    output: wave.Wave_write,
    limit: int | None = None,
    *,
    on_peak: Callable[[float], None] | None = None,
) -> int:
    frames_written = 0
    peak = 0.0
    for block in islice(iter(stream.read, None), limit):
        scaled = np.rint(block.samples * 32768)
        pcm = np.clip(scaled, -32768, 32767).astype("<i2")
        output.writeframesraw(pcm.tobytes())
        frames_written += len(block.samples)
        if on_peak is not None:
            peak = max(peak, float(np.max(np.abs(block.samples), initial=0)))
    if on_peak is not None and frames_written:
        on_peak(peak)
    return frames_written
