import unittest

import numpy as np

from guitar_tabs_transcriber.audio.live_pitch import LiveNote, LivePitchTracker
from guitar_tabs_transcriber.audio.pitch import CHROMATIC_FREQUENCIES, nearest_notes

RATE = 44_100


def silence(ms: int) -> np.ndarray:
    return np.zeros(round(RATE * ms / 1000), dtype=np.float32)


def tone(hz: float, ms: int, level: float = 0.14, harmonic: float = 0.35, decay: float = 0) -> np.ndarray:
    time = np.arange(round(RATE * ms / 1000)) / RATE
    signal = level * (np.sin(2 * np.pi * hz * time) + harmonic * np.sin(4 * np.pi * hz * time))
    return (signal * np.exp(-decay * time)).astype(np.float32)


def feed(tracker: LivePitchTracker, signal: np.ndarray, start: int = 0, block: int = 256) -> list[LiveNote]:
    notes = []
    for offset in range(0, len(signal), block):
        notes.extend(tracker.add(signal[offset:offset + block], start + offset))
    return notes


class LivePitchTests(unittest.TestCase):
    def test_chromatic_candidates_and_signed_deviation(self) -> None:
        for midi in range(128):
            self.assertEqual(nearest_notes(CHROMATIC_FREQUENCIES[midi])[0].midi, midi)
        pitch, *neighbors = nearest_notes(CHROMATIC_FREQUENCIES[49] * 2 ** (-27 / 1200))
        self.assertEqual(pitch.name, "C\u266f3")
        self.assertAlmostEqual(pitch.cents, -27, places=6)
        self.assertEqual([item.name for item in neighbors], ["C3", "D3"])

    def test_quiet_low_note_harmonic_sharp_and_short_last_note(self) -> None:
        signal = np.r_[
            silence(123), tone(82.4069, 154, level=0.012, harmonic=4), silence(67),
            tone(CHROMATIC_FREQUENCIES[49] * 2 ** (28 / 1200), 82), silence(48),
            tone(329.6276, 53),
        ]
        tracker = LivePitchTracker(RATE)
        events = feed(tracker, signal) + tracker.finish()
        tracker2 = LivePitchTracker(RATE)
        self.assertEqual(events, feed(tracker2, signal, block=511) + tracker2.finish())
        self.assertEqual([event.pitch.name for event in events], ["E2", "C\u266f3", "E4"])
        self.assertEqual(tracker.last_pitch.name, "E4")
        for event, start, end in zip(events, (123, 344, 474), (277, 426, 527)):
            self.assertAlmostEqual(event.start_ms, start, delta=2)
            self.assertAlmostEqual(event.end_ms, end, delta=3)
        self.assertAlmostEqual(events[1].pitch.cents, 28, delta=2)

    def test_repeated_pitch_keeps_two_attacks_and_silence_holds_last_note(self) -> None:
        signal = np.r_[silence(42), tone(110, 180, decay=9), tone(110, 120, decay=4), silence(175)]
        tracker = LivePitchTracker(RATE)
        notes = feed(tracker, signal)
        self.assertEqual([note.pitch.name for note in notes], ["A2", "A2"])
        self.assertAlmostEqual(notes[1].start_ms, 222, delta=3)
        self.assertEqual(notes[0].end_ms, notes[1].start_ms)
        self.assertIsNone(tracker.reading)
        self.assertEqual(tracker.last_pitch.name, "A2")

    def test_low_volume_and_lower_guitar_tuning(self) -> None:
        tracker = LivePitchTracker(RATE)
        signal = np.r_[silence(57), tone(61.7354, 85, level=0.004), silence(80)]
        notes = feed(tracker, signal) + tracker.finish()
        self.assertEqual([note.pitch.name for note in notes], ["B1"])
        self.assertAlmostEqual(notes[0].start_ms, 57, delta=3)
        self.assertAlmostEqual(notes[0].pitch.cents, 0, delta=5)

    def test_dropped_block_splits_record_without_rebasing_its_clock(self) -> None:
        tracker = LivePitchTracker(RATE)
        first = tone(110, 140)
        notes = feed(tracker, first)
        notes += feed(tracker, tone(146.8324, 130), start=RATE // 2)
        notes += tracker.finish()
        self.assertEqual([note.pitch.name for note in notes], ["A2", "D3"])
        self.assertAlmostEqual(notes[0].end_ms, 140, delta=3)
        self.assertAlmostEqual(notes[1].start_ms, 500, delta=3)

    def test_aperiodic_noise_does_not_produce_notes(self) -> None:
        random = np.random.default_rng(17)
        tracker = LivePitchTracker(RATE)
        noise = random.normal(0, 0.02, RATE // 2).astype(np.float32)
        self.assertEqual(feed(tracker, noise) + tracker.finish(), [])
        self.assertIsNone(tracker.last_pitch)
