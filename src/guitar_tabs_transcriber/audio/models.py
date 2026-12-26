from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass
class AudioDevice:
    index: int
    name: str
    host_api: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float


@dataclass
class AudioConfiguration:
    device: AudioDevice
    input_channel: int
    samplerate: int = 44100
    channels: int = 1
    blocksize: int = 256


@dataclass
class AudioBlock:
    """Samples with the raw device time and their position in the stream."""

    samples: NDArray[np.float32]
    samplerate: int
    channels: int
    timestamp: float
    sample_index: int

    @property
    def elapsed_seconds(self) -> float:
        """Position on the sample timeline since the stream started."""
        return self.sample_index / self.samplerate


@dataclass(frozen=True)
class AudioStreamStats:
    received_frames: int
    dropped_blocks: int
    dropped_frames: int
    input_overflows: int
