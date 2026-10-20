"""Tests for BMS fault-code lookup tables."""


# ── bms_codes lookup tables ────────────────────────────────────────────

class TestBmsCodes:
    def test_decode_contactor_ok(self):
        from think_diag.bms_codes import decode_contactor_code
        assert decode_contactor_code(0) == "Conditions OK"

    def test_decode_contactor_fault(self):
        from think_diag.bms_codes import decode_contactor_code
        assert "Cell Over Voltage" in decode_contactor_code(3)

    def test_decode_contactor_unknown(self):
        from think_diag.bms_codes import decode_contactor_code
        assert "Unknown" in decode_contactor_code(999)

    def test_decode_err_reason_ok(self):
        from think_diag.bms_codes import decode_err_reason
        assert decode_err_reason(0) == "No Error"

    def test_decode_err_reason_fault(self):
        from think_diag.bms_codes import decode_err_reason
        assert "Cell Under Voltage" in decode_err_reason(17)

    def test_decode_err_reason_unknown(self):
        from think_diag.bms_codes import decode_err_reason
        assert "Unknown" in decode_err_reason(999)

    def test_needs_bms_reset_service_contactor(self):
        from think_diag.bms_codes import needs_bms_reset
        # Code 24 = Contactor 1 Stuck On Fault (S)
        assert needs_bms_reset(24, 0) is True

    def test_needs_bms_reset_service_err_reason(self):
        from think_diag.bms_codes import needs_bms_reset
        # Code 47 = PTC Heater Fault (S)
        assert needs_bms_reset(0, 47) is True

    def test_needs_bms_reset_no_service_fault(self):
        from think_diag.bms_codes import needs_bms_reset
        assert needs_bms_reset(0, 0) is False
        # Code 3 = Cell Over Voltage (K) — key cycle, not service
        assert needs_bms_reset(3, 0) is False

    def test_needs_bms_reset_none_values(self):
        from think_diag.bms_codes import needs_bms_reset
        assert needs_bms_reset(None, None) is False
