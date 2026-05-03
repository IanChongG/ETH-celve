"""REST routes for backtest execution and results."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from web.services.backtest_service import BacktestService
from web.services.trade_store import TradeStore

router = APIRouter(tags=["backtest"])
_backtest_svc = BacktestService()
_trade_store = TradeStore()


class IndicatorConfig(BaseModel):
    supertrend: dict = {"atr_period": 8, "atr_multiplier": 4.0}
    dema_short: dict = {"length": 144}
    dema_long: dict = {"length": 169}
    model_config = {"extra": "forbid"}


class RiskConfig(BaseModel):
    min_stop_distance_pct: float = 0.0032
    vol_multiplier: float = 0.75
    candle_strength: float = 0.60
    model_config = {"extra": "forbid"}


class BacktestConfig(BaseModel):
    indicators: IndicatorConfig = IndicatorConfig()
    risk: RiskConfig = RiskConfig()
    model_config = {"extra": "forbid"}


class BacktestRequest(BaseModel):
    config: BacktestConfig
    capital_pct: float = 5.0
    leverage: int = 100
    initial_capital: float = 5000.0
    slippage_pct: float = 0.0003


@router.post("/backtest/run")
async def run_backtest(req: BacktestRequest):
    run_id = _backtest_svc.start(
        req.config.model_dump(),
        req.capital_pct,
        req.leverage,
        req.initial_capital,
        req.slippage_pct,
    )
    return {"run_id": run_id}


@router.get("/backtest/status/{run_id}")
async def get_status(run_id: str):
    status = _backtest_svc.get_status(run_id)
    if status.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="run_id not found")
    return status


@router.get("/backtest/list")
async def list_backtests():
    return {"runs": _trade_store.list_backtests(limit=20)}


@router.get("/backtest/trades/{run_id}")
async def get_trades(run_id: str):
    return {"trades": _trade_store.get_trades(run_id)}
