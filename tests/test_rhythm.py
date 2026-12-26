import unittest

from guitar_tabs_transcriber.rhythm import ProjectSettings
from guitar_tabs_transcriber.timeline import snap_time, step_position


class RhythmTests(unittest.TestCase):
    def test_five_four_at_140_bpm_has_no_cumulative_rounding_error(self) -> None:
        settings = ProjectSettings(bpm=140, beats_per_bar=5, grid_division=16)
        self.assertEqual([settings.beat.at(i) for i in range(6)], [0, 428571, 857143, 1285714, 1714286, 2142857])
        self.assertEqual(settings.beat.at(700), 300_000_000)
        self.assertEqual(settings.grid.at(20), settings.beat.at(5))
        beat = settings.grid.at(13)
        self.assertEqual(step_position(beat, [], 1, grid=True, pulse=settings.grid), settings.grid.at(14))
        self.assertEqual(step_position(beat, [], -1, grid=True, pulse=settings.grid), settings.grid.at(12))
        self.assertEqual(snap_time(beat + 10, [], settings.grid), beat)

    def test_six_eighths_counts_eighth_notes_at_quarter_note_bpm(self) -> None:
        settings = ProjectSettings(bpm=120, beats_per_bar=6, beat_unit=8)
        self.assertEqual(settings.beat.at(1), 250_000)
        self.assertEqual(settings.beat.at(6), 1_500_000)
        self.assertEqual(list(settings.beat.indices(250_000, 750_000)), [1, 2, 3])
