import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import numpy as np

from guitar_tabs_transcriber.audio.models import (
    AudioBlock,
    AudioConfiguration,
    AudioDevice,
    AudioStreamStats,
)
from guitar_tabs_transcriber.audio.recorder import record_wav


class WavRecorderTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.output = Path(directory) / "export" / "vaw"
        self.configuration = AudioConfiguration(AudioDevice(0, "ASIO", "ASIO", 2, 2, 44100), 1)
        self.stop_requested = Event()
        self.stream = self.enterContext(
            patch("guitar_tabs_transcriber.audio.recorder.AudioStream")
        ).return_value
        self.stream.active = True

    def test_saves_pcm_with_correct_duration_and_drains_blocks_after_stop(self) -> None:
        samples = np.array([[-1.25], [-0.5], [0.5], [1.25]], dtype=np.float32)
        block = AudioBlock(samples, 44100, 1, 0.0, 0)
        tail = AudioBlock(samples[:1], 44100, 1, 0.1, 4)
        live_blocks = iter((block, None))
        remaining_blocks = iter((tail, None))
        self.stream.stats = AudioStreamStats(5, 0, 0, 0)
        events = []

        def check_started() -> None:
            self.stream.start.assert_called_once()
            self.assertEqual(list(self.output.glob("*.wav")), [])
            events.append("started")

        def read_block() -> AudioBlock | None:
            if self.stream.stop.called:
                return next(remaining_blocks)
            self.stop_requested.set()
            block_to_write = next(live_blocks)
            if block_to_write is not None:
                events.append("first block")
            return block_to_write

        self.stream.read.side_effect = read_block
        path = record_wav(
            self.configuration, self.output, self.stop_requested, check_started, stem="Session_0001"
        )

        self.stream.stop.assert_called_once()
        self.assertEqual(events, ["first block", "started"])
        self.assertEqual(list(self.output.iterdir()), [path])
        self.assertEqual(path.name, "Session_0001.wav")
        with wave.open(str(path), "rb") as saved:
            self.assertEqual(
                (saved.getnchannels(), saved.getsampwidth(), saved.getframerate()), (1, 2, 44100)
            )
            self.assertEqual(saved.getnframes() / saved.getframerate(), 5 / 44100)
            pcm = np.frombuffer(saved.readframes(5), dtype="<i2")
        np.testing.assert_array_equal(pcm, [-32768, -16384, 16384, 32767, -32768])

    def test_cleans_up_after_loss_or_empty_capture(self) -> None:
        self.stop_requested.set()
        self.stream.read.return_value = None
        for stats, message in (
            (AudioStreamStats(0, 0, 0, 1), "потеряна"),
            (AudioStreamStats(0, 0, 0, 0), "первого блока"),
        ):
            with self.subTest(stats=stats), self.assertRaisesRegex(RuntimeError, message):
                self.stream.stats = stats
                record_wav(self.configuration, self.output, self.stop_requested)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_cleans_up_if_the_driver_cannot_start(self) -> None:
        self.stream.start.side_effect = RuntimeError("Device is busy")
        with self.assertRaisesRegex(RuntimeError, "Device is busy"):
            record_wav(self.configuration, self.output, self.stop_requested)
        self.stream.stop.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])
