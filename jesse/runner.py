"""Jesse strategy runner for the Jarvis lab (ADR-379).

Runs inside ``jarvis-jesse-sandbox`` with no network. The strategy repos and
the market data are mounted read-only; only ``/out`` is writable. One call =
one strategy on one timeframe over a list of coins. The closed trades are
written in Freqtrade's result layout (a zip holding ``{"strategy": {name:
{"trades": [...]}}}``) so the Jarvis evaluation code reads them unchanged.

Usage: runner.py <strategy dir or file> <class> <timeframe> <start> <end>
                 <coins comma separated> <out dir>
"""

from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import sys
import time
import traceback
import zipfile

import numpy as np
import pandas as pd

MINUTES = {"15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "1D": 1440}
WARMUP = 240  # candles of the route timeframe loaded before the start
EXCHANGE = "Binance Perpetual Futures"  # allows shorts, like the desk's CFDs
CONFIG = {
    "starting_balance": 10_000,
    "fee": 0.0015,  # per side: the CFD cost used since ADR-347
    "type": "futures",
    "futures_leverage": 5,  # sizing above 1x; result per position is unchanged
    "futures_leverage_mode": "cross",
    "exchange": EXCHANGE,
    "warm_up_candles": WARMUP,
}


def _install(source: str, cls: str) -> type:
    root = "/work/pkgs/strategies"
    os.makedirs(root, exist_ok=True)
    open(os.path.join(root, "__init__.py"), "a").close()
    target = os.path.join(root, cls)
    if os.path.isdir(source):
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        os.makedirs(target, exist_ok=True)
        shutil.copyfile(source, os.path.join(target, "__init__.py"))
    # Shared helper packages next to the strategy (ysdede's custom_indicators).
    repo = source
    while repo not in ("/repos", "/") and os.path.dirname(repo) != "/repos":
        repo = os.path.dirname(repo)
    for helper in ("custom_indicators", "jesse_indicators", "utils"):
        path = os.path.join(repo, helper)
        if not os.path.isdir(path) and helper == "custom_indicators":
            # ysdede's shared indicators live in their own repo (pinned).
            path = "/repos/ysdede_custom_indicators"
        if os.path.isdir(path) and not os.path.exists(f"/work/pkgs/{helper}"):
            shutil.copytree(path, f"/work/pkgs/{helper}")
    # Jesse 3 removed ``jesse.services.selectors``; the old strategies only
    # count the routes with it. A one-line alias, no logic changed.
    import types

    from jesse.routes import router

    shim = types.ModuleType("jesse.services.selectors")
    shim.get_all_trading_routes = lambda: router.routes
    sys.modules["jesse.services.selectors"] = shim
    os.makedirs("/work/run", exist_ok=True)
    os.chdir("/work/run")  # never a "Jesse project": no database is opened
    sys.path.insert(0, "/work/pkgs")
    module = importlib.import_module(f"strategies.{cls}")
    strategy = getattr(module, cls)
    # Jesse 3 removed the old alias ``self.capital`` (same value as
    # ``self.balance``); restore it as a pure rename, like the Freqtrade
    # lab's compatibility shims. The strategy's logic is untouched.
    if "capital" not in vars(strategy):
        strategy.capital = property(lambda self: self.balance)
    return strategy


def _candles(coin: str, start: str, end: str, warm_minutes: int):
    df = pd.read_feather(f"{os.environ.get('JESSE_DATA', '/data')}/{coin}_USDT-1m.feather")
    ts = pd.to_datetime(df["date"], utc=True)
    begin = pd.Timestamp(start, tz="UTC")
    stop = pd.Timestamp(end, tz="UTC")
    # Coins listed after ``start`` (SOL, DOT...) begin once the warmup fits.
    first = ts.min().floor("min")
    begin = max(begin, first + pd.Timedelta(minutes=warm_minutes))
    lead = begin - pd.Timedelta(minutes=warm_minutes)
    ms = ts.astype("datetime64[ns, UTC]").astype("int64") // 10**6
    arr = np.column_stack(
        [ms, df["open"], df["close"], df["high"], df["low"], df["volume"]]
    ).astype(float)
    warm = arr[((ts >= lead) & (ts < begin)).to_numpy()]
    main = arr[((ts >= begin) & (ts < stop)).to_numpy()]
    return warm, main


def _worst(main: np.ndarray, t: dict) -> float:
    """Price that gives the worst floating loss, as Freqtrade's min_rate."""
    entry = float(t["entry_price"])
    window = main[(main[:, 0] >= t["opened_at"]) & (main[:, 0] <= t["closed_at"])]
    if not len(window):
        return entry
    if t["type"] == "long":
        return float(min(entry, window[:, 4].min()))
    high = float(max(entry, window[:, 3].max()))
    return entry * (1 - (high - entry) / entry)  # mirrored for shorts


def main() -> None:
    source, cls, tf, start, end, coins, out = sys.argv[1:8]
    os.makedirs(out, exist_ok=True)
    status = {"strategy": cls, "timeframe": tf, "start": start, "end": end, "coins": {}}
    trades = []
    started = time.time()
    try:
        strategy = _install(source, cls)
    except Exception:
        status["erro"] = "não carregou: " + traceback.format_exc()[-600:]
        coins = ""
    from jesse.research import backtest

    for coin in [c for c in coins.split(",") if c]:
        try:
            warm, main_ = _candles(coin, start, end, WARMUP * MINUTES[tf])
            key = f"{EXCHANGE}-{coin}-USDT"
            route = {"exchange": EXCHANGE, "strategy": strategy, "symbol": f"{coin}-USDT", "timeframe": tf}
            extra: list = []
            for _ in range(4):
                try:
                    result = backtest(
                        CONFIG,
                        [route],
                        extra,
                        {key: {"exchange": EXCHANGE, "symbol": f"{coin}-USDT", "candles": main_}},
                        warmup_candles={key: {"exchange": EXCHANGE, "symbol": f"{coin}-USDT", "candles": warm}},
                        fast_mode=True,
                    )
                    break
                except Exception as exc:  # a strategy reading another timeframe
                    found = re.search(r"timeframe='(\w+)'", str(exc))
                    if type(exc).__name__ != "RouteNotFound" or not found:
                        raise
                    extra.append({"exchange": EXCHANGE, "symbol": f"{coin}-USDT", "timeframe": found.group(1)})
            n = 0
            for t in result.get("trades") or []:
                entry = float(t["entry_price"])
                qty = float(t["qty"])
                if entry <= 0 or qty <= 0:
                    continue
                trades.append(
                    {
                        "pair": f"{coin}/USDT",
                        "is_short": t["type"] == "short",
                        "open_timestamp": int(t["opened_at"]),
                        "close_timestamp": int(t["closed_at"]),
                        "open_rate": entry,
                        "close_rate": float(t["exit_price"]),
                        "min_rate": _worst(main_, t),
                        "profit_ratio": float(t["PNL"]) / (entry * qty),
                        "is_open": False,
                    }
                )
                n += 1
            status["coins"][coin] = {"ok": True, "trades": n}
        except Exception:
            status["coins"][coin] = {"ok": False, "erro": traceback.format_exc()[-500:]}
    status["seconds"] = round(time.time() - started)
    trades.sort(key=lambda t: t["open_timestamp"])
    payload = {"strategy": {cls: {"timeframe": tf, "trades": trades}}}
    with zipfile.ZipFile(os.path.join(out, "result.zip"), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("result.json", json.dumps(payload))
    with open(os.path.join(out, "status.json"), "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
