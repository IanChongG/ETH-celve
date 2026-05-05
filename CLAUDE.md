# CLAUDE.md — ETH Trading Bot

## Commands

```bash
pytest tests/ -v              # Run all tests
python run_web.py             # Start web app
python backtest.py            # Run backtest CLI
```

## Architecture

- **bot/** — sync strategy engine (daemon thread)
- **web/** — FastAPI (async) + vanilla JS frontend
- **Bridge**: `BotService` wraps `BotRunner` in thread, events via `queue.Queue` → WebSocket

## Key Files

| File | Purpose |
|------|---------|
| `bot/runner.py` | Main loop with event hooks (`_emit`) |
| `bot/executor.py` | Limit-first order execution, market fallback |
| `bot/exchange.py` | OKX API client (signing, REST) |
| `bot/indicators.py` | Supertrend, DEMA, Tunnel |
| `bot/position_sizing.py` | Shared margin/leverage calc |
| `bot/order_side.py` | OKX order_side/pos_side |
| `web/app.py` | FastAPI factory |
| `web/api/routes_data.py` | K-line API with indicator cache |

## Conventions

- Python: PEP 8, type annotations, loguru (no print)
- JS: vanilla ES5, CDN libraries, no build step
- Tests: pytest, TDD workflow
- No silent `except: pass`
