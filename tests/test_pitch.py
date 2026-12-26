import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

import numpy as np
from scipy.io.wavfile import write

from guitar_tabs_transcriber.audio.pitch import detect_notes
from guitar_tabs_transcriber.scene import ClipState


class PitchTests(unittest.TestCase):
    def test_single_notes_and_silence_inside_a_trimmed_clip(self) -> None:
        rate = 44100
        time = np.arange(rate // 4) / rate
        # The second harmonic is stronger than the fundamental, as on many guitar takes.
        tones = [
            0.20 * np.sin(2 * np.pi * hz * time) + 0.35 * np.sin(4 * np.pi * hz * time)
            for hz in (82.4069, 110.0, 329.6276)
        ]
        silence = np.zeros(rate // 4)
        signal = np.concatenate((tones[0], silence, tones[1], silence, tones[2], silence))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "guitar.wav"
            write(path, rate, np.column_stack((np.zeros_like(signal), signal)).astype(np.float32))
            clip = ClipState(path, 2_000_000, 1_000_000, 500_000, 1_500_000)
            notes = detect_notes(clip, Event())
        self.assertEqual([note.name for note in notes], ["A2", "E4"])
        for note, start, frequency in zip(notes, (2_000_000, 2_500_000), (110.0, 329.6276)):
            self.assertLessEqual(abs(note.start - start), 30_000)
            self.assertLessEqual(abs(note.end - start - 250_000), 30_000)
            self.assertAlmostEqual(note.frequency, frequency, delta=1.0)

    def test_silence_does_not_produce_notes(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "silence.wav"
            write(path, 44_100, np.zeros(44_100, dtype=np.int16))
            self.assertEqual(detect_notes(ClipState(path, 0, 1_000_000, 0, 1_000_000), Event()), [])
