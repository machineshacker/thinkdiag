"""Tests for the think-diag entry point argument handling."""

from pathlib import Path
from unittest.mock import patch

import pytest

from think_diag.__main__ import build_parser, main


class TestParser:
    def test_defaults(self):
        args = build_parser().parse_args([])
        assert args.trc_file is None
        assert args.dbc is None
        assert args.baud == 2_000_000
        assert args.interface == "auto"
        assert args.port is None
        assert args.elm_baud == 38_400

    def test_elm327_options(self):
        args = build_parser().parse_args(
            ["--interface", "elm327", "--port", "/dev/rfcomm0", "--elm-baud", "115200"]
        )
        assert args.interface == "elm327"
        assert args.port == "/dev/rfcomm0"
        assert args.elm_baud == 115200

    def test_rejects_unknown_interface(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["--interface", "pcan"])

    def test_trace_and_options(self):
        args = build_parser().parse_args(["x.trc", "--dbc", "a.dbc", "--baud", "115200"])
        assert args.trc_file == Path("x.trc")
        assert args.dbc == "a.dbc"
        assert args.baud == 115200


class TestMain:
    def test_missing_trace_file_errors(self, tmp_path):
        with pytest.raises(SystemExit) as exc:
            main([str(tmp_path / "missing.trc")])
        assert exc.value.code == 2

    def test_launches_tui_live(self):
        with patch("think_diag.tui.run_tui") as run:
            main([])
        run.assert_called_once_with(
            dbc_path=None,
            trc_path=None,
            tty_baudrate=2_000_000,
            interface="auto",
            port=None,
            elm_baudrate=38_400,
            trace_dir=None,
        )

    def test_launches_tui_with_trace(self, tmp_path):
        trc = tmp_path / "t.trc"
        trc.write_text("")
        with patch("think_diag.tui.run_tui") as run:
            main([str(trc)])
        assert run.call_args.kwargs["trc_path"] == str(trc)

    def test_folder_opens_picker(self, tmp_path):
        with patch("think_diag.tui.run_tui") as run:
            main([str(tmp_path)])
        assert run.call_args.kwargs["trc_path"] is None
        assert run.call_args.kwargs["trace_dir"] == str(tmp_path)
