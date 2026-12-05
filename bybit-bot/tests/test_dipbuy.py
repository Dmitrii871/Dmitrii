"""tools/dipbuy.py: чистая логика поиска входов после падения (без сети)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.dipbuy import baseline_returns, drop_from_high, entries, forward_returns  # noqa: E402


def series_with_crash():
    # 100 дней у 100, обвал до 40 (-60%), потом возврат к 80
    return [100.0] * 100 + [40.0] * 5 + [60.0] * 50 + [80.0] * 400


def test_drop_measured_from_recent_peak():
    c = series_with_crash()
    assert round(drop_from_high(c, 100), 2) == 0.60
    assert drop_from_high(c, 50) == 0.0


def test_entry_taken_once_per_cooldown():
    c = series_with_crash()
    idx = entries(c, 0.5)
    assert idx and idx[0] == 100
    assert all(b - a >= 90 for a, b in zip(idx, idx[1:]))


def test_forward_return_from_entry():
    c = series_with_crash()
    r = forward_returns(c, [100], 90)
    assert r == [80.0 / 40.0 - 1]


def test_no_return_when_future_missing():
    c = [100.0] * 150 + [30.0]
    idx = entries(c, 0.5)
    assert idx == [150]
    assert forward_returns(c, idx, 90) == []


def test_baseline_uses_all_days_not_only_dips():
    c = series_with_crash()
    assert len(baseline_returns(c, 90)) > 10
