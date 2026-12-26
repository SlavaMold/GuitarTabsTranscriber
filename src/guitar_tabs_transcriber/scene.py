import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from .timeline import GRID_STEP, MAX_TRACKS_PER_KIND, Clip

SCENE_EXTENSION = ".gttscene"
SCENE_FORMAT = "guitartotabs-scene"
SCENE_VERSION = 1
HISTORY_LIMIT = 50
TrackKind = Literal["audio", "video"]


@dataclass(frozen=True)
class ClipState:
    path: Path
    start: int
    duration: int
    source_start: int
    source_duration: int

    @classmethod
    def from_clip(cls, clip: Clip) -> "ClipState":
        return cls(clip.path, clip.start, clip.duration, clip.source_start, clip.source_duration)

    def make_clip(self) -> Clip:
        return Clip(
            self.path, self.duration, self.start,
            source_start=self.source_start, source_duration=self.source_duration,
        )


@dataclass(frozen=True)
class TrackState:
    kind: TrackKind
    number: int
    volume: int
    clips: tuple[ClipState, ...]


@dataclass(frozen=True)
class SceneState:
    position: int = 0
    tracks: tuple[TrackState, ...] = ()


@dataclass(frozen=True)
class SceneDocument:
    scene: SceneState
    undo: tuple[SceneState, ...] = ()
    redo: tuple[SceneState, ...] = ()


def _path_for_export(path: Path, directory: Path) -> str:
    try:
        return Path(os.path.relpath(path, directory)).as_posix()
    except ValueError:
        return path.as_posix()


def save_scene(destination: Path, document: SceneDocument) -> None:
    destination = destination.absolute()
    assets: dict[Path, str] = {}

    def encode(state: SceneState) -> dict:
        tracks = []
        for track in state.tracks:
            clips = []
            for clip in track.clips:
                asset = assets.setdefault(clip.path, f"media-{len(assets) + 1}")
                clips.append({
                    "source": asset,
                    "start_us": clip.start,
                    "duration_us": clip.duration,
                    "in_us": clip.source_start,
                    "source_duration_us": clip.source_duration,
                })
            entry = {"kind": track.kind, "number": track.number, "clips": clips}
            if track.kind == "audio":
                entry["volume_percent"] = track.volume
            tracks.append(entry)
        return {"playhead_us": state.position, "tracks": tracks}

    payload = {
        "format": SCENE_FORMAT,
        "version": SCENE_VERSION,
        "grid_us": GRID_STEP,
        "scene": encode(document.scene),
        "history": {
            "undo": [encode(state) for state in document.undo[-HISTORY_LIMIT:]],
            "redo": [encode(state) for state in document.redo[-HISTORY_LIMIT:]],
        },
        "sources": {},
    }
    payload["sources"] = {key: _path_for_export(path, destination.parent) for path, key in assets.items()}
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=destination.parent, suffix=".part", delete=False,
    )
    path = Path(temporary.name)
    try:
        with temporary:
            json.dump(payload, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
        path.replace(destination)
    finally:
        path.unlink(missing_ok=True)


def _integer(value: object, minimum: int = 0, maximum: int = (1 << 63) - 1) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Недопустимое число в файле сцены.")
    return value


def load_scene(source: Path) -> SceneDocument:
    source = source.absolute()
    with source.open(encoding="utf-8") as stream:
        payload = json.load(stream)

    try:
        if payload["format"] != SCENE_FORMAT or _integer(payload["version"], 1) != SCENE_VERSION:
            raise ValueError("Версия файла сцены не поддерживается.")
        if _integer(payload["grid_us"], 1) != GRID_STEP:
            raise ValueError("Размер сетки файла сцены не поддерживается.")
        assets = {
            key: Path(os.path.abspath(source.parent / path))
            for key, path in payload["sources"].items()
        }
        history = payload.get("history", {})
        return SceneDocument(
            _decode_state(payload["scene"], assets),
            tuple(_decode_state(state, assets) for state in history.get("undo", [])[-HISTORY_LIMIT:]),
            tuple(_decode_state(state, assets) for state in history.get("redo", [])[-HISTORY_LIMIT:]),
        )
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError("Некорректная структура файла сцены.") from error


def _decode_state(data: dict, assets: dict[str, Path]) -> SceneState:
    tracks = []
    occupied: dict[str, list[tuple[int, int]]] = {"audio": [], "video": []}
    numbers: dict[str, set[int]] = {"audio": set(), "video": set()}
    for raw_track in data["tracks"]:
        kind = raw_track["kind"]
        if kind not in ("audio", "video"):
            raise ValueError("Неизвестный тип дорожки.")
        number = _integer(raw_track["number"], 1)
        if number in numbers[kind] or len(numbers[kind]) >= MAX_TRACKS_PER_KIND:
            raise ValueError("Недопустимый номер или количество дорожек.")
        numbers[kind].add(number)
        volume = _integer(raw_track.get("volume_percent", 100), 0, 200)
        clips = []
        for raw_clip in raw_track["clips"]:
            start = _integer(raw_clip["start_us"])
            length = _integer(raw_clip["duration_us"], 1)
            source_start = _integer(raw_clip["in_us"])
            source_duration = _integer(raw_clip["source_duration_us"], 1)
            if source_start + length > source_duration:
                raise ValueError("Фрагмент выходит за пределы исходного файла.")
            clips.append(ClipState(assets[raw_clip["source"]], start, length, source_start, source_duration))
            occupied[kind].append((start, _integer(start + length, 1)))
        tracks.append(TrackState(kind, number, volume, tuple(clips)))
    for intervals in occupied.values():
        intervals.sort()
        if any(left[1] > right[0] for left, right in zip(intervals, intervals[1:])):
            raise ValueError("Клипы одного типа перекрываются.")
    return SceneState(_integer(data["playhead_us"]), tuple(tracks))
