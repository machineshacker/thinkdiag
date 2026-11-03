"""Rendering helpers for the TUI gauges and charts.

Pure functions and small containers with no Textual dependency, so they can
be unit-tested directly:

* ``SignalHistory`` — time-sorted samples in parallel lists for ``bisect``.
* ``bin_series`` — per-column mean/min/max over a time window.
* ``nice_axis`` / ``tick_decimals`` — round-number axis ranges.
* ``BrailleCanvas`` — 2x4 sub-cell pixel drawing with per-cell colour.
* ``dim_color`` — blend a hex colour towards the chart background.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator

Bin = tuple[float, float, float]  # (mean, lo, hi)


class SignalHistory:
    """Time-ordered (t, v) samples stored as parallel lists.

    Parallel lists let the chart locate a window with ``bisect`` instead of
    scanning every sample.  ``maxlen`` trims the oldest samples in chunks so
    appends stay amortised O(1).
    """

    __slots__ = ("times", "values", "maxlen")

    def __init__(self, maxlen: int | None = None) -> None:
        self.times: list[float] = []
        self.values: list[float] = []
        self.maxlen = maxlen

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[float, float]]) -> SignalHistory:
        h = cls()
        for t, v in pairs:
            h.times.append(float(t))
            h.values.append(float(v))
        h.ensure_sorted()
        return h

    def append(self, sample: tuple[float, float]) -> None:
        t, v = sample
        self.times.append(t)
        self.values.append(v)
        if self.maxlen is not None and len(self.times) > self.maxlen + self.maxlen // 4:
            drop = len(self.times) - self.maxlen
            del self.times[:drop]
            del self.values[:drop]

    def ensure_sorted(self) -> None:
        """Sort by time if samples were appended out of order."""
        ts = self.times
        if any(a > b for a, b in zip(ts, ts[1:])):
            pairs = sorted(zip(ts, self.values))
            self.times = [t for t, _ in pairs]
            self.values = [v for _, v in pairs]

    def value_at(self, t: float, not_before: float | None = None) -> float | None:
        """Last value at or before ``t`` (None if none, or older than ``not_before``)."""
        i = bisect_right(self.times, t) - 1
        if i < 0:
            return None
        if not_before is not None and self.times[i] < not_before:
            return None
        return self.values[i]

    def __len__(self) -> int:
        return len(self.times)

    def __getitem__(self, i: int) -> tuple[float, float]:
        return self.times[i], self.values[i]

    def __iter__(self) -> Iterator[tuple[float, float]]:
        return zip(self.times, self.values)


def bin_series(
    times: list[float],
    values: list[float],
    t_start: float,
    t_end: float,
    n: int,
) -> list[Bin | None]:
    """Split [t_start, t_end] into ``n`` equal columns.

    Returns (mean, min, max) per column, or None for a column with no samples.
    Cost is O(n log len + samples in window), and the per-column work runs in
    C via ``sum``/``min``/``max`` on list slices.
    """
    if n <= 0 or t_end <= t_start:
        return []
    span = t_end - t_start
    idx = [bisect_left(times, t_start + span * i / n) for i in range(n)]
    idx.append(bisect_right(times, t_end))
    out: list[Bin | None] = []
    for c in range(n):
        a, b = idx[c], idx[c + 1]
        if a >= b:
            out.append(None)
            continue
        seg = values[a:b]
        out.append((sum(seg) / len(seg), min(seg), max(seg)))
    return out


_NICE_MULTIPLIERS = (1.0, 2.0, 2.5, 5.0)


def nice_axis(vmin: float, vmax: float, intervals: int = 4) -> tuple[float, float, float]:
    """Round-number axis (lo, hi, step) covering [vmin, vmax].

    Always exactly ``intervals`` steps, so the ticks land on a fixed set of
    grid rows; step is 1, 2, 2.5 or 5 times a power of ten.
    """
    if vmin > vmax:
        vmin, vmax = vmax, vmin
    span = vmax - vmin
    if span <= 0:
        pad = abs(vmax) * 0.05 or 0.5
        vmin, vmax = vmin - pad, vmax + pad
        span = vmax - vmin
    raw = span / intervals
    exp = math.floor(math.log10(raw))
    while True:
        for m in _NICE_MULTIPLIERS:
            step = m * 10.0 ** exp
            if step < raw * (1 - 1e-9):
                continue
            lo = math.floor(vmin / step + 1e-9) * step
            hi = lo + intervals * step
            if hi >= vmax - step * 1e-9:
                return _clean(lo), _clean(hi), step
        exp += 1


def _clean(x: float) -> float:
    """Drop float noise (0.30000000000000004 → 0.3) and negative zero."""
    x = round(x, 10)
    return 0.0 if x == 0 else x


def tick_decimals(step: float) -> int:
    """Decimals needed to show multiples of ``step`` exactly (2.5 → 1, 50 → 0)."""
    for d in range(7):
        scaled = step * 10 ** d
        if abs(scaled - round(scaled)) < 1e-6 * max(1.0, scaled):
            return d
    return 6


def dim_color(hex_color: str, amount: float = 0.45, bg: str = "#0a0a14") -> str:
    """Blend ``hex_color`` towards ``bg``; ``amount`` is how much colour is kept."""
    def rgb(h: str) -> tuple[int, int, int]:
        h = h.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    (r1, g1, b1), (r2, g2, b2) = rgb(hex_color), rgb(bg)
    mix = [round(c2 + (c1 - c2) * amount) for c1, c2 in ((r1, r2), (g1, g2), (b1, b2))]
    return "#{:02x}{:02x}{:02x}".format(*mix)


# Braille dot bit for pixel (x % 2, y % 4) inside one cell.
_BRAILLE_BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


class BrailleCanvas:
    """A cols x rows cell grid addressed as (2*cols) x (4*rows) pixels.

    Each cell carries one colour; when several shapes share a cell the one
    drawn with the highest ``prio`` decides it.
    """

    def __init__(self, cols: int, rows: int) -> None:
        self.cols, self.rows = cols, rows
        self._bits = [[0] * cols for _ in range(rows)]
        self._color: list[list[str | None]] = [[None] * cols for _ in range(rows)]
        self._prio = [[-1] * cols for _ in range(rows)]

    @property
    def width(self) -> int:
        return self.cols * 2

    @property
    def height(self) -> int:
        return self.rows * 4

    def set(self, x: float, y: float, color: str | None = None, prio: int = 0) -> None:
        px, py = int(round(x)), int(round(y))
        if not (0 <= px < self.width and 0 <= py < self.height):
            return
        c, r = px // 2, py // 4
        self._bits[r][c] |= _BRAILLE_BITS[py % 4][px % 2]
        if prio >= self._prio[r][c]:
            self._prio[r][c] = prio
            self._color[r][c] = color

    def line(
        self, x0: float, y0: float, x1: float, y1: float,
        color: str | None = None, prio: int = 0,
    ) -> None:
        steps = max(1, int(math.ceil(max(abs(x1 - x0), abs(y1 - y0)))))
        for i in range(steps + 1):
            f = i / steps
            self.set(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, color, prio)

    def cell(self, col: int, row: int) -> tuple[str, str | None] | None:
        """(braille char, colour) for a cell, or None if no dots are set."""
        bits = self._bits[row][col]
        if not bits:
            return None
        return chr(0x2800 + bits), self._color[row][col]
