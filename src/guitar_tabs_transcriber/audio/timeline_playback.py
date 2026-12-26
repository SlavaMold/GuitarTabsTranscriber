from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic_ns

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices, QtAudio

from ..timeline import SECOND, Clip, normalized_samples, open_wav


@dataclass
class AudioTrack:
    clip: Clip
    gain: Callable[[], float]
    rate: int
    samples: NDArray


def mix_frames(
    tracks: list[AudioTrack], origin: int, offset: int, count: int, rate: int, channels: int
) -> NDArray[np.float32]:
    elapsed_us = (offset + np.arange(count)) * (SECOND / rate)
    mix = np.zeros((count, channels), dtype=np.float32)
    for track in tracks:
        gain = track.gain()
        if gain == 0 or len(track.samples) == 0:
            continue
        local_us = origin - track.clip.start + elapsed_us
        positions = (local_us + track.clip.source_start) * (track.rate / SECOND)
        mask = (local_us >= 0) & (local_us < track.clip.duration) & (positions < len(track.samples))
        active = positions[mask]
        if not len(active):
            continue
        first = int(active[0])
        last = min(len(track.samples), int(active[-1]) + 2)
        samples = normalized_samples(track.samples[first:last])
        if channels == 1 and samples.shape[1] > 1:
            samples = samples.mean(axis=1, keepdims=True)
        source = np.arange(first, last)
        for channel in range(channels):
            values = samples[:, min(channel, samples.shape[1] - 1)]
            mix[mask, channel] += np.interp(active, source, values) * gain
    return mix


class TimelinePlayback(QObject):
    position_changed = Signal("qlonglong")
    playing_changed = Signal(bool)
    failed = Signal(str)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._timer = QTimer(self, interval=15, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._sink: QAudioSink | None = None
        self._output = None
        self._tracks: list[AudioTrack] = []
        self._origin = 0
        self._end = 0
        self._written = 0
        self._started_at = 0

    @property
    def playing(self) -> bool:
        return self._timer.isActive()

    def play(self, position: int, duration: int, audio: list[tuple[Clip, Callable[[], float]]]) -> None:
        self.pause()
        if position >= duration:
            return
        self._origin, self._end = position, duration
        self._written = 0
        try:
            sources = {}
            for clip, gain in audio:
                if clip.path not in sources:
                    sources[clip.path] = open_wav(clip.path)
                rate, samples = sources[clip.path]
                self._tracks.append(AudioTrack(clip, gain, rate, samples))
            if self._tracks:
                self._open_output()
        except (OSError, ValueError, RuntimeError) as error:
            self._release_output()
            self.failed.emit(str(error))
            return
        self._started_at = monotonic_ns()
        self._timer.start()
        self.playing_changed.emit(True)
        self._tick()

    def pause(self) -> None:
        was_playing = self.playing
        self._timer.stop()
        self._release_output()
        if was_playing:
            self.playing_changed.emit(False)

    def _open_output(self) -> None:
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            raise RuntimeError("Аудиовыход Windows недоступен.")
        for channels in (2, 1):
            for rate in dict.fromkeys((device.preferredFormat().sampleRate(), 48000, 44100)):
                fmt = QAudioFormat()
                fmt.setSampleRate(rate)
                fmt.setChannelCount(channels)
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                if device.isFormatSupported(fmt):
                    self._sink = QAudioSink(device, fmt, self)
                    self._sink.setBufferSize(fmt.bytesForDuration(80000))
                    self._output = self._sink.start()
                    if self._output is None or self._sink.error() != QtAudio.Error.NoError:
                        raise RuntimeError("Не удалось открыть аудиовыход Windows.")
                    return
        raise RuntimeError("Аудиовыход не поддерживает моно или стерео PCM.")

    def _tick(self) -> None:
        if self._sink is not None:
            if self._sink.error() not in (QtAudio.Error.NoError, QtAudio.Error.UnderrunError):
                self.pause()
                self.failed.emit("Воспроизведение аудио прервано.")
                return
            self._fill_output()
            elapsed = self._sink.processedUSecs()
        else:
            elapsed = (monotonic_ns() - self._started_at) // 1000
        position = min(self._end, self._origin + elapsed)
        self.position_changed.emit(position)
        if position >= self._end:
            self.pause()

    def _fill_output(self) -> None:
        fmt = self._sink.format()
        rate, channels = fmt.sampleRate(), fmt.channelCount()
        total_frames = ((self._end - self._origin) * rate + SECOND - 1) // SECOND
        remaining = total_frames - self._written
        count = min(fmt.framesForBytes(self._sink.bytesFree()), remaining)
        if count <= 0:
            return
        mix = mix_frames(self._tracks, self._origin, self._written, count, rate, channels)
        pcm = np.clip(np.rint(mix * 32768), -32768, 32767).astype("<i2")
        written_bytes = self._output.write(pcm.tobytes())
        if written_bytes > 0:
            self._written += fmt.framesForBytes(written_bytes)

    def _release_output(self) -> None:
        if self._sink is not None:
            self._sink.reset()
            self._sink.deleteLater()
            self._sink = None
        self._output = None
        self._tracks.clear()
