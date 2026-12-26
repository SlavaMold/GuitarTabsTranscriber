import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from guitar_tabs_transcriber.recording_session import reserve_session_name


class RecordingSessionTests(unittest.TestCase):
    def test_reservations_are_unique_and_persist_in_the_export_directory(self) -> None:
        with TemporaryDirectory() as directory:
            export = Path(directory) / "export"
            with ThreadPoolExecutor(max_workers=4) as threads:
                results = [threads.submit(reserve_session_name, export) for _ in range(8)]
            names = [result.result() for result in results]

            self.assertEqual(sorted(int(name.split("_")[1]) for name in names), list(range(1, 9)))
            next_name = reserve_session_name(export)
            self.assertRegex(next_name, r"^Session_0009_record_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$")
