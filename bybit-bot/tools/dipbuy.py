#!/usr/bin/env python3
"""Покупка сильно упавших монет «в запас»: что показывает история.

Идея, которую проверяем: купить монету, упавшую на 50%+ от 90-дневного
максимума, и держать месяцами. Сравниваем с покупкой в СЛУЧАЙНЫЙ день той же
монеты — иначе любой рост рынка выдавался бы за заслугу «покупки на низах».

Честные оговорки, они напечатаны и в отчёте:
- ВЫЖИВШИЕ: в списке только монеты, которые торгуются сейчас. Умершие проекты
  (а именно они чаще всего «падали на 50%+» и не возвращались) в данных нет,
  поэтому результат ЗАВЫШЕН. Реальный итог такой покупки хуже, чем в отчёте.
- Один рынок: монеты ходят вместе, 30 монет это не 30 независимых проверок.
- Комиссии спота и фандинг не учтены (они малы рядом с размахом движений).

Запуск:  ./.venv/bin/python3 tools/dipbuy.py [падение_% по умолчанию 50]
"""
from __future__ import annotations

import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "AVAXUSDT",
    "LINKUSDT", "ADAUSDT", "DOTUSDT", "LTCUSDT", "BNBUSDT", "TRXUSDT",
    "ATOMUSDT", "NEARUSDT", "APTUSDT", "ARBUSDT", "OPUSDT", "INJUSDT",
    "SUIUSDT", "UNIUSDT", "AAVEUSDT", "FILUSDT", "ETCUSDT", "BCHUSDT",
    "XLMUSDT", "HBARUSDT", "TONUSDT", "SEIUSDT", "TIAUSDT", "RUNEUSDT",
]
WINDOW = 90                 # от максимума за сколько дней считаем падение
HOLDS = (14, 30, 90, 180, 365)      # сколько дней держим
COOLDOWN = 30               # после входа по монете новый не берём столько дней


def drop_from_high(closes: list[float], i: int, window: int = WINDOW) -> float:
    """Падение закрытия i-го дня от максимума закрытий за предыдущие window дней."""
    lo = max(0, i - window)
    peak = max(closes[lo:i]) if i > lo else closes[i]
    return 1 - closes[i] / peak if peak > 0 else 0.0


def entries(closes: list[float], drop: float, window: int = WINDOW,
            cooldown: int = COOLDOWN) -> list[int]:
    """Индексы дней входа: падение >= drop, не чаще раза в cooldown дней."""
    out: list[int] = []
    last = -10**9
    for i in range(window, len(closes)):
        if i - last < cooldown:
            continue
        if drop_from_high(closes, i, window) >= drop:
            out.append(i)
            last = i
    return out


def forward_returns(closes: list[float], idx: list[int], hold: int) -> list[float]:
    """Доходность за hold дней от каждого дня входа; без данных «в будущее» дни пропускаем."""
    return [closes[i + hold] / closes[i] - 1 for i in idx if i + hold < len(closes)]


def baseline_returns(closes: list[float], hold: int, step: int = 7) -> list[float]:
    """Доходность покупки в «случайный» день (каждую неделю) — планка для сравнения."""
    return [closes[i + hold] / closes[i] - 1
            for i in range(WINDOW, len(closes) - hold, step)]


def summary(rets: list[float]) -> str:
    if not rets:
        return "нет данных"
    pos = sum(1 for r in rets if r > 0) / len(rets)
    return (f"n={len(rets):3d} | среднее {st.mean(rets) * 100:+6.0f}% | "
            f"медиана {st.median(rets) * 100:+6.0f}% | в плюсе {pos * 100:3.0f}% | "
            f"худшая {min(rets) * 100:+5.0f}%")


def main() -> int:
    from tools.backtest import fetch_klines

    drop = (float(sys.argv[1]) if len(sys.argv) > 1 else 50.0) / 100
    print(f"Покупка после падения >= {drop * 100:.0f}% от {WINDOW}-дневного максимума, "
          "дневные свечи, вся история.\n"
          "ОГОВОРКА: только выжившие монеты — результат ЗАВЫШЕН (мёртвые проекты "
          "в данных отсутствуют).\n")

    series: dict[str, list[float]] = {}
    for sym in SYMBOLS:
        try:
            rows = fetch_klines(sym, "D", 3000, testnet=False)
        except Exception as exc:  # noqa: BLE001
            print(f"{sym}: история недоступна ({exc})")
            continue
        if len(rows) > WINDOW + 200:
            series[sym] = [float(r[4]) for r in rows]

    for hold in HOLDS:
        dip, base = [], []
        for closes in series.values():
            dip += forward_returns(closes, entries(closes, drop), hold)
            base += baseline_returns(closes, hold)
        print(f"Держим {hold:3d} дн.")
        print(f"   после падения : {summary(dip)}")
        print(f"   случайный день: {summary(base)}\n")

    print("Сейчас сильнее всего упали от 90-дневного максимума:")
    now = sorted(((drop_from_high(c, len(c) - 1), s) for s, c in series.items()),
                 reverse=True)
    for d, s in now[:10]:
        print(f"   {s:10s} -{d * 100:3.0f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
