import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from guitar_tabs_transcriber.rhythm import ProjectSettings
from guitar_tabs_transcriber.scene import ClipState, SceneDocument, SceneState, TrackState, load_scene, save_scene


class SceneTests(unittest.TestCase):
    def test_reopens_old_scene_and_saves_musical_settings_and_tab_history(self) -> None:
        old = {
            "format": "guitartotabs-scene", "version": 1, "grid_us": 100_000, "sources": {},
            "scene": {"playhead_us": 12345, "tracks": [{"kind": "audio", "number": 1, "clips": []}]},
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.gttscene"
            path.write_text(json.dumps(old), encoding="utf-8")
            legacy = load_scene(path).scene
            self.assertEqual(legacy.settings.grid_division, 0)
            tab = TrackState("tab", 1, 100, ())
            new = SceneState(legacy.position, (*legacy.tracks, tab), ProjectSettings(140, 5, 4, 16))
            document = SceneDocument(new, (legacy,))
            save_scene(path, document)
            self.assertEqual(load_scene(path), document)

    def test_round_trip_relinks_relative_sources_and_preserves_edit_history(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sources" / "input.wav"
            state = SceneState(181_235, (TrackState("audio", 1, 99, (
                ClipState(source, 50_010, 500_000, 200_000, 1_000_000),
                ClipState(source, 550_010, 100_000, 80_000, 1_000_000),
            )),))
            scene = root / "project.gttscene"
            document = SceneDocument(state, (SceneState(),), (state,))
            save_scene(scene, document)
            payload = json.loads(scene.read_text(encoding="utf-8"))
            self.assertEqual(payload["sources"], {"media-1": "sources/input.wav"})
            self.assertEqual(load_scene(scene), document)
            moved = root / "moved"
            moved.mkdir()
            new_scene = moved / scene.name
            scene.replace(new_scene)
            restored = load_scene(new_scene)
            self.assertEqual(restored.scene.tracks[0].clips[0].path, moved / "sources" / "input.wav")
            self.assertEqual(restored.scene.tracks[0].clips[0].source_start, 200_000)

    def test_overlaps_across_same_kind_are_rejected_but_audio_video_can_share_time(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "project.gttscene"
            clip = ClipState(path.with_suffix(".wav"), 0, 100_000, 0, 100_000)
            audio = TrackState("audio", 1, 100, (clip,))
            video = TrackState("video", 1, 100, (clip,))
            save_scene(path, SceneDocument(SceneState(0, (audio, video))))
            self.assertEqual(len(load_scene(path).scene.tracks), 2)
            save_scene(path, SceneDocument(SceneState(0, (audio, TrackState("audio", 2, 100, (clip,))))))
            with self.assertRaisesRegex(ValueError, "перекрываются"):
                load_scene(path)
