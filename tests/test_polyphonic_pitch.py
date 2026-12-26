import unittest

import numpy as np

from guitar_tabs_transcriber.audio.pitch import CHROMATIC_FREQUENCIES
from guitar_tabs_transcriber.audio.live_pitch import LiveNote
from guitar_tabs_transcriber.audio.polyphonic_pitch import PolyphonicPitchTracker

RATE = 44_100


def add_pluck(
    mix: np.ndarray, midi: int, onset: float, duration: float, level: float, *, phase: float = 0.0,
) -> None:
    frequency = CHROMATIC_FREQUENCIES[midi]
    time = np.arange(round(RATE * duration)) / RATE
    envelope = (1 - np.exp(-time / 0.002)) * np.exp(-2.2 * time) * np.minimum(1, (duration - time) / 0.02)
    harmonics = (1, 0.46, 0.30, 0.21, 0.13, 0.09, 0.06, 0.04)
    partials = sum(
        strength * np.sin(harmonic * (2 * np.pi * frequency * time + phase)) * np.exp(-0.33 * harmonic * time)
        for harmonic, strength in enumerate(harmonics, 1)
    )
    first = round(onset * RATE)
    mix[first:first + len(time)] += level * envelope * partials


def bass_signal() -> np.ndarray:
    mix = np.zeros(round(1.4 * RATE), dtype=np.float32)
    add_pluck(mix, 40, 0.12, 1.02, 0.16)
    return mix


def track(mix: np.ndarray, block: int = 256) -> tuple[list[LiveNote], set[tuple[str, ...]]]:
    tracker = PolyphonicPitchTracker(RATE)
    notes = []
    active = set()
    for index in range(0, len(mix), block):
        notes.extend(tracker.add(mix[index:index + block], index))
        active.add(tuple(item.name for item in tracker.readings))
    notes.extend(tracker.finish())
    return sorted(notes, key=lambda note: (note.start_ms, note.pitch.midi)), active


class PolyphonicPitchTests(unittest.TestCase):
    def test_low_e_overtones_do_not_become_separate_notes(self) -> None:
        notes, active = track(bass_signal())
        self.assertEqual([note.pitch.name for note in notes], ["E2"])
        self.assertEqual(active, {(), ("E2",)})

    def test_recover_single_upper_note_during_the_bass(self) -> None:
        for midi, name, phase in ((55, "G3", 0), (59, "B3", 0), (59, "B3", 5), (64, "E4", 0)):
            with self.subTest(note=name):
                signal = bass_signal()
                add_pluck(signal, midi, 0.44, 0.36, 0.045, phase=phase)
                notes, active = track(signal)
                self.assertEqual([note.pitch.name for note in notes], ["E2", name])
                self.assertIn(("E2", name), active)
                self.assertAlmostEqual(notes[1].start_ms, 440, delta=35)
                self.assertLess(notes[1].end_ms, notes[0].end_ms)

    def test_three_overlapping_voices_have_independent_intervals(self) -> None:
        signal = bass_signal()
        add_pluck(signal, 59, 0.44, 0.39, 0.055)
        add_pluck(signal, 64, 0.62, 0.36, 0.041)
        notes, active = track(signal)
        self.assertEqual(notes, track(signal, block=551)[0])
        self.assertEqual([note.pitch.name for note in notes], ["E2", "B3", "E4"])
        self.assertIn(("E2", "B3", "E4"), active)
        bass, middle, top = notes
        self.assertLess(top.start_ms, middle.end_ms)
        self.assertLess(middle.end_ms, top.end_ms)
        self.assertLess(top.end_ms, bass.end_ms)

    def test_estimate_quiet_upper_e_from_its_residual_overtones(self) -> None:
        signal = bass_signal()
        add_pluck(signal, 64, 0.44, 0.36, 0.012)
        self.assertEqual([note.pitch.name for note in track(signal)[0]], ["E2", "E4"])

    def test_noise_has_no_stable_pitch(self) -> None:
        noise = np.random.default_rng(18).normal(0, 0.025, RATE).astype(np.float32)
        self.assertEqual(track(noise)[0], [])
