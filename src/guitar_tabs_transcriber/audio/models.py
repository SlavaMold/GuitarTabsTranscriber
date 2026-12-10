from dataclasses import dataclass
from typing import Any

import numpy as np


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
    samplerate: int
    channels: int
    blocksize: int


@dataclass
class AudioBlock:
    samples: np.ndarray
    samplerate: int
    channels: int
    timestamp: Any