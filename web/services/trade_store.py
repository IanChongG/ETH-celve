"""SQLite CRUD for trade history and backtest results."""

import sqlite3
import json
import threading
import os

_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "trades.db"
)


class TradeStore:
    def __init__(self, db_path=_DB):
        self._db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self):
        with self._lock, sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS backtests (run_id TEXT PRIMARY KEY, created_at TEXT DEFAULT (datetime('now')), config TEXT, stats TEXT, status TEXT DEFAULT 'running')"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, entry_time TEXT, exit_time TEXT, side TEXT, entry_price REAL, exit_price REAL, sl REAL, pos_size REAL, pnl_usd REAL, reason TEXT)"
            )
            conn.commit()

    def save_backtest(self, rid, stats, config=None):
        with self._lock, sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO backtests (run_id,config,stats,status) VALUES (?,?,?,?)",
                (rid, json.dumps(config or {}), json.dumps(stats), "done"),
            )
            conn.commit()

    def get_backtest(self, rid):
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT run_id,created_at,config,stats,status FROM backtests WHERE run_id=?",
                (rid,),
            ).fetchone()
        if not row:
            return None
        return {
            "run_id": row[0],
            "created_at": row[1],
            "config": json.loads(row[2]) if row[2] else {},
            "stats": json.loads(row[3]) if row[3] else {},
            "status": row[4],
        }

    def list_backtests(self, limit=20):
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT run_id,created_at,stats,status FROM backtests ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "run_id": r[0],
                "created_at": r[1],
                "stats": json.loads(r[2]) if r[2] else {},
                "status": r[3],
            }
            for r in rows
        ]

    def save_trades(self, rid, trades):
        with self._lock, sqlite3.connect(self._db_path) as conn:
            conn.execute("DELETE FROM trades WHERE run_id=?", (rid,))
            for t in trades:
                conn.execute(
                    "INSERT INTO trades (run_id,entry_time,exit_time,side,entry_price,exit_price,sl,pos_size,pnl_usd,reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        rid,
                        t.get("entry_time"),
                        t.get("exit_time"),
                        t.get("side"),
                        t.get("entry_price"),
                        t.get("exit_price"),
                        t.get("sl"),
                        t.get("pos_size", 0),
                        t.get("pnl_usd", 0),
                        t.get("reason"),
                    ),
                )
            conn.commit()

    def get_trades(self, rid, limit=500):
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT entry_time,exit_time,side,entry_price,exit_price,sl,pos_size,pnl_usd,reason FROM trades WHERE run_id=? LIMIT ?",
                (rid, limit),
            ).fetchall()
        return [
            {
                "entry_time": r[0],
                "exit_time": r[1],
                "side": r[2],
                "entry_price": r[3],
                "exit_price": r[4],
                "sl": r[5],
                "pos_size": r[6],
                "pnl_usd": r[7],
                "reason": r[8],
            }
            for r in rows
        ]
