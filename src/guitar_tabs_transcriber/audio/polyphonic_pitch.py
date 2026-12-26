from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.fft import next_fast_len, rfft
from scipy.signal import find_peaks
from scipy.signal.windows import blackmanharris

from .live_pitch import LiveNote, MIN_SIGNAL_RMS
from .pitch import CHROMATIC_FREQUENCIES, PitchReading, nearest_notes

MAX_VOICES = 3
HARMONICS = np.arange(1, 21)
MIN_FREQUENCY = 55
MAX_FREQUENCY = 1600
MIN_PEAK = 0.0009
CONFIRM_FRAMES = 4


@dataclass
class Voice:
    pitch: PitchReading
    harmonics: NDArray[np.float64]
    start: int
    last_seen: int
    frequency_sum: float
    energy: float
    confirmation: int
    overtones_only: bool = False
    hits: int = 1

    @property
    def reading(self) -> PitchReading:
        return PitchReading(self.pitch.midi, self.frequency_sum / self.energy)

    @property
    def confirmed(self) -> bool:
        return self.hits >= self.confirmation


class PolyphonicPitchTracker:
    """Find and track up to three fundamentals in a single input channel."""

    def __init__(self, rate: int) -> None:
        self._rate = rate
        self._half = max(1, round(rate * 0.055))
        self._hop = max(1, round(rate * 0.012))
        self._window = blackmanharris(2 * self._half, sym=False)
        self._scale = 2 / self._window.sum()
        self._fft_size = next_fast_len(8 * self._half, real=True)
        self._bin_hz = rate / self._fft_size
        self._limit = min(self._fft_size // 2, round(6400 / self._bin_hz))
        self._end: int | None = None
        self.last_readings: tuple[PitchReading, ...] = ()
        self._reset(0)

    def _reset(self, start: int) -> None:
        self._buffer = np.zeros(self._half, dtype=np.float32)
        self._buffer_start = start - self._half
        self._center = start
        self._voices: dict[int, Voice] = {}
        self.readings: tuple[PitchReading, ...] = ()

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
        self._buffer = np.pad(self._buffer, (0, self._half))
        notes = self._scan(end)
        for midi in tuple(self._voices):
            self._close(midi, min(end, self._voices[midi].last_seen + self._hop), notes)
        self._end = None
        return notes

    def _scan(self, end: int) -> list[LiveNote]:
        notes = []
        available = self._buffer_start + len(self._buffer)
        while self._center < end and self._center + self._half <= available:
            index = self._center - self._buffer_start
            frame = self._buffer[index - self._half:index + self._half]
            self._step(frame, notes)
            self._center += self._hop
        discard = self._center - self._half - self._buffer_start
        self._buffer = self._buffer[discard:]
        self._buffer_start += discard
        return notes

    def _peaks(self, frame: NDArray[np.float32]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        if np.sqrt(np.mean(frame * frame)) < MIN_SIGNAL_RMS:
            return np.empty(0), np.empty(0)
        spectrum = np.abs(rfft((frame - frame.mean()) * self._window, n=self._fft_size)[:self._limit])
        spectrum *= self._scale
        noise_floor = max(MIN_PEAK, 5.5 * float(np.median(spectrum)))
        bins, _ = find_peaks(spectrum, height=noise_floor, prominence=0.5 * noise_floor)
        bins = bins[(bins * self._bin_hz) >= MIN_FREQUENCY]
        # Interpolate the peak on a log scale to minimize drift between FFT bins.
        left, center, right = (np.log(np.maximum(spectrum[bins + offset], 1e-10)) for offset in (-1, 0, 1))
        offset = 0.5 * (left - right) / (left - 2 * center + right)
        frequency = (bins + offset) * self._bin_hz
        amplitude = np.exp(center - 0.25 * (left - right) * offset)
        return frequency, amplitude

    @staticmethod
    def _matching(
        peaks: NDArray[np.float64], expected: NDArray[np.float64],
    ) -> tuple[NDArray[np.intp], NDArray[np.bool_]]:
        right = np.minimum(len(peaks) - 1, np.searchsorted(peaks, expected))
        left = np.maximum(0, right - 1)
        index = np.where(abs(peaks[left] - expected) < abs(peaks[right] - expected), left, right)
        tolerance = np.maximum(7.0, expected * 0.012)
        return index, abs(peaks[index] - expected) <= tolerance

    def _step(self, frame: NDArray[np.float32], notes: list[LiveNote]) -> None:
        peaks, residual = self._peaks(frame)
        present = set()
        if len(peaks):
            floor = max(MIN_PEAK, 0.028 * residual.max())
            for midi, voice in sorted(self._voices.items()):
                if self._follow(voice, peaks, residual, floor):
                    present.add(midi)
        for midi, voice in tuple(self._voices.items()):
            if midi not in present and self._center - voice.last_seen >= 3 * self._hop:
                self._close(midi, voice.last_seen + self._hop, notes)
        if len(peaks):
            for _ in range(MAX_VOICES - len(self._voices)):
                voice = self._discover(peaks, residual, floor)
                if voice is None:
                    break
                self._voices[voice.pitch.midi] = voice

        self.readings = tuple(
            voice.reading for _, voice in sorted(self._voices.items()) if voice.confirmed
        )
        if self.readings:
            self.last_readings = self.readings

    def _follow(
        self, voice: Voice, peaks: NDArray[np.float64], residual: NDArray[np.float64], floor: float,
    ) -> bool:
        index, valid = self._matching(peaks, HARMONICS * voice.pitch.frequency)
        if voice.overtones_only:
            pair = residual[index[1:3]]
            if not valid[1:3].all() or pair.min() < 0.37 * floor:
                return False
            amplitude = float(pair.max())
            measured = float(np.dot(peaks[index[1:3]] / (2, 3), pair) / pair.sum())
        else:
            amplitude = residual[index[0]]
            if not valid[0] or amplitude < 0.62 * floor:
                return False
            measured = float(peaks[index[0]])
        if abs(PitchReading(voice.pitch.midi, measured).cents) > 58:
            return False
        voice.pitch = PitchReading(voice.pitch.midi, measured)
        voice.last_seen = self._center
        voice.hits += 1
        voice.frequency_sum += measured * amplitude
        voice.energy += amplitude
        index, valid = self._matching(peaks, HARMONICS * measured)
        observed = np.where(valid, residual[index] / amplitude, 0)
        if voice.hits <= 7:
            # Learn the shape of the new string while its attack is still settling.
            voice.harmonics = observed
            residual[index[valid]] = 0
            return True
        # During sustain, upper partials may decay faster. A rise stays in the residual
        # so a fresh pluck can be recovered even when it shares these frequencies.
        dropping = observed < voice.harmonics
        voice.harmonics[dropping] = 0.87 * voice.harmonics[dropping] + 0.13 * observed[dropping]
        residual[index[valid]] = np.maximum(
            0, residual[index[valid]] - 1.18 * amplitude * voice.harmonics[valid],
        )
        return True

    def _discover(
        self, peaks: NDArray[np.float64], residual: NDArray[np.float64], floor: float,
    ) -> Voice | None:
        fundamentals = [(float(peaks[i]), False) for i in np.flatnonzero(residual >= floor)]
        if any(voice.confirmed for voice in self._voices.values()):
            # A sustaining bass can hide a new upper fundamental. Its second and
            # third overtones together can still identify the upper note.
            for peak in np.flatnonzero(residual >= 0.70 * floor):
                frequency = float(peaks[peak] / 2)
                if frequency >= MIN_FREQUENCY and self._is_partial(frequency):
                    fundamentals.append((frequency, True))
        for frequency, overtones_only in sorted(fundamentals):
            if frequency > MAX_FREQUENCY:
                break
            pitch = nearest_notes(frequency)[0]
            if pitch.midi in self._voices:
                continue
            index, valid = self._matching(peaks, HARMONICS * pitch.frequency)
            levels = np.where(valid, residual[index], 0)
            shared_partial = self._is_partial(CHROMATIC_FREQUENCIES[pitch.midi])
            if overtones_only:
                if levels[2] < 0.60 * floor or abs(peaks[index[2]] - 3 * frequency) > 4.0:
                    continue
                amplitude = float(max(levels[1], levels[2]))
            else:
                amplitude = levels[0]
                if not np.any(levels[1:5] >= 0.55 * floor):
                    if amplitude < 3 * floor or shared_partial:
                        continue
            residual[index[valid]] = 0
            return Voice(
                pitch, levels / amplitude, self._center, self._center,
                pitch.frequency * amplitude, amplitude,
                CONFIRM_FRAMES + int(shared_partial), overtones_only,
            )
        return None

    def _is_partial(self, frequency: float) -> bool:
        for voice in self._voices.values():
            fundamental = voice.reading.frequency
            multiple = round(frequency / fundamental)
            if multiple >= 2 and abs(frequency - multiple * fundamental) <= max(7, 0.012 * frequency):
                return True
        return False

    def _close(self, midi: int, end: int, notes: list[LiveNote]) -> None:
        voice = self._voices.pop(midi)
        if voice.confirmed and end > voice.start:
            start_ms = round(1000 * voice.start / self._rate)
            end_ms = round(1000 * end / self._rate)
            if end_ms > start_ms:
                notes.append(LiveNote(start_ms, end_ms, voice.reading))
