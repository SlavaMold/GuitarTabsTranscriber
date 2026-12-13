import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from guitar_tabs_transcriber.audio.models import AudioConfiguration, AudioDevice, AudioStreamStats
from guitar_tabs_transcriber.audio.stream import AudioStream, sd


class AudioStreamTests(unittest.TestCase):
    def setUp(self) -> None:
        device = AudioDevice(7, "Test ASIO", "ASIO", 2, 2, 44100)
        self.config = AudioConfiguration(device, 2, 44100, 1, 256)
        self.driver = Mock()
        self.driver.AsioSettings.return_value = object()
        self.native_stream = self.driver.InputStream.return_value
        self.enterContext(
            patch.multiple(
                sd,
                AsioSettings=self.driver.AsioSettings,
                check_input_settings=self.driver.check_input_settings,
                InputStream=self.driver.InputStream,
            )
        )

    def test_uses_the_same_selected_input_to_check_and_open_stream(self) -> None:
        stream = AudioStream(self.config)
        stream.start()
        self.addCleanup(stream.stop)
        self.driver.AsioSettings.assert_called_once_with(channel_selectors=[1])
        settings = {
            "device": 7,
            "samplerate": 44100,
            "channels": 1,
            "dtype": "float32",
            "extra_settings": self.driver.AsioSettings.return_value,
        }
        self.driver.check_input_settings.assert_called_once_with(**settings)
        callback = self.driver.InputStream.call_args.kwargs["callback"]
        self.driver.InputStream.assert_called_once_with(**settings, blocksize=256, callback=callback)

    def test_rejects_invalid_inputs_before_calling_driver(self) -> None:
        for settings in (
            {"input_channel": 0},
            {"input_channel": 3},
            {"channels": 2},
            {"samplerate": 0},
            {"blocksize": 0},
            {"device": replace(self.config.device, host_api="WASAPI")},
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                AudioStream(replace(self.config, **settings)).start()
        self.driver.AsioSettings.assert_not_called()
        self.driver.InputStream.assert_not_called()

    def test_copies_samples_and_counts_buffer_drops_and_driver_overflows(self) -> None:
        stream = AudioStream(self.config, buffer_blocks=1)
        stream.start()
        self.addCleanup(stream.stop)
        callback = self.driver.InputStream.call_args.kwargs["callback"]
        samples = np.array([[0.25], [0.5]], dtype=np.float32)
        callback(samples, 2, SimpleNamespace(inputBufferAdcTime=1.0), sd.CallbackFlags())
        samples.fill(0)
        status = sd.CallbackFlags()
        status.input_overflow = True
        callback(samples, 2, SimpleNamespace(inputBufferAdcTime=1.1), status)

        first = stream.read()
        self.assertIsNotNone(first)
        np.testing.assert_array_equal(first.samples, [[0.25], [0.5]])
        self.assertEqual((first.sample_index, first.timestamp), (0, 1.0))
        self.assertIsNone(stream.read())

        callback(samples, 2, SimpleNamespace(inputBufferAdcTime=0.9), sd.CallbackFlags())
        third = stream.read()
        self.assertIsNotNone(third)
        self.assertEqual((third.sample_index, third.timestamp), (4, 0.9))
        self.assertEqual(first.elapsed_seconds, 0)
        self.assertEqual(third.elapsed_seconds, 4 / 44100)
        self.assertEqual(stream.stats, AudioStreamStats(6, 1, 2, 1))

    def test_failed_start_closes_native_stream_and_can_be_retried(self) -> None:
        stream = AudioStream(self.config)
        self.native_stream.start.side_effect = [RuntimeError("Start failed"), None, None]
        with self.assertRaisesRegex(RuntimeError, "Start failed"):
            stream.start()
        self.native_stream.close.assert_called_once()

        stream.start()
        self.addCleanup(stream.stop)
        callback = self.driver.InputStream.call_args.kwargs["callback"]
        callback(
            np.ones((2, 1), dtype=np.float32),
            2,
            SimpleNamespace(inputBufferAdcTime=1.0),
            sd.CallbackFlags(),
        )
        stream.stop()
        stream.start()
        self.assertIsNone(stream.read())
        self.assertEqual(stream.stats, AudioStreamStats(0, 0, 0, 0))
