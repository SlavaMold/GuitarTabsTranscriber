from dataclasses import replace
from threading import Lock
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from .backend import sd
from .buffer import AudioBuffer
from .models import AudioBlock, AudioConfiguration, AudioStreamStats


class CallbackTime(Protocol):
    inputBufferAdcTime: float


class AudioStream:
    """Capture one physical ASIO input and expose blocks to one reader."""

    def __init__(self, configuration: AudioConfiguration, buffer_blocks: int = 128) -> None:
        self._configuration = replace(configuration)
        self._buffer = AudioBuffer(buffer_blocks)
        self._stream: sd.InputStream | None = None
        self._lifecycle_lock = Lock()
        self._received_frames = 0
        self._dropped_blocks = 0
        self._dropped_frames = 0
        self._input_overflows = 0

    @property
    def active(self) -> bool:
        with self._lifecycle_lock:
            return self._stream is not None and self._stream.active

    @property
    def stats(self) -> AudioStreamStats:
        """Capture totals, final after stop()."""
        return AudioStreamStats(
            self._received_frames,
            self._dropped_blocks,
            self._dropped_frames,
            self._input_overflows,
        )

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._stream is not None:
                raise RuntimeError("Stop the existing audio stream before starting again.")

            config = self._configuration
            if config.device.host_api != "ASIO":
                raise ValueError("Select an ASIO audio device.")
            if config.channels != 1:
                raise ValueError("Audio capture requires one channel.")
            if not 1 <= config.input_channel <= config.device.max_input_channels:
                raise ValueError(
                    f"Input {config.input_channel} is unavailable on {config.device.name} "
                    f"({config.device.max_input_channels} inputs)."
                )
            if config.samplerate <= 0 or config.blocksize <= 0:
                raise ValueError("Sample rate and block size must be positive.")

            settings = {
                "device": config.device.index,
                "samplerate": config.samplerate,
                "channels": config.channels,
                "dtype": "float32",
                "extra_settings": sd.AsioSettings(channel_selectors=[config.input_channel - 1]),
            }
            sd.check_input_settings(**settings)
            stream = sd.InputStream(**settings, blocksize=config.blocksize, callback=self._on_input)
            self._buffer.clear()
            self._received_frames = 0
            self._dropped_blocks = 0
            self._dropped_frames = 0
            self._input_overflows = 0
            try:
                stream.start()
            except BaseException:
                stream.close()
                raise
            self._stream = stream

    def stop(self) -> None:
        with self._lifecycle_lock:
            stream = self._stream
            if stream is None:
                return
            try:
                stream.stop(ignore_errors=False)
            finally:
                self._stream = None
                stream.close(ignore_errors=False)

    def read(self) -> AudioBlock | None:
        """Return the oldest available block immediately, or None if empty."""
        return self._buffer.pop()

    def _on_input(
        self,
        samples: NDArray[np.float32],
        frames: int,
        time_info: CallbackTime,
        status: sd.CallbackFlags,
    ) -> None:
        sample_index = self._received_frames
        self._received_frames += frames
        if status.input_overflow:
            self._input_overflows += 1

        if not self._buffer.push(
            samples, self._configuration.samplerate, float(time_info.inputBufferAdcTime), sample_index
        ):
            self._dropped_blocks += 1
            self._dropped_frames += frames
