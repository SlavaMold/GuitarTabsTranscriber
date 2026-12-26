from collections import deque
from dataclasses import dataclass
from statistics import median

import numpy as np
from numpy.typing import NDArray

from .pitch import PitchReading, estimate_frequency, nearest_notes

MIN_SIGNAL_RMS = 0.0015


@dataclass(frozen=True)
class LiveNote:
    start_ms: int
    end_ms: int
    pitch: PitchReading


class LivePitchTracker:
    """Track pitched notes on the ASIO sample clock, independently of the UI."""

    def __init__(self, rate: int) -> None:
        self._rate = rate
        self._half_window = max(1, round(rate * 0.024))
        self._hop = max(1, round(rate * 0.008))
        self._end: int | None = None
        self.last_pitch: PitchReading | None = None
        self._reset(0)

    @property
    def readings(self) -> tuple[PitchReading, ...]:
        return (self.reading,) if self.reading is not None else ()

    @property
    def last_readings(self) -> tuple[PitchReading, ...]:
        return (self.last_pitch,) if self.last_pitch is not None else ()

    def _reset(self, start: int) -> None:
        self._buffer = np.zeros(self._half_window, dtype=np.float32)
        self._buffer_start = start - self._half_window
        self._center = start
        self._levels: deque[float] = deque(maxlen=2)
        self._recent: deque[float] = deque(maxlen=3)
        self._attack: int | None = None
        self._note_start = start
        self._midi: int | None = None
        self._sum = 0.0
        self._count = 0
        self._pending: int | None = None
        self._pending_start = start
        self._missing: int | None = None
        self._quiet: int | None = None
        self._last_signal = start
        self.reading: PitchReading | None = None

    def add(self, samples: NDArray[np.float32], sample_index: int) -> list[LiveNote]:
        notes = []
        if self._end != sample_index:
            notes.extend(self.finish())
            self._reset(sample_index)
        self._end = sample_index + len(samples)
        self._buffer = np.concatenate((self._buffer, samples))
        notes.extend(self._scan(self._end))
        return notes

    def finish(self) -> list[LiveNote]:
        if self._end is None:
            return []
        end = self._end
        self._buffer = np.pad(self._buffer, (0, self._half_window))
        notes = self._scan(end)
        self._complete(min(end, self._last_signal), notes)
        self._end = None
        return notes

    def _scan(self, limit: int) -> list[LiveNote]:
        notes = []
        available = self._buffer_start + len(self._buffer)
        while self._center < limit and self._center + self._half_window <= available:
            index = self._center - self._buffer_start
            window = self._buffer[index - self._half_window:index + self._half_window]
            hop = self._buffer[index:index + self._hop]
            self._step(window, hop, notes)
            self._center += self._hop
        discard = self._center - self._half_window - self._buffer_start
        self._buffer = self._buffer[discard:]
        self._buffer_start += discard
        return notes

    def _step(self, window: NDArray, hop: NDArray, notes: list[LiveNote]) -> None:
        level = float(np.sqrt(np.mean(hop * hop)))
        previous = sum(self._levels) / len(self._levels) if self._levels else 0.0
        self._levels.append(level)
        if level >= MIN_SIGNAL_RMS:
            self._quiet = None
            audible = np.flatnonzero(np.abs(hop) >= MIN_SIGNAL_RMS)
            if len(audible):
                self._last_signal = self._center + int(audible[-1]) + 1
            leading = previous < MIN_SIGNAL_RMS
            reattack = (
                level > max(4 * MIN_SIGNAL_RMS, 2.8 * previous)
                and self._center - self._note_start >= 5 * self._hop
            )
            fresh_attack = self._attack is None or self._center - self._attack > 2 * self._hop
            if fresh_attack and (leading or reattack):
                attack = np.flatnonzero(np.abs(hop) >= max(MIN_SIGNAL_RMS, 2 * previous))
                self._attack = self._center + (int(attack[0]) if len(attack) else 0)
            frequency = estimate_frequency(window, self._rate, minimum=55, maximum=1600, min_rms=MIN_SIGNAL_RMS)
        else:
            if self._quiet is None:
                self._quiet = self._center
            frequency = None

        if frequency is None:
            self._pending = None
            if self._missing is None:
                self._missing = self._center
            quiet_release = self._quiet is not None and self._center - self._quiet >= self._hop
            if quiet_release or self._center - self._missing >= 5 * self._hop:
                self._complete(self._last_signal if quiet_release else self._missing, notes)
                self.reading = None
            return
        uncertain_since, self._missing = self._missing, None

        guess = nearest_notes(frequency)[0].midi
        if self._midi is not None and abs(PitchReading(self._midi, frequency).cents) < 54:
            guess = self._midi
        attack = self._recent_attack()
        if guess == self._midi:
            self._pending = None
            if attack is not None and self._center - attack >= 2 * self._hop:
                self._begin(guess, attack, notes)
        elif guess != self._pending:
            self._pending = guess
            self._pending_start = self._center
            if attack is not None:
                self._pending_start = attack
            elif self._midi is not None and uncertain_since is not None:
                self._pending_start = (uncertain_since + self._center) // 2
            return
        else:
            self._begin(guess, self._pending_start, notes)
        self._sum += frequency
        self._count += 1
        self._recent.append(frequency)
        self.reading = self.last_pitch = nearest_notes(median(self._recent))[0]

    def _recent_attack(self) -> int | None:
        if self._attack is not None and 0 <= self._center - self._attack <= 6 * self._hop:
            return self._attack
        return None

    def _begin(self, midi: int, start: int, notes: list[LiveNote]) -> None:
        self._complete(start, notes)
        self._midi = midi
        self._note_start = start
        self._pending = None
        self._attack = None

    def _complete(self, end: int, notes: list[LiveNote]) -> None:
        if self._midi is not None and self._count and end - self._note_start >= 2 * self._hop:
            start_ms = round(1000 * self._note_start / self._rate)
            end_ms = round(1000 * end / self._rate)
            notes.append(LiveNote(start_ms, end_ms, PitchReading(self._midi, self._sum / self._count)))
        self._midi = None
        self._sum = 0.0
        self._count = 0
        self._recent.clear()
