import os
import time
import hashlib
import hmac
import base64
from datetime import datetime, timedelta
import requests
import pandas as pd
from tenacity import retry, stop_after_attempt, wait_exponential
from loguru import logger


class ExchangeClient:
    def __init__(self, config: dict):
        self.api_key = os.getenv("OKX_DEMO_API_KEY", "")
        self.secret = os.getenv("OKX_DEMO_SECRET", "")
        self.passphrase = os.getenv("OKX_DEMO_PASSPHRASE", "")

        # ETH/USDT:USDT → ETH-USDT-SWAP
        base = config["exchange"]["symbol"].replace("/", "-").replace(":USDT", "-SWAP")
        self.symbol = base  # ETH-USDT-SWAP
        self.raw_symbol = base
        self.timeframe = config["exchange"]["timeframe"]

        self.demo = config["exchange"]["testnet"]
        self.base_url = "https://www.okx.com"

        logger.info("OKX {} mode enabled", "demo trading" if self.demo else "live")

    # ── OKX signing ───────────────────────────────────────────────

    def _sign(self, method: str, path: str, body: str = "") -> dict:
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        sign_str = ts + method.upper() + path + body
        sig = base64.b64encode(
            hmac.new(
                self.secret.encode("utf-8"),
                sign_str.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode()
        headers = {
            "OK-ACCESS-KEY": self.api_key,
            "OK-ACCESS-SIGN": sig,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self.passphrase,
            "Content-Type": "application/json",
        }
        if self.demo:
            headers["x-simulated-trading"] = "1"
        return headers

    def _get(self, path: str) -> dict:
        headers = self._sign("GET", path)
        url = f"{self.base_url}{path}"
        resp = requests.get(url, headers=headers, timeout=15)
        data = resp.json()
        if data.get("code") != "0":
            raise Exception(f"OKX API error: {data.get('code')} {data.get('msg')}")
        return data

    def _post(self, path: str, body: dict) -> dict:
        import json

        body_str = json.dumps(body) if body else ""
        headers = self._sign("POST", path, body_str)
        url = f"{self.base_url}{path}"
        resp = requests.post(url, headers=headers, data=body_str, timeout=15)
        data = resp.json()
        if data.get("code") != "0":
            raise Exception(f"OKX API error: {data.get('code')} {data.get('msg')}")
        return data

    # ── Public endpoints ──────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def fetch_ohlcv(self, limit: int) -> pd.DataFrame:
        """Fetch OHLCV. Uses cache: loads real history first, then updates with demo data."""
        cache_file = "data/eth_15m_seed.csv"
        headers = {"x-simulated-trading": "1"} if self.demo else {}

        # Build seed cache from real market history-candles (one-time)
        if not os.path.exists(cache_file):
            self._build_seed_cache(cache_file)

        # Load seed
        seed = pd.read_csv(cache_file, index_col=0, parse_dates=True)

        # Fetch latest demo candles
        path = f"/api/v5/market/candles?instId={self.symbol}&bar={self.timeframe}&limit=300"
        url = f"{self.base_url}{path}"
        resp = requests.get(url, headers=headers, timeout=15)
        data = resp.json()
        if data.get("code") != "0":
            raise Exception(f"OKX OHLCV error: {data}")

        rows = []
        for r in data["data"]:
            rows.append([int(r[0]), r[1], r[2], r[3], r[4], r[5]])
        rows.reverse()

        demo_df = pd.DataFrame(
            rows, columns=["timestamp", "open", "high", "low", "close", "volume"]
        )
        demo_df["timestamp"] = pd.to_datetime(demo_df["timestamp"], unit="ms")
        demo_df.set_index("timestamp", inplace=True)
        for col in ["open", "high", "low", "close", "volume"]:
            demo_df[col] = demo_df[col].astype(float)

        # Merge: seed history + demo data, deduplicate
        df = pd.concat([seed, demo_df])
        df = df[~df.index.duplicated(keep="last")]
        df.sort_index(inplace=True)
        return df.tail(limit + 700)  # enough for DEMA warm-up

    def _build_seed_cache(self, cache_file: str) -> None:
        """Fetch demo history-candles to build DEMA seed cache (~1 year)."""
        import time as _time

        logger.info("Building DEMA seed cache from demo history-candles...")
        headers = {"x-simulated-trading": "1"} if self.demo else {}
        all_rows = {}
        after_ms = int(datetime.now().timestamp() * 1000)
        target_start_ms = int((datetime.now() - timedelta(days=400)).timestamp() * 1000)
        last_added = 0  # noqa: F841

        for batch in range(5000):
            params = {
                "instId": self.raw_symbol,
                "bar": self.timeframe,
                "limit": 100,
                "after": str(after_ms),
            }
            resp = requests.get(
                f"{self.base_url}/api/v5/market/history-candles",
                params=params,
                headers=headers,
                timeout=30,
            )
            data = resp.json()
            if data.get("code") != "0":
                logger.error(f"Seed fetch error: {data}")
                break

            candles = data["data"]
            if not candles:
                break

            oldest = float("inf")
            added = 0
            for c in candles:
                ts = int(c[0])
                oldest = min(oldest, ts)
                if ts not in all_rows:
                    all_rows[ts] = c
                    added += 1

            if batch % 50 == 0:
                logger.info(
                    f"  Seed batch {batch}: +{added}, oldest={datetime.fromtimestamp(oldest / 1000).isoformat()}, total={len(all_rows)}"
                )

            if added == 0:
                break

            _last_added = batch  # noqa: F841
            if oldest <= target_start_ms:
                logger.info(
                    f"  Reached 400-day target at oldest={datetime.fromtimestamp(oldest / 1000).isoformat()}"
                )
                break

            after_ms = oldest
            _time.sleep(0.03)

        if not all_rows:
            logger.warning("No seed data fetched, using empty seed")
            pd.DataFrame(
                columns=["timestamp", "open", "high", "low", "close", "volume"]
            ).to_csv(cache_file)
            return

        rows = sorted(all_rows.values(), key=lambda r: int(r[0]))
        df = pd.DataFrame(
            [[int(r[0]), r[1], r[2], r[3], r[4], r[5]] for r in rows],
            columns=["timestamp", "open", "high", "low", "close", "volume"],
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        df.set_index("timestamp", inplace=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        df.to_csv(cache_file)
        logger.info(
            f"Seed cache built: {len(df)} candles, {df.index[0]} to {df.index[-1]}"
        )

    # ── Private endpoints ─────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def fetch_current_position(self) -> dict | None:
        data = self._get(f"/api/v5/account/positions?instId={self.symbol}")
        for p in data.get("data", []):
            pos = float(p.get("pos", 0))
            if pos != 0:
                side = "LONG" if p.get("posSide") == "long" else "SHORT"
                return {
                    "side": side,
                    "size": abs(pos),
                    "entry_price": float(p.get("avgPx", 0)),
                }
        return None

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def create_market_order(
        self, side: str, amount: float, reduce_only: bool = False
    ) -> dict:
        order_side = "buy" if side.lower() == "buy" else "sell"
        # posSide: "long" for buy-to-open or sell-to-close; "short" for sell-to-open or buy-to-close
        if reduce_only:
            pos_side = "long" if order_side == "sell" else "short"
        else:
            pos_side = "long" if order_side == "buy" else "short"
        body = {
            "instId": self.symbol,
            "tdMode": "cross",
            "side": order_side,
            "posSide": pos_side,
            "ordType": "market",
            "sz": str(amount),
        }
        return self._post("/api/v5/trade/order", body)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def create_limit_order(
        self, side: str, amount: float, price: float, reduce_only: bool = False
    ) -> dict:
        """Place a limit order at specified price."""
        order_side = "buy" if side.lower() == "buy" else "sell"
        if reduce_only:
            pos_side = "long" if order_side == "sell" else "short"
        else:
            pos_side = "long" if order_side == "buy" else "short"
        body = {
            "instId": self.symbol,
            "tdMode": "cross",
            "side": order_side,
            "posSide": pos_side,
            "ordType": "limit",
            "sz": str(amount),
            "px": str(price),
        }
        return self._post("/api/v5/trade/order", body)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def amend_order(self, order_id: str, new_price: float) -> dict:
        """Amend an existing limit order's price."""
        body = {
            "instId": self.symbol,
            "ordId": order_id,
            "newPx": str(new_price),
        }
        return self._post("/api/v5/trade/amend-order", body)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def cancel_order(self, order_id: str) -> dict:
        """Cancel a single order by ID."""
        return self._post(
            "/api/v5/trade/cancel-order",
            {
                "instId": self.symbol,
                "ordId": order_id,
            },
        )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def create_stop_limit_order(
        self, side: str, amount: float, stop_price: float, limit_price: float
    ) -> dict:
        """Place a stop-limit algo order (limit execution when stop triggers)."""
        order_side = "buy" if side.lower() == "buy" else "sell"
        pos_side = "long" if side.lower() == "sell" else "short"
        body = {
            "instId": self.symbol,
            "tdMode": "cross",
            "side": order_side,
            "posSide": pos_side,
            "ordType": "conditional",
            "sz": str(amount),
            "slTriggerPx": str(stop_price),
            "slTriggerPxType": "last",
            "slOrdPx": str(limit_price),
        }
        return self._post("/api/v5/trade/order-algo", body)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def create_stop_market_order(
        self, side: str, amount: float, stop_price: float
    ) -> dict:
        # Use OKX algo order endpoint for pure stop-loss (no market execution on placement)
        # side is "sell" (close long) or "buy" (close short)
        order_side = "buy" if side.lower() == "buy" else "sell"
        pos_side = "long" if side.lower() == "sell" else "short"
        body = {
            "instId": self.symbol,
            "tdMode": "cross",
            "side": order_side,
            "posSide": pos_side,
            "ordType": "conditional",
            "sz": str(amount),
            "slTriggerPx": str(stop_price),
            "slTriggerPxType": "last",
            "slOrdPx": "-1",  # market price when triggered
        }
        return self._post("/api/v5/trade/order-algo", body)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def cancel_all_orders(self) -> None:
        # Cancel regular orders
        self._post("/api/v5/trade/cancel-all", {"instId": self.symbol})
        # Cancel algo orders (stop-loss) — list then cancel by ID
        try:
            algos = self._get(f"/api/v5/trade/orders-algo-pending?instId={self.symbol}")
            for a in algos.get("data", []):
                self._post(
                    "/api/v5/trade/cancel-algos",
                    [{"instId": self.symbol, "algoId": a["algoId"]}],
                )
        except Exception:
            pass

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def fetch_order_status(self, order_id: str) -> str:
        data = self._get(f"/api/v5/trade/order?instId={self.symbol}&ordId={order_id}")
        for o in data.get("data", []):
            state = o.get("state", "unknown")
            if state in ("filled", "partially_filled"):
                return "closed"
            return state
        return "unknown"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def fetch_ticker_price(self) -> float:
        """Fetch last traded price from public ticker (no auth needed)."""
        url = f"{self.base_url}/api/v5/market/ticker?instId={self.symbol}"
        resp = requests.get(url, timeout=10)
        data = resp.json()
        if data.get("code") != "0":
            raise Exception(f"Ticker error: {data}")
        tickers = data.get("data", [])
        if tickers:
            return float(tickers[0]["last"])
        raise Exception("No ticker data returned")

    def get_balance(self, asset: str = "USDT") -> float:
        data = self._get("/api/v5/account/balance")
        for d in data.get("data", []):
            for c in d.get("details", []):
                if c.get("ccy") == asset:
                    return float(c.get("availBal", 0))
        return 0.0
