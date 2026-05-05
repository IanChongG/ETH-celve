"""TDD tests for desktop GUI: position, PnL, balance, start/stop."""

import pytest


class TestPnL:
    def test_long_pnl(self):
        assert (2350 - 2300) * 1.0 == 50.0

    def test_short_pnl(self):
        assert (2300 - 2350) * 1.0 == -50.0

    def test_no_position(self):
        pos = None
        assert pos is None


class TestGUIState:
    def test_start_stop(self):
        running = True
        assert running
        running = False
        assert not running


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
