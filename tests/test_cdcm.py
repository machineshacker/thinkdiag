"""Tests for the CDCM PTC-latch reset: protocol, emulated firmware, simulator and TUI."""

import sys
import time
from pathlib import Path
from unittest.mock import patch

import can
import pytest
from textual.widgets import Button, Static

from think_diag.bms_codes import EDL_DATA00_ID
from think_diag.can import (
    BMS_RESET_ACK_DATA,
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    connect_bus,
    decode_message,
    load_dbc,
)
from think_diag.cdcm import (
    CDCM_DIAG_REQ_ID,
    CDCM_DIAG_RESP_ID,
    CDCM_ERROR_ID,
    CDCM_PTC_ID,
    CDCM_RESET_DATA,
    cdcm_fault_reasons,
    parse_cdcm_reset_response,
)
from think_diag.tui import ThinkDiagApp

ROOT = Path(__file__).resolve().parent.parent
CDCM_DIR = ROOT / "cdcm"
needs_firmware = pytest.mark.skipif(
    not (CDCM_DIR / "cdcm.hex").exists(), reason="cdcm/ firmware and emulator not found"
)
FAULT_TRC = ROOT / "doc" / "trc" / "start_failure.trc"


def _strip_markup(s: str) -> str:
    import re
    return re.sub(r"\[/?[^\]]*\]", "", s)


@pytest.fixture(scope="module")
def db():
    return load_dbc()


def _snapshot(db, frames):
    snap = {}
    for frame_id, data in frames:
        snap[frame_id] = decode_message(db, frame_id, data)
    return snap


# ── protocol ──────────────────────────────────────────────────────────────


class TestProtocol:
    def test_request_is_clear_diagnostic_information(self):
        assert CDCM_DIAG_REQ_ID == 0x776
        assert CDCM_DIAG_RESP_ID == 0x77E
        assert CDCM_RESET_DATA == bytes.fromhex("0314FF0000000000")

    def test_parse_positive_response(self):
        assert parse_cdcm_reset_response(bytes.fromhex("0354FF0000000000")) is True

    def test_parse_negative_response(self):
        assert parse_cdcm_reset_response(bytes.fromhex("037F142200000000")) is False

    def test_parse_unrelated_frame(self):
        assert parse_cdcm_reset_response(bytes.fromhex("0000000000000000")) is None

    def test_fault_reasons_latched(self, db):
        snap = _snapshot(db, [
            (CDCM_ERROR_ID, bytes([0, 0, 0, 0, 0, 0x10, 0, 0])),
            (CDCM_PTC_ID, bytes([1 << 5, 0, 0, 0, 0, 0, 0, 0])),
            (EDL_DATA00_ID, bytes([0, 0, 0, 0, 0, 0, 43, (5 << 3) | 1])),
        ])
        reasons = cdcm_fault_reasons(snap)
        assert len(reasons) == 3
        assert any("PTCHVMissing" in r for r in reasons)
        assert any("Terminate Fuel" in r for r in reasons)
        assert any("43" in r for r in reasons)

    def test_fault_reasons_clear(self, db):
        snap = _snapshot(db, [
            (CDCM_ERROR_ID, bytes(8)),
            (CDCM_PTC_ID, bytes([2 << 5, 0, 0, 0, 0, 0, 0, 0])),
            (EDL_DATA00_ID, bytes(8)),
        ])
        assert cdcm_fault_reasons(snap) == []

    def test_fault_reasons_empty_snapshot(self):
        assert cdcm_fault_reasons({}) == []


# ── the original CDCM firmware, emulated ──────────────────────────────────


@needs_firmware
class TestFirmware:
    """The reset frame checked against the real diag_handler, not our reading of it."""

    def _cdcm(self, latched=True):
        from think_diag.sim import SimulatedCdcm
        return SimulatedCdcm(latched=latched)

    def test_dump_has_latch_set(self):
        from think_diag.sim import SimulatedCdcm
        assert SimulatedCdcm().latched

    def test_reset_frame_clears_latch_and_eeprom(self):
        cdcm = self._cdcm()
        replies = cdcm.receive(CDCM_DIAG_REQ_ID, CDCM_RESET_DATA)
        assert replies == [(CDCM_DIAG_RESP_ID, bytes.fromhex("0354FF0000000000"))]
        assert parse_cdcm_reset_response(replies[0][1]) is True
        assert not cdcm.latched
        assert cdcm.eeprom[0x0A] == 0

    def test_trailing_bytes_ignored(self):
        cdcm = self._cdcm()
        replies = cdcm.receive(CDCM_DIAG_REQ_ID, bytes.fromhex("0314FF00AABBCCDD"))
        assert parse_cdcm_reset_response(replies[0][1]) is True
        assert not cdcm.latched

    @pytest.mark.parametrize("request_hex, sid", [
        ("0314000000000000", "14"),    # single group, not "all groups"
        ("0210810000000000", "10"),    # StartDiagnosticSession
        ("0214FF0000000000", "14"),    # wrong length byte
    ])
    def test_other_requests_rejected_latch_kept(self, request_hex, sid):
        cdcm = self._cdcm()
        replies = cdcm.receive(CDCM_DIAG_REQ_ID, bytes.fromhex(request_hex.ljust(16, "0")))
        assert replies[0][1][:4] == bytes.fromhex(f"037F{sid}22")
        assert parse_cdcm_reset_response(replies[0][1]) is False
        assert cdcm.latched
        assert cdcm.eeprom[0x0A] == 1

    def test_reset_on_healthy_module_still_acks(self):
        cdcm = self._cdcm(latched=False)
        replies = cdcm.receive(CDCM_DIAG_REQ_ID, CDCM_RESET_DATA)
        assert parse_cdcm_reset_response(replies[0][1]) is True

    def test_other_ids_ignored(self):
        assert self._cdcm().receive(0x775, CDCM_RESET_DATA) == []


@needs_firmware
class TestPtcFeedbackLatch:
    """Which heater feedback codes latch the fault (cdcm/analysis/tools/test_ptc_feedback.py)."""

    @pytest.fixture(scope="class")
    def feedback(self):
        sys.path.insert(0, str(CDCM_DIR / "analysis" / "tools"))
        import test_ptc_feedback
        return test_ptc_feedback

    def test_hv_missing_code_latches_eeprom(self, feedback):
        r = feedback.run(feedback.pulses(50, 50))
        assert r["hv_missing_latch"]
        assert (0x0A, 1) in r["ee_writes"]

    def test_no_problem_code_does_not_latch(self, feedback):
        r = feedback.run(feedback.pulses(400, 100))
        assert not r["hv_missing_latch"]
        assert r["ee_writes"] == []

    def test_other_failure_not_latched(self, feedback):
        r = feedback.run(feedback.pulses(200, 100))
        assert r["other_error"]
        assert not r["hv_missing_latch"]

    def test_line_stuck_is_comm_broken_not_latched(self, feedback):
        r = feedback.run(lambda t: False)
        assert r["comm_broken"]
        assert not r["hv_missing_latch"]

    def test_not_checked_unless_vehicle_running(self, feedback):
        r = feedback.run(feedback.pulses(50, 50), vehicle_run=False)
        assert not r["hv_missing_latch"]


# ── simulated car bus ─────────────────────────────────────────────────────


def _drain(bus, seconds=0.6):
    frames = {}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        msg = bus.recv(timeout=0.05)
        if msg is not None:
            frames.setdefault(msg.arbitration_id, []).append(bytes(msg.data))
    return frames


def _send(bus, frame_id, data):
    bus.send(can.Message(arbitration_id=frame_id, data=data, is_extended_id=False))


@needs_firmware
class TestSimulatedCar:
    def test_connect_bus_sim(self):
        bus, info = connect_bus("sim")
        assert info["kind"] == "sim"
        assert bus.cdcm.latched

    def test_broadcasts_decode_as_faulted(self, db):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        frames = _drain(bus)
        snap = _snapshot(db, [(fid, data[-1]) for fid, data in frames.items()])
        assert len(cdcm_fault_reasons(snap)) == 3
        edl = snap[EDL_DATA00_ID][1]
        assert int(edl["BMS_Contactor_Conditions_Code"]) == 43
        assert int(edl["BMS_Highest_Err_Reason"]) == 5
        assert int(edl["Remote_Comm_Fault"]) == 1

    def test_full_reset_sequence(self, db):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        _drain(bus, 0.2)
        _send(bus, CDCM_DIAG_REQ_ID, CDCM_RESET_DATA)
        assert _drain(bus, 0.2)[CDCM_DIAG_RESP_ID] == [bytes.fromhex("0354FF0000000000")]
        _send(bus, BMS_RESET_ID, BMS_RESET_DATA)
        frames = _drain(bus)
        assert frames[BMS_RESET_ACK_ID] == [BMS_RESET_ACK_DATA]
        snap = _snapshot(db, [(fid, data[-1]) for fid, data in frames.items()])
        assert cdcm_fault_reasons(snap) == []

    def test_bms_refaults_if_cdcm_still_latched(self, db):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        _drain(bus, 0.2)
        _send(bus, BMS_RESET_ID, BMS_RESET_DATA)
        frames = _drain(bus)
        assert BMS_RESET_ACK_ID in frames
        snap = _snapshot(db, [(EDL_DATA00_ID, frames[EDL_DATA00_ID][-1])])
        assert cdcm_fault_reasons(snap)


# ── TUI ───────────────────────────────────────────────────────────────────


def _cdcm_text(app) -> str:
    return " ".join(_strip_markup(str(w.render())) for w in app.query("#content Static"))


async def _wait_for(pilot, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await pilot.pause(0.1)
    return cond()


@needs_firmware
class TestCdcmView:
    @pytest.mark.asyncio
    async def test_reset_sequence_end_to_end(self):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        with patch("think_diag.tui.connect_bus", return_value=(bus, {"kind": "sim"})):
            app = ThinkDiagApp()
            async with app.run_test(size=(160, 80)) as pilot:
                await pilot.click("#btn-cdcm")
                banner = app.query_one("#cdcm-reset-banner", Static)
                reset_btn = app.query_one("#btn-cdcm-reset", Button)
                assert await _wait_for(pilot, lambda: banner.has_class("visible"))
                assert reset_btn.has_class("visible")
                assert "PTCHVMissing" in _strip_markup(str(banner.render()))

                await pilot.click("#btn-cdcm-reset")
                assert await _wait_for(pilot, lambda: app._cdcm_reset_stage == "done")

                # 0x776 first, the BMS reset only after the CDCM confirmed.
                assert [fid for fid, _ in bus.sent] == [CDCM_DIAG_REQ_ID, BMS_RESET_ID]
                assert bus.sent[0][1] == CDCM_RESET_DATA
                assert not bus.cdcm.latched
                assert bus.cdcm.eeprom[0x0A] == 0
                assert not banner.has_class("visible")
                assert not reset_btn.has_class("visible")
                assert "reset complete" in _cdcm_text(app)

                # Stays cleared as fresh frames arrive.
                await pilot.pause(1.2)
                assert not banner.has_class("visible")
                assert not reset_btn.has_class("visible")

    @pytest.mark.asyncio
    async def test_fault_returning_after_reset_shows_again(self):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        with patch("think_diag.tui.connect_bus", return_value=(bus, {"kind": "sim"})):
            app = ThinkDiagApp()
            async with app.run_test(size=(160, 80)) as pilot:
                await pilot.click("#btn-cdcm")
                await _wait_for(pilot, lambda: app.query_one("#btn-cdcm-reset").has_class("visible"))
                await pilot.click("#btn-cdcm-reset")
                assert await _wait_for(pilot, lambda: app._cdcm_reset_stage == "done")

                bus.cdcm.latch_hv_missing()  # heater reports HV missing again
                banner = app.query_one("#cdcm-reset-banner", Static)
                assert await _wait_for(pilot, lambda: banner.has_class("visible"))
                assert app.query_one("#btn-cdcm-reset").has_class("visible")
                assert "came back" in _cdcm_text(app)

    @pytest.mark.asyncio
    async def test_no_cdcm_reply_fails_without_bms_reset(self):
        from think_diag.sim import SimulatedCarBus

        class SilentCdcmBus(SimulatedCarBus):
            def send(self, msg):
                self.sent.append((msg.arbitration_id, bytes(msg.data)))

        bus = SilentCdcmBus()
        with patch("think_diag.tui.connect_bus", return_value=(bus, {"kind": "sim"})), \
                patch("think_diag.tui.CDCM_RESET_TIMEOUT_S", 0.3):
            app = ThinkDiagApp()
            async with app.run_test(size=(160, 80)) as pilot:
                await pilot.click("#btn-cdcm")
                reset_btn = app.query_one("#btn-cdcm-reset", Button)
                await _wait_for(pilot, lambda: reset_btn.has_class("visible"))
                await pilot.click("#btn-cdcm-reset")
                assert await _wait_for(pilot, lambda: app._cdcm_reset_stage == "failed")
                assert [fid for fid, _ in bus.sent] == [CDCM_DIAG_REQ_ID]
                assert "TRY AGAIN" in str(reset_btn.label)
                assert not reset_btn.disabled
                assert "No reply from the CDCM" in _cdcm_text(app)
                assert app.query_one("#cdcm-reset-banner").has_class("visible")

    @pytest.mark.asyncio
    async def test_negative_response_fails_without_bms_reset(self):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus()
        with patch("think_diag.tui.connect_bus", return_value=(bus, {"kind": "sim"})), \
                patch("think_diag.tui.CDCM_RESET_DATA", bytes.fromhex("0314000000000000")):
            app = ThinkDiagApp()
            async with app.run_test(size=(160, 80)) as pilot:
                await pilot.click("#btn-cdcm")
                reset_btn = app.query_one("#btn-cdcm-reset", Button)
                await _wait_for(pilot, lambda: reset_btn.has_class("visible"))
                await pilot.click("#btn-cdcm-reset")
                assert await _wait_for(pilot, lambda: app._cdcm_reset_stage == "failed")
                assert [fid for fid, _ in bus.sent] == [CDCM_DIAG_REQ_ID]
                assert bus.cdcm.latched
                assert "rejected" in _cdcm_text(app)

    @pytest.mark.asyncio
    async def test_no_banner_on_healthy_car(self):
        from think_diag.sim import SimulatedCarBus
        bus = SimulatedCarBus(cdcm_latched=False)
        with patch("think_diag.tui.connect_bus", return_value=(bus, {"kind": "sim"})):
            app = ThinkDiagApp()
            async with app.run_test(size=(160, 80)) as pilot:
                await pilot.click("#btn-cdcm")
                await pilot.pause(1.2)
                assert app.query("#data-table")
                assert not app.query_one("#cdcm-reset-banner").has_class("visible")
                assert not app.query_one("#btn-cdcm-reset").has_class("visible")


@pytest.mark.skipif(not FAULT_TRC.exists(), reason="start_failure.trc not found")
class TestCdcmViewTrace:
    @pytest.mark.asyncio
    async def test_trace_shows_warning_without_reset_button(self):
        app = ThinkDiagApp(trc_path=str(FAULT_TRC))
        async with app.run_test(size=(160, 80)) as pilot:
            await pilot.click("#btn-cdcm")
            await pilot.pause()
            assert app.query_one("#cdcm-reset-banner").has_class("visible")
            assert not app.query_one("#btn-cdcm-reset").has_class("visible")
