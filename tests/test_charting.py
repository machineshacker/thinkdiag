"""Tests for the gauge/chart rendering helpers."""

import math

import pytest

from think_diag.charting import (
    BrailleCanvas,
    SignalHistory,
    bin_series,
    dim_color,
    nice_axis,
    tick_decimals,
)


class TestSignalHistory:
    def test_append_and_index(self):
        h = SignalHistory()
        h.append((1.0, 10.0))
        h.append((2.0, 20.0))
        assert len(h) == 2
        assert h[0] == (1.0, 10.0)
        assert h[-1] == (2.0, 20.0)
        assert list(h) == [(1.0, 10.0), (2.0, 20.0)]

    def test_maxlen_trims_oldest(self):
        h = SignalHistory(maxlen=100)
        for i in range(1000):
            h.append((float(i), float(i)))
        assert 100 <= len(h) <= 125
        assert h[-1] == (999.0, 999.0)
        assert h.times == sorted(h.times)

    def test_from_pairs_sorts(self):
        h = SignalHistory.from_pairs([(3, 30), (1, 10), (2, 20)])
        assert h.times == [1.0, 2.0, 3.0]
        assert h.values == [10.0, 20.0, 30.0]

    def test_value_at(self):
        h = SignalHistory.from_pairs([(1, 10), (2, 20), (3, 30)])
        assert h.value_at(0.5) is None
        assert h.value_at(2.0) == 20.0
        assert h.value_at(2.9) == 20.0
        assert h.value_at(99) == 30.0
        assert h.value_at(2.5, not_before=2.6) is None


class TestBinSeries:
    def test_mean_min_max_per_column(self):
        times = [0.0, 0.5, 1.0, 1.5, 3.5]
        values = [1.0, 3.0, 10.0, 20.0, 7.0]
        bins = bin_series(times, values, 0.0, 4.0, 4)
        assert bins[0] == (2.0, 1.0, 3.0)
        assert bins[1] == (15.0, 10.0, 20.0)
        assert bins[2] is None
        assert bins[3] == (7.0, 7.0, 7.0)

    def test_window_bounds_exclude_outside_samples(self):
        bins = bin_series([-5.0, 1.0, 50.0], [100.0, 1.0, 100.0], 0.0, 2.0, 2)
        assert bins == [None, (1.0, 1.0, 1.0)]

    def test_sample_at_window_end_lands_in_last_column(self):
        bins = bin_series([2.0], [5.0], 0.0, 2.0, 2)
        assert bins == [None, (5.0, 5.0, 5.0)]

    def test_empty(self):
        assert bin_series([], [], 0.0, 1.0, 3) == [None, None, None]
        assert bin_series([1.0], [1.0], 0.0, 1.0, 0) == []


class TestNiceAxis:
    @pytest.mark.parametrize("vmin,vmax,expected", [
        (0.0, 100.0, (0.0, 100.0, 25.0)),
        (312.3, 348.9, (310.0, 350.0, 10.0)),
        (390.2, 390.4, (390.2, 390.4, 0.05)),
        (-22.1, 61.7, (-25.0, 75.0, 25.0)),
        (0.0, 1.6, (0.0, 2.0, 0.5)),
    ])
    def test_examples(self, vmin, vmax, expected):
        lo, hi, step = nice_axis(vmin, vmax)
        assert lo == pytest.approx(expected[0])
        assert hi == pytest.approx(expected[1])
        assert step == pytest.approx(expected[2])

    @pytest.mark.parametrize("vmin,vmax", [
        (0.0, 1.0), (-3.7, 2.2), (1234.5, 1299.9), (0.0012, 0.0019),
        (-100.0, -99.0), (17.0, 17.0), (0.0, 0.0),
    ])
    def test_covers_range_with_four_round_steps(self, vmin, vmax):
        lo, hi, step = nice_axis(vmin, vmax)
        assert lo <= vmin + 1e-9 and hi >= vmax - 1e-9
        assert hi - lo == pytest.approx(4 * step)
        mantissa = step / 10 ** math.floor(math.log10(step))
        assert any(mantissa == pytest.approx(m) for m in (1, 2, 2.5, 5, 10))

    def test_reversed_input(self):
        assert nice_axis(100.0, 0.0) == nice_axis(0.0, 100.0)


def test_tick_decimals():
    assert tick_decimals(50.0) == 0
    assert tick_decimals(2.5) == 1
    assert tick_decimals(0.25) == 2
    assert tick_decimals(0.05) == 2


def test_dim_color():
    assert dim_color("#ffffff", 1.0, bg="#000000") == "#ffffff"
    assert dim_color("#ffffff", 0.0, bg="#000000") == "#000000"
    assert dim_color("#ff0000", 0.5, bg="#000000") == "#800000"


class TestBrailleCanvas:
    def test_pixels_map_to_braille_dots(self):
        c = BrailleCanvas(2, 1)
        assert c.cell(0, 0) is None
        c.set(0, 0, "#fff")
        assert c.cell(0, 0) == ("⠁", "#fff")
        c.set(1, 3, "#fff")
        assert c.cell(0, 0)[0] == chr(0x2800 | 0x01 | 0x80)
        c.set(2, 0)
        assert c.cell(1, 0)[0] == "⠁"

    def test_out_of_bounds_ignored(self):
        c = BrailleCanvas(1, 1)
        c.set(-1, 0)
        c.set(2, 0)
        c.set(0, 4)
        assert c.cell(0, 0) is None

    def test_higher_priority_owns_cell_colour(self):
        c = BrailleCanvas(1, 1)
        c.set(0, 0, "red", prio=2)
        c.set(1, 1, "blue", prio=1)
        assert c.cell(0, 0)[1] == "red"
        c.set(0, 1, "green", prio=3)
        assert c.cell(0, 0)[1] == "green"

    def test_line_is_continuous(self):
        c = BrailleCanvas(10, 1)
        c.line(0, 0, 19, 3)
        assert all(c.cell(col, 0) is not None for col in range(10))
