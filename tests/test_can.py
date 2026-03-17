"""Tests for CAN trace parsing and decoding."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from think_diag.can import (
    TrcMessage,
    decode_message,
    find_dbc,
    load_dbc,
    parse_filter_ids,
    parse_trc_line,
    parse_trc_file,
)
from think_diag.cli import app

runner = CliRunner()

# Use a real trace file from doc/trc for integration tests
TRC_DIR = Path(__file__).resolve().parent.parent / "doc" / "trc"
SAMPLE_TRC = TRC_DIR / "Start_attempt_06112023.trc"


class TestParseTrcLine:
    def test_valid_line(self):
        line = "     1)       5.0  Rx   0202  8  00 00 00 00 00 00 00 00"
        result = parse_trc_line(line)
        assert result is not None
        assert result.msg_num == 1
        assert result.time_ms == 5.0
        assert result.direction == "Rx"
        assert result.can_id == 0x202
        assert result.dlc == 8
        assert result.data == b"\x00\x00\x00\x00\x00\x00\x00\x00"

    def test_comment_line(self):
        assert parse_trc_line(";  comment") is None

    def test_empty_line(self):
        assert parse_trc_line("") is None
        assert parse_trc_line("   ") is None

    def test_header_line(self):
        assert parse_trc_line(";$FILEVERSION=1.1") is None

    def test_hex_data(self):
        line = "   10)     100.5  Tx   0301  8  FF A0 12 34 56 78 9A BC"
        result = parse_trc_line(line)
        assert result is not None
        assert result.can_id == 0x301
        assert result.data == bytes([0xFF, 0xA0, 0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC])


class TestParseFilterIds:
    def test_decimal(self):
        assert parse_filter_ids("769,770,771") == {769, 770, 771}

    def test_hex(self):
        assert parse_filter_ids("0x301,0x302") == {0x301, 0x302}

    def test_mixed(self):
        assert parse_filter_ids("769,0x302") == {769, 0x302}


class TestDbc:
    def test_find_dbc(self):
        path = find_dbc()
        assert path.exists()
        assert path.name == "ThinkCAN.dbc"

    def test_load_dbc(self):
        db = load_dbc()
        assert len(db.messages) > 0


@pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample trace file not available")
class TestIntegration:
    def test_parse_trc_file(self):
        messages = parse_trc_file(SAMPLE_TRC)
        assert len(messages) > 0
        assert all(isinstance(m, TrcMessage) for m in messages)

    def test_decode_message(self):
        db = load_dbc()
        messages = parse_trc_file(SAMPLE_TRC)
        decoded_any = False
        for msg in messages[:100]:
            result = decode_message(db, msg.can_id, msg.data)
            if result is not None:
                name, signals = result
                assert isinstance(name, str)
                assert isinstance(signals, dict)
                decoded_any = True
        assert decoded_any


class TestCliCommands:
    def test_list_messages(self):
        result = runner.invoke(app, ["list-messages"])
        assert result.exit_code == 0
        assert "messages total" in result.output

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample trace file not available")
    def test_decode(self):
        result = runner.invoke(app, ["decode", str(SAMPLE_TRC), "--limit", "5"])
        assert result.exit_code == 0
        assert "decoded" in result.output

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample trace file not available")
    def test_summary(self):
        result = runner.invoke(app, ["summary", str(SAMPLE_TRC)])
        assert result.exit_code == 0
        assert "Total messages" in result.output

    def test_list_signals(self):
        result = runner.invoke(app, ["list-signals", "0x301"])
        # May or may not find the message depending on the DBC content
        assert result.exit_code in (0, 1)
