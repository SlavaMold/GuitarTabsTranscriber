from collections import deque

import numpy as np
from numpy.typing import NDArray

from .models import AudioBlock


class AudioBuffer:
    """Pass blocks from one audio callback producer to one consumer."""

    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("Buffer capacity must be positive.")
        self._capacity = capacity
        self._blocks: deque[AudioBlock] = deque()

    def push(
        self,
        samples: NDArray[np.float32],
        samplerate: int,
        timestamp: float,
        sample_index: int,
    ) -> bool:
        # Only the callback adds blocks, so a concurrent read can only free space.
        if len(self._blocks) >= self._capacity:
            return False
        # PortAudio reuses its array as soon as the callback returns.
        self._blocks.append(
            AudioBlock(samples.copy(), samplerate, samples.shape[1], timestamp, sample_index)
        )
        return True

    def pop(self) -> AudioBlock | None:
        try:
            return self._blocks.popleft()
        except IndexError:
            return None

    def clear(self) -> None:
        self._blocks.clear()
