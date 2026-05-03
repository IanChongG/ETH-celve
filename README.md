# ETH Trading Bot

A real-time cryptocurrency trading system with web dashboard, backtesting engine, and strategy optimizer. Built for ETH perpetual contracts on OKX.

## Features

- **Web Dashboard** — Real-time K-line charts, position tracking, and trade logs via WebSocket
- **Backtesting Engine** — Historical simulation with progress tracking, equity curve, and trade list
- **Strategy Optimizer** — 3-stage grid search over SuperTrend ATR, DEMA lengths, and scoring
- **Live Bot Runner** — Event-driven execution with limit-first entries, stop-loss, and cooldown control
- **Multi-Strategy Indicators** — SuperTrend, DEMA Tunnel, EMA200, Stochastic RSI, volume filters

## Architecture

```
├── bot/                  # Trading engine
│   ├── runner.py         # Main event loop (WebSocket hooks, entry/exit logic)
│   ├── strategy.py       # Entry/exit conditions, stop-loss checks
│   ├── executor.py       # Order execution (limit-first with fallback)
│   ├── exchange.py       # OKX API client (REST + signing)
│   ├── indicators.py     # SuperTrend, DEMA, ATR computation
│   ├── state.py          # Position state persistence
│   └── logger.py         # Loguru configuration
├── web/                  # FastAPI web application
│   ├── app.py            # Application factory
│   ├── api/              # REST + WebSocket routes
│   │   ├── routes_bot.py       # Bot start/stop/status
│   │   ├── routes_config.py    # Config read/write
│   │   ├── routes_data.py      # OHLCV, balance, ticker
│   │   ├── routes_backtest.py  # Backtest runner
│   │   ├── routes_optimize.py  # Optimizer runner
│   │   └── ws_bot.py           # WebSocket event stream
│   ├── services/         # Business logic layer
│   │   ├── bot_service.py      # Bot lifecycle manager
│   │   ├── backtest_service.py # Threaded backtest with progress
│   │   ├── optimize_service.py # Threaded optimizer (3-stage)
│   │   └── trade_store.py      # SQLite trade persistence
│   └── static/           # Frontend SPA
│       ├── index.html
│       ├── js/           # dashboard, charts, backtest, optimize, settings
│       └── css/
├── config/
│   └── settings.yaml     # Strategy parameters, risk settings
├── tests/                # pytest test suite
├── main.py               # CLI bot runner
├── backtest.py           # Backtest engine
├── optimize_strategy.py  # Strategy parameter optimization
└── run_web.py            # Web server entry point
```

## Quick Start

### Prerequisites

- Python 3.10+
- OKX demo trading account (optional, for live/dry-run)

### Install

```bash
pip install -r requirements.txt
```

### Web Dashboard

```bash
python run_web.py
# Open http://127.0.0.1:8000
```

### CLI Bot (Dry Run)

```bash
python main.py --dry-run
```

### Fetch Historical Data

```bash
python fetch_5m_data.py
```

### Run Backtest

```bash
python backtest.py
```

### Run Strategy Optimizer

```bash
python optimize_strategy.py
```

## Configuration

Edit `config/settings.yaml`:

| Section | Key | Description |
|---------|-----|-------------|
| exchange | symbol | Trading pair (ETH/USDT:USDT) |
| exchange | timeframe | Candle timeframe (15m, 5m, 1h) |
| indicators.supertrend | atr_period | ATR period for SuperTrend |
| indicators.supertrend | atr_multiplier | ATR multiplier |
| indicators.dema_short | length | Short DEMA period |
| indicators.dema_long | length | Long DEMA period |
| risk | order_size_eth | Position size in ETH |
| risk | min_stop_distance_pct | Minimum stop distance |
| runner | poll_interval_seconds | Loop interval |

## Environment Variables

Copy `.env.example` to `.env` and fill in your OKX demo API credentials:

```bash
cp .env.example .env
```

## Testing

```bash
pytest tests/ -v
```

## License

MIT
