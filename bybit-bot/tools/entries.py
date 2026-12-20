#!/usr/bin/env python3
"""Где ждём входы и сколько это принесёт.

Читает журналы бота и config.yaml, ничего не отправляет на биржу.
По каждой монете: позиция, цена входа в шорт и в лонг, сколько процентов
осталось, размер позиции и доход (или убыток) при разных движениях после входа.

Предупреждает, если журнал устарел: тогда бот не работает и цифры чужие.

Запуск:  ./.venv/bin/python3 tools/entries.py
"""
from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STALE_MINUTES = 15
MOVES = (10, 20, 30)          # дальнейшее движение после входа, %

_CHANNEL = re.compile(
    r"\s*([\d.e+-]+)\.\.([\d.e+-]+)\s*\(выход\s*([\d.e+-]+)/([\d.e+-]+)\)")


def parse_channel(text: str) -> tuple[float, float, float, float]:
    """«lo..hi (выход ex_lo/ex_hi)» -> (lo, hi, ex_lo, ex_hi)."""
    m = _CHANNEL.match(text)
    if not m:
        raise ValueError(f"не разобрал канал: {text!r}")
    lo, hi, ex_lo, ex_hi = (float(x) for x in m.groups())
    return lo, hi, ex_lo, ex_hi


def age_minutes(ts: str, now: datetime | None = None) -> float:
    """Возраст записи журнала в минутах (ts — ISO, UTC)."""
    t = datetime.fromisoformat(ts)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - t).total_seconds() / 60


def sizes_from_config(cfg: dict) -> tuple[list[str], dict[str, float], float, float]:
    trend = cfg["strategy"]["trend"]
    base = float(trend["order_notional_usdt"])
    over = {k: float(v) for k, v in (trend.get("notional_overrides") or {}).items()}
    stop = float(trend.get("disaster_stop_pct", 15)) / 100
    limit = float(cfg["risk"]["max_position_usdt"])
    return list(cfg["symbols"]), {s: over.get(s, base) for s in cfg["symbols"]}, stop, limit


def main() -> int:
    import yaml

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    symbols, size, stop, limit = sizes_from_config(cfg)
    print(f"Лимит всех позиций {limit:g} USDT. Аварийный стоп {stop * 100:.0f}% от входа.\n")

    stale = False
    for sym in symbols:
        path = ROOT / f"{sym}_journal.csv"
        try:
            row = list(csv.DictReader(open(path, encoding="utf-8")))[-1]
        except Exception as exc:  # noqa: BLE001
            print(f"{sym}: журнал не прочитан ({exc})\n")
            continue
        price = float(row["price"])
        lo, hi, ex_lo, ex_hi = parse_channel(row["канал"])
        pos = row.get("позиция", "")
        age = age_minutes(row["ts"])
        if age > STALE_MINUTES:
            stale = True
        n = size[sym]
        print(f"{sym}: цена {price:g} | позиция: {pos or 'нет'} | размер входа ~{n:g} USDT"
              + (f" | ДАННЫЕ ИЗ ПРОШЛОГО ({age / 60:.1f} ч назад)" if age > STALE_MINUTES else ""))
        if pos == "Sell":
            print(f"   шорт закроется выше {ex_hi:g} (+{(ex_hi - price) / price * 100:.1f}% от цены)")
        elif pos == "Buy":
            print(f"   лонг закроется ниже {ex_lo:g} ({(ex_lo - price) / price * 100:.1f}% от цены)")
        else:
            print(f"   ШОРТ при пробое ниже {lo:g}  (ещё -{(price - lo) / price * 100:.1f}%)")
            print(f"   ЛОНГ  при пробое выше {hi:g}  (ещё +{(hi - price) / price * 100:.1f}%)")
            gains = ", ".join(f"{m}% = +{n * m / 100:.1f} $" for m in MOVES)
            print(f"   доход, если после входа цена пойдёт дальше в нашу сторону: {gains}")
            print(f"   убыток, если развернётся до аварийного стопа: -{n * stop:.1f} $")
        print()

    if stale:
        print("ВНИМАНИЕ: журнал устарел — бот, похоже, не работает. "
              "Выполните ./status.sh и ./autostart.sh.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
