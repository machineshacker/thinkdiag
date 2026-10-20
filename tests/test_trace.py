"""Tests for trace discovery, summaries and the seekable timeline."""

from pathlib import Path

import pytest

from think_diag.can import TrcMessage, decode_message, load_dbc, parse_trc_file
from think_diag.trace import (
    TraceTimeline,
    add_recent_trace,
    load_recent_traces,
    recent_traces_file,
    clean_path_input,
    default_trace_dirs,
    find_trace_files,
    format_trace_time,
    summarize_trace,
)

TRC_DIR = Path(__file__).resolve().parent.parent / "doc" / "trc"
SAMPLE_TRC = TRC_DIR / "Start_attempt_06112023.trc"
FAULT_TRC = TRC_DIR / "start_failure.trc"

HEADER = ";$FILEVERSION=1.1\n;   Start time: 3/19/2026 15:18:49.624.0\n;\n"


def _write_trc(path: Path, rows: list[tuple[float, int, str]]) -> Path:
    lines = [HEADER]
    for n, (t_ms, can_id, data) in enumerate(rows, 1):
        dlc = len(data.split())
        lines.append(f"{n:>6})  {t_ms:>10.1f}  Rx  {can_id:>8X}  {dlc}  {data} \n")
    path.write_text("".join(lines))
    return path


@pytest.fixture(scope="module")
def db():
    return load_dbc()


class TestSummarize:
    def test_reads_head_and_tail(self, tmp_path):
        p = _write_trc(tmp_path / "a.trc", [(100.0, 0x301, "00 00"), (2600.0, 0x301, "00 00")])
        s = summarize_trace(p)
        assert s.frames == 2
        assert s.duration_s == pytest.approx(2.5)
        assert s.start_time == "3/19/2026 15:18:49.624"

    def test_empty_trace_has_unknowns(self, tmp_path):
        p = tmp_path / "empty.trc"
        p.write_text(HEADER)
        s = summarize_trace(p)
        assert s.frames is None and s.duration_s is None

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_matches_full_parse(self):
        msgs = parse_trc_file(SAMPLE_TRC)
        s = summarize_trace(SAMPLE_TRC)
        assert s.frames == len(msgs)
        assert s.duration_s == pytest.approx((msgs[-1].time_ms - msgs[0].time_ms) / 1000)


class TestDiscovery:
    def test_find_trace_files_newest_first(self, tmp_path):
        import os
        old = _write_trc(tmp_path / "old.trc", [(0.0, 1, "00")])
        new = _write_trc(tmp_path / "new.TRC", [(0.0, 1, "00")])
        (tmp_path / "notes.txt").write_text("x")
        os.utime(old, (1_000, 1_000))
        assert find_trace_files([tmp_path]) == [new.resolve(), old.resolve()]

    def test_find_trace_files_dedupes_dirs(self, tmp_path):
        _write_trc(tmp_path / "a.trc", [(0.0, 1, "00")])
        assert len(find_trace_files([tmp_path, tmp_path])) == 1

    def test_default_dirs_include_extra_and_skip_missing(self, tmp_path):
        dirs = default_trace_dirs([tmp_path, tmp_path / "missing"])
        assert dirs[0] == tmp_path.resolve()
        assert tmp_path / "missing" not in dirs
        assert len(dirs) == len(set(dirs))

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("  doc/trc/a.trc ", "doc/trc/a.trc"),
            ("'/x/210906 22.00 charging.trc'", "/x/210906 22.00 charging.trc"),
            ('"/x/a b.trc"', "/x/a b.trc"),
            (r"/x/210906\ 22.00\ charging.trc", "/x/210906 22.00 charging.trc"),
            ("/x/a b.trc", "/x/a b.trc"),  # unquoted spaces left alone
            ("", ""),
        ],
    )
    def test_clean_path_input(self, raw, expected):
        assert clean_path_input(raw) == expected

    def test_format_trace_time(self):
        assert format_trace_time(0) == "00:00.0"
        assert format_trace_time(83.42) == "01:23.4"
        assert format_trace_time(3725) == "1:02:05"
        assert format_trace_time(-1) == "00:00.0"


class TestTimeline:
    @pytest.fixture(scope="class")
    def timeline(self, db):
        if not SAMPLE_TRC.exists():
            pytest.skip("sample .trc not found")
        # Small checkpoint interval so seeks cross several checkpoints.
        return TraceTimeline(parse_trc_file(SAMPLE_TRC), db, checkpoint_every=250)

    def test_bounds(self, timeline):
        assert len(timeline) > 0
        assert timeline.start == timeline.messages[0].time_ms / 1000
        assert timeline.duration == pytest.approx(timeline.end - timeline.start)

    def test_count_at(self, timeline):
        assert timeline.count_at(timeline.start - 1) == 0
        assert timeline.count_at(timeline.end) == len(timeline)
        mid = timeline.times[len(timeline) // 2]
        assert timeline.times[timeline.count_at(mid) - 1] <= mid

    def test_state_at_matches_linear_replay(self, timeline, db):
        for count in (0, 1, 249, 250, 251, 1234, len(timeline)):
            expected: dict = {}
            for m in timeline.messages[:count]:
                d = decode_message(db, m.can_id, m.data)
                if d is not None:
                    expected[m.can_id] = d
            assert timeline.state_at(count) == expected, count

    def test_state_at_is_a_copy(self, timeline):
        a = timeline.state_at(len(timeline))
        a.clear()
        assert timeline.state_at(len(timeline))

    def test_find_events_onsets_only(self, db):
        # Minimal fake: a 0x610 signal toggling 0 -> 5 -> 5 -> 0 -> 7.
        msgs = [TrcMessage(i, i * 100.0, "Rx", 0x610, 8, bytes(8)) for i in range(5)]
        tl = TraceTimeline(msgs, db)
        values = [0, 5, 5, 0, 7]
        tl.decoded = [("EDL_Data00", {"BMS_Highest_Err_Reason": v}) for v in values]
        events = tl.find_events({0x610: ["BMS_Highest_Err_Reason", "absent_sig"]})
        assert [e.index for e in events] == [1, 4]
        assert events[0].text == "EDL_Data00.BMS_Highest_Err_Reason = 5"
        assert events[1].time_s == pytest.approx(0.4)

    @pytest.mark.skipif(not FAULT_TRC.exists(), reason="fault .trc not found")
    def test_find_events_on_real_fault_trace(self, db):
        tl = TraceTimeline(parse_trc_file(FAULT_TRC), db)
        events = tl.find_events({0x610: ["BMS_Contactor_Conditions_Code"]})
        assert events and "BMS_Contactor_Conditions_Code" in events[0].text


class TestRecentTraces:
    def test_most_recent_first_without_duplicates(self, tmp_path):
        a = _write_trc(tmp_path / "a.trc", [(0.0, 1, "00")])
        b = _write_trc(tmp_path / "b.trc", [(0.0, 1, "00")])
        add_recent_trace(a)
        add_recent_trace(b)
        add_recent_trace(a)
        assert load_recent_traces() == [a.resolve(), b.resolve()]

    def test_limit_and_missing_files_dropped(self, tmp_path):
        paths = [_write_trc(tmp_path / f"{i}.trc", [(0.0, 1, "00")]) for i in range(5)]
        for p in paths:
            add_recent_trace(p, limit=3)
        assert len(load_recent_traces()) == 3
        paths[-1].unlink()
        assert paths[-1].resolve() not in load_recent_traces()

    def test_corrupt_file_is_ignored(self):
        f = recent_traces_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{not json")
        assert load_recent_traces() == []

    def test_uses_isolated_config_dir(self, tmp_path):
        assert str(recent_traces_file()).startswith(str(tmp_path))
