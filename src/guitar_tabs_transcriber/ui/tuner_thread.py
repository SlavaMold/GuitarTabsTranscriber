from threading import Event
from time import monotonic

from PySide6.QtCore import QObject, QThread, Signal

from ..audio.backend import asio_driver_thread
from ..audio.live_pitch import LivePitchTracker
from ..audio.models import AudioConfiguration, AudioStreamStats
from ..audio.pitch import PitchReading
from ..audio.polyphonic_pitch import PolyphonicPitchTracker
from ..audio.stream import AudioStream


class TunerThread(QThread):
    capture_started = Signal()
    pitch_changed = Signal(object)
    notes_detected = Signal(list)

    def __init__(self, configuration: AudioConfiguration, parent: QObject, *, polyphonic: bool = False) -> None:
        super().__init__(parent)
        self._configuration = configuration
        self._polyphonic = polyphonic
        self._stop = Event()
        self.error: str | None = None
        self.stats: AudioStreamStats | None = None
        self.last_readings: tuple[PitchReading, ...] = ()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        tracker_type = PolyphonicPitchTracker if self._polyphonic else LivePitchTracker
        tracker = tracker_type(self._configuration.samplerate)
        stream = AudioStream(self._configuration)
        try:
            with asio_driver_thread():
                stream.start()
                try:
                    self.capture_started.emit()
                    self._monitor(stream, tracker)
                finally:
                    stream.stop()
                while (block := stream.read()) is not None:
                    notes = tracker.add(block.samples[:, 0], block.sample_index)
                    if notes:
                        self.notes_detected.emit(notes)
        except Exception as error:
            self.error = str(error)
        finally:
            notes = tracker.finish()
            if notes:
                self.notes_detected.emit(notes)
            self.last_readings = tracker.last_readings
            self.stats = stream.stats

    def _monitor(self, stream: AudioStream, tracker: LivePitchTracker | PolyphonicPitchTracker) -> None:
        display_at = 0.0
        deadline = monotonic() + 5
        while not self._stop.is_set():
            if not stream.active:
                raise RuntimeError("Аудиопоток остановился.")
            block = stream.read()
            if block is None:
                if monotonic() >= deadline:
                    raise RuntimeError("Аудиовход не передаёт отсчёты.")
                self._stop.wait(0.003)
                continue
            deadline = monotonic() + 5
            notes = tracker.add(block.samples[:, 0], block.sample_index)
            if notes:
                self.notes_detected.emit(notes)
            now = monotonic()
            if now >= display_at:
                self.pitch_changed.emit(tracker.readings)
                display_at = now + 0.032
