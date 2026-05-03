"""Threaded optimizer runner wrapping optimize_strategy.py."""

import threading
import uuid
import sys
import os

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


class OptimizeService:
    def __init__(self):
        self._runs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, stages=None):
        run_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._runs[run_id] = {
                "status": "running",
                "stage": "1/3",
                "progress": 0,
                "current_best": None,
                "results": [],
                "error": None,
            }
        thread = threading.Thread(
            target=self._run, args=(run_id, stages or [1, 2, 3]), daemon=True
        )
        thread.start()
        return run_id

    def get_status(self, run_id):
        with self._lock:
            return self._runs.get(
                run_id, {"status": "not_found", "error": "Unknown run_id"}
            )

    def _run(self, run_id, stages):
        try:
            from optimize_strategy import make_config
            from backtest import fetch_or_load_candles, run_backtest

            df = fetch_or_load_candles(365)
            best_score, best_params = -999, None
            all_results = []

            if 1 in stages:
                with self._lock:
                    self._runs[run_id]["stage"] = "1/3: Supertrend"
                configs = [
                    {"atr_period": p, "atr_multiplier": m}
                    for p in [8, 10, 12]
                    for m in [3.0, 4.0, 5.0]
                ]
                for i, sc in enumerate(configs):
                    cfg = make_config(
                        sc["atr_period"],
                        sc["atr_multiplier"],
                        144,
                        169,
                        0.0032,
                        0.75,
                        0.60,
                    )
                    result = run_backtest(df, cfg, silent=True)
                    s = result["stats"]
                    score = (
                        s["total_return"] * 0.5
                        - abs(s["max_drawdown"]) * 0.3
                        + s["sharpe"] * 2
                    )
                    all_results.append({"params": sc, "score": score, "stats": s})
                    if score > best_score:
                        best_score, best_params = score, sc
                    with self._lock:
                        self._runs[run_id]["progress"] = int(
                            (i + 1) / max(len(configs), 1) * 33
                        )

            if 2 in stages and best_params:
                with self._lock:
                    self._runs[run_id]["stage"] = "2/3: DEMA"
                configs = [
                    {"dema_short": s, "dema_long": ln}
                    for s in [144, 169]
                    for ln in [169, 200]
                    if s < ln
                ]
                for i, dc in enumerate(configs):
                    cfg = make_config(
                        best_params["atr_period"],
                        best_params["atr_multiplier"],
                        dc["dema_short"],
                        dc["dema_long"],
                        0.0032,
                        0.75,
                        0.60,
                    )
                    cfg["indicators"]["dema_short"] = {"length": dc["dema_short"]}
                    cfg["indicators"]["dema_long"] = {"length": dc["dema_long"]}
                    result = run_backtest(df, cfg, silent=True)
                    s = result["stats"]
                    score = (
                        s["total_return"] * 0.5
                        - abs(s["max_drawdown"]) * 0.3
                        + s["sharpe"] * 2
                    )
                    all_results.append(
                        {"params": {**best_params, **dc}, "score": score, "stats": s}
                    )
                    if score > best_score:
                        best_score, best_params = score, {**best_params, **dc}
                    with self._lock:
                        self._runs[run_id]["progress"] = 33 + int(
                            (i + 1) / max(len(configs), 1) * 33
                        )

            all_results.sort(key=lambda x: x["score"], reverse=True)
            with self._lock:
                self._runs[run_id] = {
                    "status": "done",
                    "progress": 100,
                    "stage": "complete",
                    "current_best": best_params,
                    "best_score": best_score,
                    "results": all_results[:20],
                    "error": None,
                }
        except Exception as e:
            with self._lock:
                self._runs[run_id] = {"status": "error", "progress": 0, "error": str(e)}
