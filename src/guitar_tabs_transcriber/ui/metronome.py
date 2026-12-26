from dataclasses import dataclass
from pathlib import Path
from time import monotonic_ns
from wave import Error as WaveError
from wave import open as open_wave

from PySide6.QtCore import QObject, QSettings, QTimer, QUrl, Qt, Slot
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtWidgets import QApplication

from ..rhythm import ProjectSettings
from . import APP_NAME

SOUND_DIRECTORY = Path(__file__).resolve().parents[1] / "assets" / "metronome"
DEFAULT_CLICK = SOUND_DIRECTORY / "default.wav"


@dataclass(frozen=True)
class MetronomeSounds:
    volume: int = 50
    beat: Path | None = None
    accent: Path | None = None

    @classmethod
    def load(cls) -> "MetronomeSounds":
        settings = QSettings("GuitarToTabs", APP_NAME)
        volume = settings.value("metronome/volume", 50, type=int)
        beat = settings.value("metronome/beat", "", type=str)
        accent = settings.value("metronome/accent", "", type=str)
        return cls(min(100, max(0, volume)), Path(beat) if beat else None, Path(accent) if accent else None)

    def save(self) -> None:
        settings = QSettings("GuitarToTabs", APP_NAME)
        settings.setValue("metronome/volume", self.volume)
        settings.setValue("metronome/beat", str(self.beat) if self.beat else "")
        settings.setValue("metronome/accent", str(self.accent) if self.accent else "")


def check_click_file(path: Path) -> None:
    try:
        with open_wave(str(path), "rb") as wave:
            frames = wave.getnframes()
            channels = wave.getnchannels()
            if (
                wave.getsampwidth() != 2 or channels not in (1, 2)
                or not 0 < frames <= 2 * wave.getframerate()
                or len(wave.readframes(frames)) != frames * channels * 2
            ):
                raise ValueError
    except (OSError, EOFError, WaveError, ValueError) as error:
        raise ValueError("Выбери WAV PCM 16 бит до 2 секунд, моно или стерео.") from error


class Metronome(QObject):
    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._settings = ProjectSettings()
        self._sounds = MetronomeSounds.load()
        self._effects = (QSoundEffect(self), QSoundEffect(self))
        self._timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer, interval=8)
        self._timer.timeout.connect(self._idle_tick)
        self._enabled = False
        self._transport = False
        self._position = 0
        self._next_beat = 0
        self._epoch = 0
        self.set_sounds(self._sounds)

    @property
    def sounds(self) -> MetronomeSounds:
        return self._sounds

    def set_sounds(self, sounds: MetronomeSounds) -> None:
        self._sounds = sounds
        default = DEFAULT_CLICK if DEFAULT_CLICK.is_file() else sounds.beat
        for effect, path, gain in zip(self._effects, (sounds.beat, sounds.accent), (0.65, 1.0)):
            source = path if path is not None and path.is_file() else default
            effect.setSource(QUrl.fromLocalFile(str(source)) if source is not None and source.is_file() else QUrl())
            effect.setVolume(sounds.volume / 100 * gain)

    @Slot(object)
    def set_rhythm(self, settings: ProjectSettings) -> None:
        if self._settings.beat == settings.beat and self._settings.beats_per_bar == settings.beats_per_bar:
            self._settings = settings
            return
        self._settings = settings
        self._reset(immediate=False)

    @Slot(bool)
    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._reset(immediate=True)
        if not enabled:
            for effect in self._effects:
                effect.stop()

    @Slot(bool, "qlonglong")
    def set_transport(self, active: bool, position: int) -> None:
        self._transport = active
        self._position = position
        self._reset(immediate=active)

    def _reset(self, *, immediate: bool) -> None:
        self._timer.stop()
        if self._transport:
            self._next_beat = self._settings.beat.at_or_after(self._position if immediate else self._position + 1)
            self._advance(self._position)
        elif self._enabled:
            self._epoch = monotonic_ns()
            self._next_beat = 0 if immediate else 1
            self._timer.start()
            self._advance(0)

    @Slot("qlonglong")
    def update_transport(self, position: int) -> None:
        self._position = position
        if self._transport:
            self._advance(position)

    def _idle_tick(self) -> None:
        self._advance((monotonic_ns() - self._epoch) // 1000)

    def _advance(self, position: int) -> None:
        if not self._enabled:
            return
        last_due = self._settings.beat.at_or_after(position + 1) - 1
        if last_due >= self._next_beat:
            self._next_beat = last_due + 1
            accent = last_due % self._settings.beats_per_bar == 0
            effect = self._effects[accent]
            if effect.status() == QSoundEffect.Status.Ready:
                effect.play()
            elif effect.status() != QSoundEffect.Status.Loading and self._sounds.volume:
                QApplication.beep()
