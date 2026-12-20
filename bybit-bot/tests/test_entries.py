import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.entries import age_minutes, parse_channel, sizes_from_config  # noqa: E402


def test_parse_channel_with_exits():
    assert parse_channel("40769.5..64572.5 (выход 40769.5/62180)") == (
        40769.5, 64572.5, 40769.5, 62180.0)


def test_parse_small_prices():
    lo, hi, el, eh = parse_channel("0.04153..0.0608 (выход 0.04153/0.0608)")
    assert (lo, hi) == (0.04153, 0.0608)


def test_age_of_old_row_is_large():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    old = (now - timedelta(hours=5)).isoformat(timespec="seconds")
    assert round(age_minutes(old, now)) == 300


def test_sizes_use_overrides_and_base():
    cfg = {"symbols": ["BTCUSDT", "SOLUSDT"],
           "strategy": {"trend": {"order_notional_usdt": 20,
                                  "notional_overrides": {"BTCUSDT": 60},
                                  "disaster_stop_pct": 15}},
           "risk": {"max_position_usdt": 160}}
    syms, size, stop, limit = sizes_from_config(cfg)
    assert size == {"BTCUSDT": 60.0, "SOLUSDT": 20.0}
    assert stop == 0.15 and limit == 160.0
