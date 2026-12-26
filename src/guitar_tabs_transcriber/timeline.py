from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event

import av
import numpy as np
from numpy.typing import NDArray
from scipy.io import wavfile

SECOND = 1_000_000
GRID_STEP = 100_000
MAX_TRACKS_PER_KIND = 5


@dataclass
class Clip:
    path: Path
    duration: int
    start: int = 0
    waveform: tuple[float, ...] = ()
    frame_times: tuple[int, ...] = ()
    video_origin: int = 0
    source_start: int = 0
    source_duration: int = 0
    problem: str = ""

    def __post_init__(self) -> None:
        if not self.source_duration:
            self.source_duration = self.source_start + self.duration

    @property
    def end(self) -> int:
        return self.start + self.duration

    @property
    def source_end(self) -> int:
        return self.source_start + self.duration

    @property
    def visible_frames(self) -> tuple[int, ...]:
        first = bisect_left(self.frame_times, self.source_start)
        end = bisect_left(self.frame_times, self.source_end)
        return tuple(time - self.source_start for time in self.frame_times[first:end])

    @property
    def peak(self) -> float:
        first = self.source_start * len(self.waveform) // self.source_duration if self.source_duration else 0
        end = (self.source_end * len(self.waveform) + self.source_duration - 1) // self.source_duration if self.source_duration else 0
        return max(self.waveform[first:end], default=0.0)


def overlaps(start: int, end: int, clips: list[Clip]) -> bool:
    return any(start < clip.end and clip.start < end for clip in clips)


def snap_time(position: int, edges: list[int]) -> int:
    grid = round(position / GRID_STEP) * GRID_STEP
    # An exact neighboring edge wins ties so consecutive clips can touch.
    return min((*edges, grid), key=lambda candidate: abs(candidate - position))


def split_clip(clip: Clip, position: int) -> tuple[Clip, Clip] | None:
    offset = position - clip.start
    if not 0 < offset < clip.duration:
        return None
    return (
        replace(clip, duration=offset),
        replace(clip, start=position, duration=clip.duration - offset, source_start=clip.source_start + offset),
    )


def trim_clip(clip: Clip, edge: str, position: int, neighbors: list[Clip]) -> Clip:
    if edge == "left":
        previous_end = max((item.end for item in neighbors if item.end <= clip.start), default=0)
        start = min(clip.end - 1, max(clip.start - clip.source_start, previous_end, position))
        return replace(clip, start=start, duration=clip.end - start, source_start=clip.source_start + start - clip.start)

    source_limit = clip.start + clip.source_duration - clip.source_start
    next_start = min((item.start for item in neighbors if item.start >= clip.end), default=source_limit)
    end = max(clip.start + 1, min(position, source_limit, next_start))
    return replace(clip, duration=end - clip.start)


def step_position(position: int, video_clips: list[Clip], direction: int, *, grid: bool) -> int:
    if direction > 0:
        grid_target = (position // GRID_STEP + 1) * GRID_STEP
    else:
        grid_target = max(0, ((position - 1) // GRID_STEP) * GRID_STEP)
    if not grid:
        # Prefer the visible video. At an edit boundary the preceding clip
        # can still supply the previous frame.
        visible = [(clip, clip.visible_frames) for clip in video_clips]
        for clip, frames in visible:
            if not frames or not clip.start <= position <= clip.end:
                continue
            source_position = position - clip.start
            if direction > 0:
                if source_position >= clip.duration:
                    continue
                index = bisect_right(frames, source_position)
                return clip.start + (frames[index] if index < len(frames) else clip.duration)
            index = bisect_left(frames, source_position) - 1
            if index >= 0:
                return clip.start + frames[index]
        if direction > 0:
            starts = (clip.start + frames[0] for clip, frames in visible if frames and clip.start > position)
            return min((grid_target, *starts))
        ends = (clip.start + frames[-1] for clip, frames in visible if frames and clip.end <= position)
        return max((grid_target, *ends))
    return grid_target


def open_wav(path: Path) -> tuple[int, NDArray]:
    try:
        rate, samples = wavfile.read(path, mmap=True)
    except ValueError:
        rate, samples = wavfile.read(path)
    return rate, samples.reshape(len(samples), -1) if len(samples) else samples.reshape(0, 1)


def normalized_samples(samples: NDArray) -> NDArray[np.float32]:
    if samples.dtype.kind == "f":
        return np.nan_to_num(samples.astype(np.float32, copy=False), nan=0.0, posinf=1.0, neginf=-1.0)
    bits = samples.dtype.itemsize * 8
    midpoint = 2 ** (bits - 1)
    numbers = samples.astype(np.float32)
    if samples.dtype.kind == "u":
        numbers -= midpoint
    numbers /= midpoint
    return numbers


def read_clip_header(path: Path, *, video: bool) -> Clip:
    if not video:
        rate, samples = open_wav(path)
        duration = round(len(samples) * SECOND / rate)
    else:
        with av.open(str(path)) as file:
            if not file.streams.video:
                raise ValueError("В файле отсутствует видеоряд.")
            stream = file.streams.video[0]
            duration = round(stream.duration * stream.time_base * SECOND) if stream.duration and stream.time_base else 0
        if not duration:
            return inspect_clip(path, video=True, cancelled=Event())
    if duration <= 0:
        raise ValueError("В файле отсутствуют данные для дорожки.")
    return Clip(path, duration)


def inspect_clip(path: Path, *, video: bool, cancelled: Event) -> Clip:
    if not video:
        rate, samples = open_wav(path)
        bucket_size = max(1, (len(samples) + 1199) // 1200)
        waveform = []
        for index in range(0, len(samples), bucket_size):
            if cancelled.is_set():
                break
            values = normalized_samples(samples[index:index + bucket_size])
            waveform.append(float(np.max(np.abs(values))))
        return Clip(path, round(len(samples) * SECOND / rate), waveform=tuple(waveform))

    with av.open(str(path)) as file:
        if not file.streams.video:
            raise ValueError("В файле отсутствует видеоряд.")
        stream = file.streams.video[0]
        time_base = stream.time_base
        if time_base is None:
            raise ValueError("Не удалось прочитать время кадров.")
        timestamps = set()
        end = 0
        for packet in file.demux(stream):
            if cancelled.is_set():
                break
            if packet.pts is None:
                continue
            timestamps.add(round(packet.pts * time_base * SECOND))
            end = max(end, round((packet.pts + (packet.duration or 0)) * time_base * SECOND))
        if stream.start_time is not None:
            origin = round(stream.start_time * time_base * SECOND)
        else:
            origin = min(timestamps, default=0)
        frames = tuple(sorted(timestamp - origin for timestamp in timestamps if timestamp >= origin))
        if stream.duration is not None:
            end = max(end, origin + round(stream.duration * time_base * SECOND))
        duration = max(end - origin, (frames[-1] + 1) if frames else 0)
        return Clip(path, duration, frame_times=frames, video_origin=origin)
