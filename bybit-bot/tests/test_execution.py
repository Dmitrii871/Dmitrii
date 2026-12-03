"""Что именно уходит на биржу.

Самый ценный тест проекта: он ловит неверные параметры ордера до того,
как они станут деньгами. Настоящая сеть не нужна — подставляем заглушку
вместо HTTP-клиента и смотрим на итоговый запрос.
"""
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.exchange import Exchange
from bot.models import Action, Instrument, Position

INST = Instrument("ETHUSDT", tick_size=Decimal("0.01"), qty_step=Decimal("0.01"),
                  min_qty=Decimal("0.01"), min_notional=Decimal("5"))


class FakeHTTP:
    """Заглушка биржи: запоминает запросы, отвечает успехом."""

    def __init__(self, position=None):
        self.orders: list[dict] = []
        self.cancelled = 0
        self._position = position or {"size": "0", "side": "", "avgPrice": "0",
                                      "unrealisedPnl": "0", "markPrice": "2463",
                                      "positionIdx": 0}

    def place_order(self, **kw):
        self.orders.append(kw)
        return {"retCode": 0, "retMsg": "OK", "result": {"orderId": f"id{len(self.orders)}"}}

    def cancel_all_orders(self, **kw):
        self.cancelled += 1
        return {"retCode": 0, "result": {}}

    def get_positions(self, **kw):
        return {"retCode": 0, "result": {"list": [self._position]}}

    def get_tickers(self, **kw):
        return {"retCode": 0, "result": {"list": [
            {"bid1Price": "2463.28", "ask1Price": "2463.30", "lastPrice": "2463.29"}]}}


def make(position=None) -> tuple[Exchange, FakeHTTP]:
    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet, ex.dry_run = "ETHUSDT", "linear", True, False
    ex._instrument = INST
    http = FakeHTTP(position)
    ex.http = http
    return ex, http


# ------------------------------------------------------------- рыночный вход
def test_market_order_params():
    ex, http = make()
    ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.02"),
                      take_profit=Decimal("2478.253"), stop_loss=Decimal("2453.117")))
    o = http.orders[0]
    assert o["orderType"] == "Market"
    assert o["side"] == "Buy"
    assert o["qty"] == "0.02"
    assert "price" not in o, "у рыночного ордера не должно быть цены"
    assert "timeInForce" not in o
    assert o["reduceOnly"] is False
    # TP/SL обязаны лежать на сетке тиков, иначе биржа отклонит ордер
    assert o["takeProfit"] == "2478.25"
    assert o["stopLoss"] == "2453.12"
    assert o["orderLinkId"].startswith("bot-")


def test_limit_post_only_params():
    ex, http = make()
    ex.execute(Action(kind="limit", side="Buy", qty=Decimal("0.02"),
                      price=Decimal("2463.284"), post_only=True))
    o = http.orders[0]
    assert o["orderType"] == "Limit"
    assert o["timeInForce"] == "PostOnly", "без PostOnly вход платит комиссию тейкера"
    assert o["price"] == "2463.28"


def test_limit_without_post_only_uses_gtc():
    ex, http = make()
    ex.execute(Action(kind="limit", side="Sell", qty=Decimal("0.02"),
                      price=Decimal("2463.30"), post_only=False))
    assert http.orders[0]["timeInForce"] == "GTC"


# ------------------------------------------------------------- округления
def test_qty_rounded_down_never_up():
    """Округление вверх = ордер больше, чем позволяет депозит."""
    ex, http = make()
    ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.02999")))
    assert http.orders[0]["qty"] == "0.02"


def test_order_below_min_qty_is_not_sent():
    ex, http = make()
    ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.004")))
    assert http.orders == [], "ордер ниже минимального лота не должен уходить"


def test_order_below_min_notional_is_not_sent():
    ex, http = make()
    ex._instrument = Instrument("ETHUSDT", Decimal("0.01"), Decimal("0.01"),
                                Decimal("0.01"), min_notional=Decimal("100"))
    ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.02")))   # ~49 USDT
    assert http.orders == [], "ордер ниже минимальной суммы не должен уходить"


# ------------------------------------------------------------- выход из позиции
def test_close_sends_opposite_side_reduce_only():
    ex, http = make({"size": "0.02", "side": "Buy", "avgPrice": "2478",
                     "unrealisedPnl": "-0.3", "markPrice": "2463", "positionIdx": 0})
    ex.execute(Action(kind="close", reason="разворот"))
    o = http.orders[0]
    assert o["side"] == "Sell", "закрытие лонга — это продажа"
    assert o["reduceOnly"] is True
    assert o["qty"] == "0.02"
    assert o["orderType"] == "Market"


def test_dust_position_can_still_be_closed():
    """Остаток меньше минимального лота обязан закрываться, иначе выйти нельзя."""
    ex, http = make({"size": "0.005", "side": "Buy", "avgPrice": "2478",
                     "unrealisedPnl": "0", "markPrice": "2463", "positionIdx": 0})
    ex.execute(Action(kind="close", reason="закрытие остатка"))
    assert len(http.orders) == 1, "закрытие остатка не должно блокироваться фильтрами входа"
    assert http.orders[0]["reduceOnly"] is True
    assert Decimal(http.orders[0]["qty"]) > 0, "количество не должно округлиться в ноль"


def test_close_of_flat_position_sends_nothing():
    ex, http = make()
    ex.execute(Action(kind="close", reason="нечего закрывать"))
    assert http.orders == []


# ------------------------------------------------------------- прочее
def test_cancel_all_goes_through():
    ex, http = make()
    ex.execute(Action(kind="cancel_all", reason="перестановка"))
    assert http.cancelled == 1


def test_each_order_gets_unique_link_id():
    """Одинаковый orderLinkId у разных ордеров = второй будет отвергнут как дубль."""
    ex, http = make()
    for _ in range(5):
        ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.02")))
    ids = [o["orderLinkId"] for o in http.orders]
    assert len(set(ids)) == 5
    assert all(len(i) <= 36 for i in ids), "orderLinkId длиннее 36 символов Bybit не примет"


def test_dry_run_sends_nothing():
    ex, http = make()
    ex.dry_run = True
    ex.execute(Action(kind="market", side="Buy", qty=Decimal("0.02")))
    assert http.orders == [], "в режиме dry_run ордера не должны уходить на биржу"


def test_post_only_rejection_is_not_an_error():
    """PostOnly, ставший бы тейкером, биржа отклоняет — это нормальный исход."""
    ex, http = make()

    def reject(**kw):
        raise RuntimeError("Order would immediately match and take (retCode=30208)")

    http.place_order = reject
    ex.execute(Action(kind="limit", side="Buy", qty=Decimal("0.02"),
                      price=Decimal("2463.28"), post_only=True))   # не должно бросить


def test_empty_exchange_response_gives_clear_error():
    """Биржа при перегрузе отдаёт retCode 0 с пустым списком.

    Раньше это давало 'list index out of range' — сообщение, по которому
    невозможно понять причину. Так падали последние символы в списке.
    """
    from bot.exchange import StaleDataError, first_or_fail
    try:
        first_or_fail({"list": []}, "котировки", "AVAXUSDT")
    except StaleDataError as exc:
        assert "AVAXUSDT" in str(exc) and "лимит запросов" in str(exc)
    else:
        raise AssertionError("пустой ответ обязан давать понятную ошибку")


def test_missing_list_key_also_handled():
    from bot.exchange import StaleDataError, first_or_fail
    try:
        first_or_fail({}, "баланс", "ETHUSDT")
    except StaleDataError:
        pass
    else:
        raise AssertionError("отсутствие ключа list тоже должно отлавливаться")


def test_first_element_returned_when_present():
    from bot.exchange import first_or_fail
    assert first_or_fail({"list": [{"a": 1}, {"a": 2}]}, "x", "Y") == {"a": 1}


def test_public_calls_use_mainnet_client_on_testnet():
    """Рыночные данные должны идти с основной сети даже при testnet.

    На testnet у менее популярных пар котировок нет вовсе, а где есть —
    цены синтетические, и проверка стратегии на них ничего не значит.
    """
    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet, ex.dry_run = "ETHUSDT", "linear", True, True
    calls = []

    class Client:
        def __init__(self, tag):
            self.tag = tag

        def get_tickers(self, **kw):
            calls.append(self.tag)
            return {"retCode": 0, "result": {"list": [{"lastPrice": "2463"}]}}

    ex.http = Client("testnet")
    ex.public = Client("mainnet")
    ex.market_price()
    assert calls == ["mainnet"], "котировки обязаны идти с основной сети"


def test_public_client_absent_falls_back_to_main_client():
    """На mainnet отдельный публичный клиент не нужен и не создаётся."""
    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet = "ETHUSDT", "linear", False
    ex.public = None
    calls = []

    class Client:
        def get_tickers(self, **kw):
            calls.append("main")
            return {"retCode": 0, "result": {"list": [{"lastPrice": "2463"}]}}

    ex.http = Client()
    ex.market_price()
    assert calls == ["main"]


def test_http_client_restored_after_public_call():
    """Подмена клиента не должна протечь на приватные вызовы."""
    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet = "ETHUSDT", "linear", True

    class Client:
        def __init__(self, tag):
            self.tag = tag

        def get_tickers(self, **kw):
            return {"retCode": 0, "result": {"list": [{"lastPrice": "1"}]}}

    priv, pub = Client("priv"), Client("pub")
    ex.http, ex.public = priv, pub
    ex.market_price()
    assert ex.http is priv, "после публичного вызова клиент обязан вернуться"


def test_every_market_data_call_uses_mainnet_client():
    """Не только котировки, а ВСЕ рыночные запросы.

    Проверка по одному get_tickers пропустила реальную ошибку: котировки
    ходили на основную сеть, а get_kline остался на testnet. У AVAXUSDT
    и LTCUSDT свечей на testnet нет — бот падал на пустом списке; у пар,
    где они есть, стратегия считала сигналы по синтетическим ценам.
    Поэтому тест смотрит на весь набор вызовов, а не на один.
    """
    import time as _t

    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet, ex.dry_run = "AVAXUSDT", "linear", True, True
    calls: list[tuple[str, str]] = []
    now_ms = int(_t.time() * 1000)

    class Client:
        def __init__(self, tag):
            self.tag = tag

        def get_tickers(self, **kw):
            calls.append((self.tag, "get_tickers"))
            return {"retCode": 0, "result": {"list": [
                {"lastPrice": "20", "bid1Price": "19.99", "ask1Price": "20.01"}]}}

        def get_kline(self, **kw):
            calls.append((self.tag, "get_kline"))
            # от новых к старым, последняя ещё не закрыта
            rows = [[str(now_ms - i * 180_000), "20", "21", "19", "20", "1", "1"]
                    for i in range(5)]
            return {"retCode": 0, "result": {"list": rows}}

    ex.http = Client("testnet")
    ex.public = Client("mainnet")
    md = ex.market_data("3", bars=5)

    assert calls, "market_data обязана обратиться к бирже"
    wrong = [c for c in calls if c[0] != "mainnet"]
    assert not wrong, f"эти запросы ушли на testnet: {wrong}"
    assert {c[1] for c in calls} == {"get_tickers", "get_kline"}
    assert len(md.closes) == 4, "последняя (незакрытая) свеча отбрасывается"


def test_private_calls_never_routed_to_public_client():
    """Приватные методы обязаны уходить туда, куда указано в конфиге."""
    ex = Exchange.__new__(Exchange)
    ex.symbol, ex.category, ex.testnet = "ETHUSDT", "linear", True
    seen = []

    class Client:
        def __init__(self, tag):
            self.tag = tag

        def get_wallet_balance(self, **kw):
            seen.append(self.tag)
            return {"retCode": 0, "result": {"list": [{"coin": [
                {"coin": "USDT", "walletBalance": "500", "availableToWithdraw": "500"}]}]}}

    ex.http, ex.public, ex.public_only = Client("testnet"), Client("mainnet"), False
    ex.account()
    assert seen == ["testnet"], "баланс не должен браться с чужой сети"


def test_second_instance_refused(tmp_path):
    """Два бота на один счёт — перемешанный журнал и риск по половине позиций."""
    import subprocess
    from bot.lockfile import single_instance

    root = Path(__file__).resolve().parents[1]
    lock = tmp_path / "bot.lock"
    child = tmp_path / "child.py"
    child.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(root)!r})\n"
        "from bot.lockfile import single_instance, AlreadyRunning\n"
        "try:\n"
        f"    single_instance({str(lock)!r}).__enter__()\n"
        "    sys.exit(0)\n"
        "except AlreadyRunning:\n"
        "    sys.exit(7)\n",
        encoding="utf-8",
    )

    with single_instance(str(lock)):
        code = subprocess.run([sys.executable, str(child)]).returncode
    assert code == 7, "второй экземпляр обязан получить отказ"

    # После выхода из блокировки запуск снова разрешён
    with single_instance(str(lock)):
        pass


# ------------------------------------------------ отказ биржи не маскируется
ECHO = ("\nRequest → POST https://api.bybit.com/v5/order/create: "
        "{'symbol': 'ETHUSDT', 'orderLinkId': 'bot-abc', 'path': '/v5/position/x'}")


def test_real_rejection_is_not_reported_as_duplicate():
    """pybit дописывает к любой ошибке эхо запроса с orderLinkId — это не дубликат."""
    import pytest
    ex, http = make()

    def reject(**kw):
        raise RuntimeError("Permission denied (ErrCode: 10005)" + ECHO)

    http.place_order = reject
    with pytest.raises(RuntimeError):
        ex.execute(Action(kind="market", side="Sell", qty=Decimal("0.02")))


def test_genuine_duplicate_is_still_recognised():
    ex, http = make()

    def dup(**kw):
        raise RuntimeError("OrderLinkedID is duplicate (ErrCode: 110072)" + ECHO)

    http.place_order = dup
    ex.execute(Action(kind="market", side="Sell", qty=Decimal("0.02")))  # не бросает


def test_leverage_error_text_ignores_request_echo(caplog):
    """Путь /v5/position/ из эха не должен превращать любую ошибку в «есть позиция»."""
    import logging
    ex, http = make()

    def fail(method, **kw):
        raise RuntimeError("Permission denied (ErrCode: 10005)" + ECHO)

    ex._call = fail
    with caplog.at_level(logging.WARNING):
        ex.set_leverage(1)
    text = caplog.text
    assert "есть открытая позиция" not in text
    assert "10005" in text


def test_probe_detects_read_only_key():
    import pytest
    ex, _ = make()

    def denied(method, **kw):
        raise RuntimeError("Permission denied, please check your API key permissions. "
                           "(ErrCode: 10005)" + ECHO)

    ex._call = denied
    with pytest.raises(RuntimeError, match="нет права торговать"):
        ex.probe_trade_permission(1)


def test_probe_accepts_not_modified_as_write_access():
    ex, _ = make()

    def same(method, **kw):
        raise RuntimeError("leverage not modified (ErrCode: 110043)" + ECHO)

    ex._call = same
    assert ex.probe_trade_permission(1) == "запись разрешена"
