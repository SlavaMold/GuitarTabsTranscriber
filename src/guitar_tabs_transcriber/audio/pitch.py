from dataclasses import dataclass
from itertools import groupby
from math import ceil, log2
from threading import Event

import numpy as np
from numpy.typing import NDArray
from scipy.signal import correlate

from ..rhythm import SECOND
from ..scene import ClipState
from ..timeline import normalized_samples, open_wav

NOTE_NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
CHROMATIC_FREQUENCIES = tuple(440 * 2 ** ((midi - 69) / 12) for midi in range(128))


def note_name(midi: int) -> str:
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


@dataclass(frozen=True)
class PitchReading:
    midi: int
    frequency: float

    @property
    def name(self) -> str:
        return note_name(self.midi)

    @property
    def cents(self) -> float:
        return 1200 * log2(self.frequency / CHROMATIC_FREQUENCIES[self.midi])


def nearest_notes(frequency: float) -> tuple[PitchReading, ...]:
    position = 69 + 12 * log2(frequency / 440)
    nearest = min(127, max(0, round(position)))
    # The nearest pitch and its neighbors cover both sides of a semitone boundary.
    candidates = range(max(0, nearest - 1), min(127, nearest + 1) + 1)
    return tuple(PitchReading(midi, frequency) for midi in sorted(candidates, key=lambda midi: abs(midi - position)))


@dataclass(frozen=True)
class DetectedNote:
    start: int
    end: int
    midi: int
    frequency: float

    @property
    def name(self) -> str:
        return note_name(self.midi)


def estimate_frequency(
    frame: NDArray, rate: int, *, minimum: float = 65, maximum: float = 1500, min_rms: float = 0.01,
) -> float | None:
    max_lag = ceil(rate / minimum) + 1
    if len(frame) <= max_lag:
        return None
    frame = frame.astype(np.float64)
    frame -= frame.mean()
    if np.mean(frame * frame) < min_rms ** 2:
        return None

    reference = frame[:-max_lag]
    energy = np.r_[0.0, np.cumsum(frame * frame)]
    width = len(reference)
    difference = energy[width] + energy[width:] - energy[:max_lag + 1]
    difference -= 2 * correlate(frame, reference, mode="valid", method="fft")
    np.maximum(difference, 0, out=difference)
    cumulative = np.cumsum(difference[1:])
    # YIN compares each candidate period with the mean difference at shorter shifts.
    score = np.r_[1.0, difference[1:] * np.arange(1, max_lag + 1) / np.maximum(cumulative, 1e-12)]
    low = max(2, int(rate / maximum))
    candidates = np.flatnonzero(
        (score[low:-1] < 0.15) & (score[low:-1] <= score[low - 1:-2]) & (score[low:-1] < score[low + 1:])
    )
    if not len(candidates):
        return None
    lag = first = int(candidates[0]) + low
    for candidate in candidates[1:] + low:
        multiple = candidate / first
        if multiple > 3.1:
            break
        if abs(multiple - round(multiple)) <= 0.1 and round(multiple) >= 2:
            # A much cleaner full period can correct a strong second or third harmonic.
            if score[candidate] + 0.022 < score[first] * 0.65:
                lag = int(candidate)
                break
    left, center, right = score[lag - 1:lag + 2]
    offset = 0.5 * (left - right) / (left - 2 * center + right)
    frequency = float(rate / (lag + offset))
    return frequency if minimum <= frequency <= maximum else None


def detect_notes(clip: ClipState, cancelled: Event) -> list[DetectedNote]:
    rate, samples = open_wav(clip.path)
    first, end = (round(time * rate / SECOND) for time in (clip.source_start, clip.source_start + clip.duration))
    source = normalized_samples(samples[first:end])
    if not len(source):
        return []
    # DI guitar is mono, but a stereo file can carry the instrument on only one input.
    channel = np.argmax(np.einsum("ij,ij->j", source, source))
    signal = source[:, channel]
    hop = max(1, round(0.010 * rate))
    half = max(1, round(0.025 * rate))
    lag = ceil(rate / 65) + 1
    if 2 * half <= lag:
        raise ValueError("Частота дискретизации слишком низкая для анализа нот.")
    padded = np.pad(signal, half)
    frames: list[tuple[int, int | None, float]] = []
    for center in range(0, len(signal), hop):
        if cancelled.is_set():
            return []
        frequency = estimate_frequency(padded[center:center + 2 * half], rate)
        midi = nearest_notes(frequency)[0].midi if frequency else None
        frames.append((center, midi, frequency or 0.0))

    notes = []
    for midi, group in groupby(frames, key=lambda frame: frame[1]):
        if midi is None:
            continue
        run = list(group)
        if len(run) < 5:
            continue
        start = round(run[0][0] * SECOND / rate)
        end = min(clip.duration, round(min(len(signal), run[-1][0] + hop) * SECOND / rate))
        frequency = float(np.median([frame[2] for frame in run]))
        if start < end:
            notes.append(DetectedNote(clip.start + start, clip.start + end, midi, frequency))
    return notes
