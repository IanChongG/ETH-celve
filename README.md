# ETH Trading Bot

Automated crypto trading bot for OKX ETH-USDT-SWAP perpetual swaps. Supertrend + DEMA Tunnel strategy with real-time web dashboard, backtesting, and parameter optimization.

## Quick Start

```bash
pip install -r requirements.txt
set OKX_DEMO_API_KEY=your_key
set OKX_DEMO_SECRET=your_secret
set OKX_DEMO_PASSPHRASE=your_phrase
python run_web.py
# Open http://localhost:8000
```

## Features

- Live trading with stop-loss on OKX demo/live
- Real-time K-line chart (TradingView Lightweight Charts)
- Historical backtesting with equity curve
- Multi-stage parameter optimization
- Web-based config editor

## Running Tests

```bash
pytest tests/ -v
```

## Config

Edit `config/settings.yaml` or use the Settings tab in the UI.

## Structure

```
bot/               Strategy engine (exchange, executor, indicators, runner, strategy)
web/               FastAPI app + static frontend
backtest.py        Historical backtesting engine
optimize_strategy.py  Parameter grid search
tests/             pytest suite
```
