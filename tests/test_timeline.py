import unittest
from pathlib import Path

import numpy as np

from guitar_tabs_transcriber.audio.timeline_playback import AudioTrack, mix_frames
from guitar_tabs_transcriber.timeline import Clip, overlaps, snap_time, split_clip, step_position, trim_clip


class TimelineTests(unittest.TestCase):
    def test_frame_step_respects_variable_frame_times_and_clip_offset(self) -> None:
        clip = Clip(
            Path("test.mp4"), duration=240_000, start=200_000,
            frame_times=(0, 37_000, 109_000, 180_000),
        )
        self.assertEqual(step_position(237_000, [clip], 1, grid=False), 309_000)
        self.assertEqual(step_position(309_000, [clip], -1, grid=False), 237_000)
        self.assertEqual(step_position(308_000, [clip], 1, grid=False), 309_000)
        self.assertEqual(step_position(380_000, [clip], 1, grid=False), 440_000)
        self.assertEqual(step_position(440_000, [clip], 1, grid=False), 500_000)
        self.assertEqual(step_position(309_000, [clip], -1, grid=True), 300_000)
        self.assertEqual(step_position(300_000, [clip], -1, grid=True), 200_000)
        shifted = Clip(clip.path, clip.duration, start=250_000, frame_times=clip.frame_times)
        self.assertEqual(step_position(200_000, [shifted], 1, grid=False), 250_000)

    def test_audio_mix_uses_common_offsets_and_track_gain(self) -> None:
        left = AudioTrack(
            Clip(Path("left.wav"), 750_000, start=250_000), lambda: 1.5, 4,
            np.full((3, 1), 16384, dtype=np.int16),
        )
        right = AudioTrack(
            Clip(Path("right.wav"), 500_000, start=750_000), lambda: 0.5, 4,
            np.full((2, 2), -16384, dtype=np.int16),
        )
        mixed = mix_frames([left, right], 0, 0, 5, 4, 2)
        np.testing.assert_allclose(mixed[:, 0], [0, .75, .75, .5, -.25])
        np.testing.assert_allclose(mixed[:, 1], mixed[:, 0])
        np.testing.assert_allclose(mix_frames([left, right], 500_000, 0, 2, 4, 2), mixed[2:4])

    def test_split_mix_and_trim_use_source_offsets(self) -> None:
        original = Clip(Path("original.wav"), 1_000_000, start=300_000)
        before, after = split_clip(original, 800_000)
        self.assertEqual((before.start, before.duration, before.source_start), (300_000, 500_000, 0))
        self.assertEqual((after.start, after.duration, after.source_start), (800_000, 500_000, 500_000))
        after.start = 1_100_000
        samples = np.array([[8192], [0], [-8192], [-16384]], dtype=np.int16)
        track = AudioTrack(after, lambda: 1.0, 4, samples)
        mix = mix_frames([track], 1_100_000, 0, 3, 4, 1)
        np.testing.assert_allclose(mix[:, 0], [-.25, -.5, 0], atol=1e-6)
        neighbor = Clip(Path("neighbor.wav"), 210_000, start=790_000)
        trimmed = trim_clip(after, "left", 800_000, [neighbor])
        self.assertEqual((trimmed.start, trimmed.end, trimmed.source_start), (1_000_000, 1_600_000, 400_000))
        self.assertFalse(overlaps(trimmed.start, trimmed.end, [neighbor]))
        self.assertTrue(overlaps(trimmed.start - 1, trimmed.end, [neighbor]))
        self.assertEqual(snap_time(794_000, [783_000]), 800_000)
        self.assertEqual(snap_time(784_000, [783_000]), 783_000)
