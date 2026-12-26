from dataclasses import dataclass

SECOND = 1_000_000
GRID_STEP = 100_000
MIN_BPM = 30
MAX_BPM = 300
MAX_BEATS = 16
BEAT_UNITS = (2, 4, 8, 16)
GRID_DIVISIONS = (0, 1, 2, 4, 8, 16, 32)


@dataclass(frozen=True)
class Pulse:
    """An interval in microseconds, kept as a ratio to avoid cumulative rounding."""

    numerator: int
    denominator: int = 1

    def at(self, index: int) -> int:
        return (2 * index * self.numerator + self.denominator) // (2 * self.denominator)

    def at_or_after(self, position: int) -> int:
        # Invert at(), accounting for rounding to the nearest microsecond.
        scale = 2 * self.numerator
        return max(0, ((2 * position - 1) * self.denominator + scale - 1) // scale)

    def indices(self, begin: int, end: int) -> range:
        return range(self.at_or_after(begin), self.at_or_after(end + 1))

    def step(self, position: int, direction: int) -> int:
        index = self.at_or_after(position + 1) if direction > 0 else max(0, self.at_or_after(position) - 1)
        return self.at(index)

    def nearest(self, position: int) -> int:
        next_index = self.at_or_after(position)
        before, after = self.at(max(0, next_index - 1)), self.at(next_index)
        return before if position - before <= after - position else after


FIXED_GRID = Pulse(GRID_STEP)


@dataclass(frozen=True)
class ProjectSettings:
    bpm: int = 120
    beats_per_bar: int = 4
    beat_unit: int = 4
    grid_division: int = 16

    def __post_init__(self) -> None:
        if not (
            type(self.bpm) is int and MIN_BPM <= self.bpm <= MAX_BPM
            and type(self.beats_per_bar) is int and 1 <= self.beats_per_bar <= MAX_BEATS
            and type(self.beat_unit) is int and self.beat_unit in BEAT_UNITS
            and type(self.grid_division) is int and self.grid_division in GRID_DIVISIONS
        ):
            raise ValueError("Недопустимые параметры темпа, размера или сетки.")

    @property
    def beat(self) -> Pulse:
        # BPM is measured in quarter notes, even when a beat is an eighth note.
        return Pulse(240 * SECOND, self.bpm * self.beat_unit)

    @property
    def grid(self) -> Pulse:
        return Pulse(240 * SECOND, self.bpm * self.grid_division) if self.grid_division else FIXED_GRID
