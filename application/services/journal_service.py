"""
Trading Journal service.

Storage: a dedicated SQLite file (data/journal.db) holding raw IBKR executions and user notes. It is deliberately
kept out of the DuckDB market database so journal writes from API handlers never contend for the single-writer
data.db lock used by the background pipeline.

Round trips: executions for the same (account, contract) are replayed chronologically. A trade opens when the
position leaves zero and closes when it returns to zero; scale-ins/outs are aggregated. Executions that flip the
position through zero are split proportionally between the closing trade and the newly opened one.
"""
import os
import json
import time
import sqlite3
import threading
import logging
import statistics
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from application.providers.ibkr_flex_prov import IBKRFlexClient, FlexError, parse_flex_trades

logger = logging.getLogger("pivottrader.journal")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(REPO_ROOT, "data")
JOURNAL_DB_PATH = os.path.join(DATA_DIR, "journal.db")
FLEX_CONFIG_PATH = os.path.join(DATA_DIR, "ibkr_flex.json")

EPS = 1e-9

EXEC_COLUMNS = [
    "account_id", "exec_id", "conid", "symbol", "description", "asset_category", "currency",
    "fx_rate_to_base", "trade_date", "date_time", "quantity", "price", "proceeds", "commission",
    "net_cash", "fifo_pnl_realized", "buy_sell", "open_close", "order_id",
]


def _exec_sort_key(e: Dict[str, Any]):
    eid = str(e.get("exec_id") or "")
    return (e.get("date_time") or "", int(eid) if eid.isdigit() else 0, eid)


def _days_between(d1: Optional[str], d2: Optional[str]) -> Optional[int]:
    if not d1 or not d2:
        return None
    return (date.fromisoformat(d2[:10]) - date.fromisoformat(d1[:10])).days


def _combine_same_datetime_executions(execs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Combine split fills that share the exact same timestamp, side, and action
    into a single execution row with summed quantity, net cash, commission,
    and volume-weighted average price.
    """
    if not execs or len(execs) <= 1:
        return execs

    combined: List[Dict[str, Any]] = []
    for e in execs:
        if not combined:
            combined.append(dict(e))
            continue

        prev = combined[-1]
        # Check if this execution is a split fill of the preceding one
        if (
            e.get("date_time")
            and e.get("date_time") == prev.get("date_time")
            and e.get("side") == prev.get("side")
            and e.get("action") == prev.get("action")
        ):
            # Merge into prev
            total_qty = prev["quantity"] + e["quantity"]
            prev_notional = abs(prev["quantity"]) * prev["price"]
            curr_notional = abs(e["quantity"]) * e["price"]
            combined_notional = prev_notional + curr_notional

            prev["price"] = combined_notional / abs(total_qty) if abs(total_qty) > EPS else prev["price"]
            prev["quantity"] = total_qty
            prev["commission"] = (prev.get("commission") or 0.0) + (e.get("commission") or 0.0)
            prev["net_cash"] = (prev.get("net_cash") or 0.0) + (e.get("net_cash") or 0.0)
            prev["fraction"] = min(1.0, (prev.get("fraction") or 1.0) + (e.get("fraction") or 1.0))
            if "exec_ids" not in prev:
                prev["exec_ids"] = [prev["exec_id"]]
            prev["exec_ids"].append(e["exec_id"])
        else:
            combined.append(dict(e))

    return combined


# ----------------- Round-trip reconstruction (pure) -----------------

class _TradeBuilder:
    def __init__(self, first: Dict[str, Any], direction: int, incomplete: bool = False):
        self.account_id = first["account_id"]
        self.conid = first.get("conid") or ""
        self.symbol = first["symbol"]
        self.description = first.get("description") or ""
        self.currency = first.get("currency") or "USD"
        self.fx_rate_to_base = first.get("fx_rate_to_base") or 1.0
        self.direction = direction  # +1 long, -1 short
        self.incomplete = incomplete  # opened before the imported history window
        self.id = f"{self.account_id}:{self.conid or self.symbol}:{first['exec_id']}"
        self.open_dt = first.get("date_time") or f"{first['trade_date']}T00:00:00"
        self.close_dt: Optional[str] = None
        self.position = 0.0
        self.max_position = 0.0
        self.entry_qty = 0.0
        self.entry_notional = 0.0
        self.exit_qty = 0.0
        self.exit_notional = 0.0
        self.net_cash = 0.0
        self.net_cash_base = 0.0
        self.fifo = 0.0
        self.fifo_base = 0.0
        self.fifo_complete = True
        self.commission = 0.0
        self.commission_base = 0.0
        self.executions: List[Dict[str, Any]] = []

    def add(self, e: Dict[str, Any], qty: float, frac: float, is_entry: bool):
        fx = e.get("fx_rate_to_base") or 1.0
        self.fx_rate_to_base = fx
        price = e.get("price") or 0.0
        if is_entry:
            self.entry_qty += abs(qty)
            self.entry_notional += abs(qty) * price
        else:
            self.exit_qty += abs(qty)
            self.exit_notional += abs(qty) * price
        self.position += qty
        self.max_position = max(self.max_position, abs(self.position))
        nc = (e.get("net_cash") or 0.0) * frac
        com = (e.get("commission") or 0.0) * frac
        self.net_cash += nc
        self.net_cash_base += nc * fx
        self.commission += com
        self.commission_base += com * fx
        if not is_entry:
            fifo = e.get("fifo_pnl_realized")
            if fifo is None:
                self.fifo_complete = False
            else:
                self.fifo += fifo * frac
                self.fifo_base += fifo * frac * fx
        self.executions.append({
            "exec_id": e["exec_id"],
            "date_time": e.get("date_time"),
            "side": "BUY" if qty > 0 else "SELL",
            "quantity": qty,
            "price": price,
            "commission": com,
            "net_cash": nc,
            "fraction": round(frac, 6),
            "action": "ENTRY" if is_entry else "EXIT",
            "split_ratio": e.get("split_ratio"),
        })

    def finalize(self, closed: bool) -> Dict[str, Any]:
        if closed:
            self.close_dt = self.executions[-1]["date_time"]
        avg_entry = self.entry_notional / self.entry_qty if self.entry_qty > EPS else None
        avg_exit = self.exit_notional / self.exit_qty if self.exit_qty > EPS else None

        pnl = pnl_base = pnl_pct = None
        if closed and not self.incomplete:
            # Full round trip within history: net cash flow is the exact realized P&L incl. all commissions.
            pnl, pnl_base = self.net_cash, self.net_cash_base
            if self.entry_notional > EPS:
                pnl_pct = pnl / self.entry_notional * 100.0
        elif self.exit_qty > EPS and self.fifo_complete:
            # Opened before history window (or still open): rely on IBKR's FIFO realized P&L.
            pnl, pnl_base = self.fifo, self.fifo_base
            if closed and avg_exit is not None:
                cost = self.exit_notional - self.direction * self.fifo
                if cost > EPS:
                    pnl_pct = self.fifo / cost * 100.0

        open_date = self.open_dt[:10]
        close_date = self.close_dt[:10] if self.close_dt else None
        combined_execs = _combine_same_datetime_executions(self.executions)
        has_split = any(bool(e.get("split_ratio")) for e in self.executions)
        split_ratios = [e["split_ratio"] for e in self.executions if e.get("split_ratio")]
        return {
            "id": self.id,
            "account_id": self.account_id,
            "conid": self.conid,
            "symbol": self.symbol,
            "description": self.description,
            "currency": self.currency,
            "fx_rate_to_base": getattr(self, "fx_rate_to_base", 1.0),
            "direction": "LONG" if self.direction > 0 else "SHORT",
            "status": "CLOSED" if closed else "OPEN",
            "incomplete": self.incomplete,
            "split_adjusted": has_split,
            "split_ratio": split_ratios[0] if split_ratios else None,
            "open_datetime": self.open_dt,
            "close_datetime": self.close_dt,
            "open_date": open_date,
            "close_date": close_date,
            "holding_days": _days_between(open_date, close_date) if closed else _days_between(open_date, date.today().isoformat()),
            "entry_qty": self.entry_qty,
            "exit_qty": self.exit_qty,
            "open_qty": abs(self.position) if not closed else 0.0,
            "max_position": self.max_position,
            "avg_entry": avg_entry,
            "avg_exit": avg_exit,
            "entry_notional": self.entry_notional,
            "commission": self.commission_base,
            "current_price": None,
            "current_price_date": None,
            "unrealized_pnl": None,
            "unrealized_pnl_pct": None,
            "realized_pnl": pnl_base if closed else (pnl_base if (self.exit_qty > EPS and self.fifo_complete) else None),
            "pnl_local": pnl,
            "pnl": pnl_base,
            "pnl_pct": pnl_pct,
            "initial_risk_per_share": None,
            "initial_risk_total": None,
            "initial_risk_pct": None,
            "r_multiple": None,
            "actual_risk_pct": None,
            "actual_risk_price": None,
            "actual_risk_date": None,
            "mfe_pct": None,
            "mfe_price": None,
            "mfe_date": None,
            "num_executions": len(combined_execs),
            "executions": combined_execs,
        }


def build_round_trips(executions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group executions into flat-to-flat round-trip trades. Pure function (no I/O)."""
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for e in executions:
        if abs(e.get("quantity") or 0.0) < EPS:
            continue
        groups.setdefault((e["account_id"], e.get("conid") or e["symbol"]), []).append(e)

    trades: List[Dict[str, Any]] = []
    for _, execs in groups.items():
        execs.sort(key=_exec_sort_key)
        cur: Optional[_TradeBuilder] = None
        for e in execs:
            qty = e["quantity"]
            sign = 1 if qty > 0 else -1
            oc = e.get("open_close") or ""
            closing_only = "C" in oc and "O" not in oc

            if cur is None:
                # Flat. A pure closing execution here closes shares bought before the imported history.
                cur = _TradeBuilder(e, direction=-sign if closing_only else sign, incomplete=closing_only)
                cur.add(e, qty, 1.0, is_entry=not closing_only)
                if closing_only:
                    cur.position = 0.0
                    cur.max_position = 0.0
                    # Keep collecting consecutive closing fills of this pre-history position.
                    continue
            elif cur.incomplete and abs(cur.position) < EPS and closing_only and sign == -cur.direction:
                cur.add(e, qty, 1.0, is_entry=False)
                cur.position = 0.0
                continue
            elif cur.incomplete and abs(cur.position) < EPS:
                # Pre-history position fully exited; a new opening fill starts a fresh trade.
                trades.append(cur.finalize(closed=True))
                cur = _TradeBuilder(e, direction=sign)
                cur.add(e, qty, 1.0, is_entry=True)
            elif sign == cur.direction:
                cur.add(e, qty, 1.0, is_entry=True)
            else:
                open_abs = abs(cur.position)
                if abs(qty) <= open_abs + EPS:
                    cur.add(e, qty, 1.0, is_entry=False)
                    if abs(cur.position) < EPS:
                        cur.position = 0.0
                        trades.append(cur.finalize(closed=True))
                        cur = None
                elif closing_only:
                    # Sold more than tracked: excess closes pre-history shares. Attribute all to this trade.
                    cur.add(e, qty, 1.0, is_entry=False)
                    cur.position = 0.0
                    cur.incomplete = True
                    trades.append(cur.finalize(closed=True))
                    cur = None
                else:
                    # Position flip: split the fill between closing and the newly opened opposite trade.
                    frac_close = open_abs / abs(qty)
                    cur.add(e, -cur.position, frac_close, is_entry=False)
                    cur.position = 0.0
                    trades.append(cur.finalize(closed=True))
                    remainder = qty + open_abs * cur.direction
                    cur = _TradeBuilder(e, direction=sign)
                    cur.add(e, remainder, 1.0 - frac_close, is_entry=True)

        if cur is not None:
            trades.append(cur.finalize(closed=cur.incomplete and abs(cur.position) < EPS))

    trades.sort(key=lambda t: (t["open_datetime"] or t["close_datetime"] or ""), reverse=True)
    return trades



# ----------------- Statistics (pure) -----------------

def _mean(vals: List[float]) -> Optional[float]:
    return sum(vals) / len(vals) if vals else None


def compute_statistics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Performance statistics over closed trades with a known P&L (base currency)."""
    closed = [t for t in trades if t["status"] == "CLOSED" and t.get("pnl") is not None]
    closed.sort(key=lambda t: t["close_datetime"] or "")
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] < 0]

    gross_profit = sum(t["pnl"] for t in wins)
    gross_loss = sum(t["pnl"] for t in losses)
    total = sum(t["pnl"] for t in closed)

    avg_win = _mean([t["pnl"] for t in wins])
    avg_loss = _mean([t["pnl"] for t in losses])
    win_pcts = [t["pnl_pct"] for t in wins if t.get("pnl_pct") is not None]
    loss_pcts = [t["pnl_pct"] for t in losses if t.get("pnl_pct") is not None]
    all_pcts = [t["pnl_pct"] for t in closed if t.get("pnl_pct") is not None]
    avg_win_pct = _mean(win_pcts)
    avg_loss_pct = _mean(loss_pcts)

    max_cw = max_cl = cw = cl = 0
    peak = cum = max_dd = 0.0
    cum_mult = peak_mult = 1.0
    max_dd_pct = 0.0

    for t in closed:
        if t["pnl"] > 0:
            cw, cl = cw + 1, 0
        elif t["pnl"] < 0:
            cl, cw = cl + 1, 0
        else:
            cw = cl = 0
        max_cw, max_cl = max(max_cw, cw), max(max_cl, cl)
        cum += t["pnl"]
        peak = max(peak, cum)
        max_dd = min(max_dd, cum - peak)

        # Percentage drawdown across closed trades
        ret = (t.get("pnl_pct") or 0.0) / 100.0
        cum_mult *= (1.0 + ret)
        if cum_mult > peak_mult:
            peak_mult = cum_mult
        if peak_mult > 0:
            dd_pct = ((cum_mult - peak_mult) / peak_mult) * 100.0
            max_dd_pct = min(max_dd_pct, dd_pct)

    win_rate = len(wins) / len(closed) * 100.0 if closed else None
    loss_rate = len(losses) / len(closed) * 100.0 if closed else None

    def _pick(t):
        return {"id": t["id"], "symbol": t["symbol"], "pnl": t["pnl"], "pnl_pct": t.get("pnl_pct"), "close_date": t["close_date"]} if t else None

    r_multiples = [t["r_multiple"] for t in closed if t.get("r_multiple") is not None]
    win_rs = [t["r_multiple"] for t in wins if t.get("r_multiple") is not None]
    loss_rs = [t["r_multiple"] for t in losses if t.get("r_multiple") is not None]

    actual_risks = [t["actual_risk_pct"] for t in closed if t.get("actual_risk_pct") is not None]
    mfes = [t["mfe_pct"] for t in closed if t.get("mfe_pct") is not None]
    win_mfes = [t["mfe_pct"] for t in wins if t.get("mfe_pct") is not None]
    loss_mfes = [t["mfe_pct"] for t in losses if t.get("mfe_pct") is not None]
    initial_risks = [t["initial_risk_pct"] for t in closed if t.get("initial_risk_pct") is not None]

    open_trades_list = [t for t in trades if t.get("status") == "OPEN"]
    open_trades_with_pnl = [t for t in open_trades_list if t.get("pnl") is not None]
    open_pnl = sum(t["pnl"] for t in open_trades_with_pnl) if open_trades_with_pnl else None
    open_pcts = [t["pnl_pct"] for t in open_trades_with_pnl if t.get("pnl_pct") is not None]
    avg_open_pnl_pct = _mean(open_pcts)

    return {
        "total_trades": len(closed),
        "open_trades": len(open_trades_list),
        "open_pnl": open_pnl,
        "avg_open_pnl_pct": avg_open_pnl_pct,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(closed) - len(wins) - len(losses),
        "win_rate": win_rate,
        "total_pnl": total,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": (gross_profit / abs(gross_loss)) if gross_loss < 0 else None,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "win_loss_ratio": (avg_win / abs(avg_loss)) if avg_win is not None and avg_loss else None,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "adjusted_win_loss_ratio": (avg_win_pct / abs(avg_loss_pct)) if avg_win_pct is not None and avg_loss_pct else None,
        "expectancy": total / len(closed) if closed else None,
        "expectancy_pct": (
            (win_rate / 100.0) * (avg_win_pct or 0.0) + (loss_rate / 100.0) * (avg_loss_pct or 0.0)
            if closed and all_pcts else None
        ),
        "median_pnl_pct": statistics.median(all_pcts) if all_pcts else None,
        "avg_r_multiple": _mean(r_multiples),
        "avg_win_r": _mean(win_rs),
        "avg_loss_r": _mean(loss_rs),
        "real_rr_ratio": (_mean(win_rs) / abs(_mean(loss_rs))) if _mean(win_rs) is not None and _mean(loss_rs) else None,
        "r_trades_count": len(r_multiples),
        "largest_win": _pick(max(wins, key=lambda t: t["pnl"])) if wins else None,
        "largest_loss": _pick(min(losses, key=lambda t: t["pnl"])) if losses else None,
        "avg_hold_days": _mean([t["holding_days"] for t in closed if t.get("holding_days") is not None]),
        "avg_hold_days_win": _mean([t["holding_days"] for t in wins if t.get("holding_days") is not None]),
        "avg_hold_days_loss": _mean([t["holding_days"] for t in losses if t.get("holding_days") is not None]),
        "max_consecutive_wins": max_cw,
        "max_consecutive_losses": max_cl,
        "max_drawdown": max_dd,
        "max_drawdown_pct": max_dd_pct,
        "avg_actual_risk_pct": _mean(actual_risks),
        "avg_initial_risk_pct": _mean(initial_risks),
        "avg_mfe_pct": _mean(mfes),
        "avg_mfe_pct_win": _mean(win_mfes),
        "avg_mfe_pct_loss": _mean(loss_mfes),
        "total_commission": sum(t.get("commission") or 0.0 for t in closed),
    }



def compute_period_pnl(trades: List[Dict[str, Any]], period: str) -> List[Dict[str, Any]]:
    """Aggregate closed-trade P&L by close month ('month' -> yyyy-MM) or year ('year' -> yyyy)."""
    width = 7 if period == "month" else 4
    buckets: Dict[str, Dict[str, Any]] = {}
    for t in trades:
        if t["status"] != "CLOSED" or t.get("pnl") is None or not t.get("close_date"):
            continue
        key = t["close_date"][:width]
        b = buckets.setdefault(key, {"period": key, "pnl": 0.0, "trades": 0, "wins": 0, "losses": 0,
                                     "gross_profit": 0.0, "gross_loss": 0.0, "commission": 0.0})
        b["pnl"] += t["pnl"]
        b["trades"] += 1
        b["commission"] += t.get("commission") or 0.0
        if t["pnl"] > 0:
            b["wins"] += 1
            b["gross_profit"] += t["pnl"]
        elif t["pnl"] < 0:
            b["losses"] += 1
            b["gross_loss"] += t["pnl"]
    out = sorted(buckets.values(), key=lambda b: b["period"])
    for b in out:
        b["win_rate"] = b["wins"] / b["trades"] * 100.0 if b["trades"] else None
    return out


def compute_equity_curve(
    trades: List[Dict[str, Any]],
    current_equity: Optional[float] = None,
) -> List[Dict[str, Any]]:
    closed = sorted(
        (t for t in trades if t["status"] == "CLOSED" and t.get("pnl") is not None and t.get("close_date")),
        key=lambda t: t["close_datetime"] or "",
    )
    curve, cum = [], 0.0
    for t in closed:
        cum += t["pnl"]
        if curve and curve[-1]["date"] == t["close_date"]:
            curve[-1]["cum_pnl"] = cum
        else:
            curve.append({"date": t["close_date"], "cum_pnl": cum})

    # Determine starting equity baseline for percentage return curve
    base_equity: Optional[float] = None
    if current_equity is not None and current_equity > 0:
        implied_start = current_equity - cum
        if implied_start > 0:
            base_equity = implied_start
        else:
            base_equity = current_equity
    if (base_equity is None or base_equity <= 0) and closed:
        max_notional = max((abs(t.get("entry_notional") or 0.0) for t in closed), default=0.0)
        if max_notional > 0:
            base_equity = max_notional

    for pt in curve:
        if base_equity and base_equity > 0:
            pt["cum_pct"] = round((pt["cum_pnl"] / base_equity) * 100.0, 2)
        else:
            pt["cum_pct"] = 0.0
    return curve


# ----------------- Service (I/O) -----------------

class JournalService:
    def __init__(self, db_path: str = JOURNAL_DB_PATH, config_path: str = FLEX_CONFIG_PATH):
        self.db_path = db_path
        self.config_path = config_path
        self._write_lock = threading.Lock()
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self):
        with self._write_lock, self._connect() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS executions (
                    account_id TEXT NOT NULL,
                    exec_id TEXT NOT NULL,
                    conid TEXT, symbol TEXT NOT NULL, description TEXT, asset_category TEXT, currency TEXT,
                    fx_rate_to_base REAL, trade_date TEXT NOT NULL, date_time TEXT, quantity REAL NOT NULL,
                    price REAL, proceeds REAL, commission REAL, net_cash REAL, fifo_pnl_realized REAL,
                    buy_sell TEXT, open_close TEXT, order_id TEXT,
                    imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (account_id, exec_id)
                );
                CREATE INDEX IF NOT EXISTS idx_exec_symbol ON executions(symbol);
                CREATE TABLE IF NOT EXISTS trade_notes (
                    trade_id TEXT PRIMARY KEY,
                    notes TEXT DEFAULT '',
                    mistakes TEXT DEFAULT '',
                    tags TEXT DEFAULT '[]',
                    initial_stop REAL,
                    updated_at TEXT
                );
                CREATE TABLE IF NOT EXISTS ignored_trades (
                    trade_id TEXT PRIMARY KEY,
                    reason TEXT DEFAULT '',
                    ignored_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS account_balances (
                    account_id TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    cash_balance REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT,
                    PRIMARY KEY (account_id, currency)
                );
                CREATE TABLE IF NOT EXISTS stock_splits (
                    symbol TEXT NOT NULL,
                    split_date TEXT NOT NULL,
                    ratio REAL NOT NULL,
                    notes TEXT DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (symbol, split_date)
                );
                CREATE TABLE IF NOT EXISTS journal_meta (key TEXT PRIMARY KEY, value TEXT);
            """)
            # Migration check: add initial_stop and mistakes columns if missing in older schema
            columns = [c[1] for c in conn.execute("PRAGMA table_info(trade_notes)").fetchall()]
            if "initial_stop" not in columns:
                try:
                    conn.execute("ALTER TABLE trade_notes ADD COLUMN initial_stop REAL")
                except Exception as e:
                    logger.warning(f"Failed to add initial_stop column: {e}")
            if "mistakes" not in columns:
                try:
                    conn.execute("ALTER TABLE trade_notes ADD COLUMN mistakes TEXT DEFAULT ''")
                except Exception as e:
                    logger.warning(f"Failed to add mistakes column: {e}")


    # ----- Flex credentials -----

    def _load_flex_config(self) -> Dict[str, Any]:
        if not os.path.exists(self.config_path):
            return {}
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                return json.load(f) or {}
        except Exception as e:
            logger.warning(f"Failed to read {self.config_path}: {e}")
            return {}

    def get_flex_config(self) -> Dict[str, Any]:
        cfg = self._load_flex_config()
        default_token = cfg.get("token") or ""
        raw_queries = cfg.get("queries") or []
        if not default_token and raw_queries:
            default_token = next((q.get("token") for q in raw_queries if q.get("token")), "") or ""

        queries = []
        if raw_queries:
            for q in raw_queries:
                qid = str(q.get("query_id") or "").strip()
                if not qid:
                    continue
                q_token = q.get("token") or ""
                effective_token = q_token or default_token
                queries.append({
                    "name": q.get("name") or f"Query {qid}",
                    "query_id": qid,
                    "has_token": bool(effective_token),
                    "has_custom_token": bool(q_token),
                    "token_masked": f"{'•' * 8}{effective_token[-4:]}" if len(effective_token) >= 4 else ("•" * len(effective_token)),
                })
        elif cfg.get("query_id"):
            qid = str(cfg.get("query_id")).strip()
            queries.append({
                "name": "Primary Query",
                "query_id": qid,
                "has_token": bool(default_token),
                "has_custom_token": False,
                "token_masked": f"{'•' * 8}{default_token[-4:]}" if len(default_token) >= 4 else ("•" * len(default_token)),
            })

        has_any_token = bool(default_token or any(q["has_token"] for q in queries))
        primary_qid = cfg.get("query_id") or (queries[0]["query_id"] if queries else "")
        return {
            "query_id": primary_qid,
            "has_token": has_any_token,
            "token_masked": f"{'•' * 8}{default_token[-4:]}" if len(default_token) >= 4 else ("•" * len(default_token)),
            "queries": queries,
        }

    def update_flex_config(
        self,
        token: Optional[str] = None,
        query_id: Optional[str] = None,
        queries: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        cfg = self._load_flex_config()
        existing_queries_by_key = {
            (str(q.get("query_id") or "").strip(), str(q.get("name") or "").strip()): q
            for q in (cfg.get("queries") or [])
        }
        existing_queries_by_qid = {str(q.get("query_id") or "").strip(): q for q in (cfg.get("queries") or [])}

        if token is not None and token.strip() and not set(token.strip()).issubset({"•", "*"}):
            cfg["token"] = token.strip()
        if query_id is not None:
            cfg["query_id"] = query_id.strip()

        if queries is not None:
            updated_queries = []
            for q in queries:
                qid = str(q.get("query_id") or "").strip()
                if not qid:
                    continue
                q_name = str(q.get("name") or f"Query {qid}").strip()
                q_tok = q.get("token")
                # Preserve existing custom token if left blank or masked
                if not q_tok or set(str(q_tok).strip()).issubset({"•", "*"}):
                    match_old = existing_queries_by_key.get((qid, q_name)) or existing_queries_by_qid.get(qid, {})
                    q_tok = match_old.get("token") or ""
                else:
                    q_tok = str(q_tok).strip()
                updated_queries.append({
                    "name": q_name,
                    "query_id": qid,
                    "token": q_tok,
                })
            cfg["queries"] = updated_queries
            if updated_queries and not cfg.get("query_id"):
                cfg["query_id"] = updated_queries[0]["query_id"]

        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        try:
            os.chmod(self.config_path, 0o600)
        except OSError:
            pass
        return self.get_flex_config()

    # ----- Import -----

    def import_statement(self, content: bytes) -> Dict[str, Any]:
        parsed = parse_flex_trades(content)
        execs = parsed["executions"]
        cash_bals = parsed.get("cash_balances") or []
        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            before = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]
            placeholders = ",".join("?" for _ in EXEC_COLUMNS)
            conn.executemany(
                f"INSERT OR REPLACE INTO executions ({','.join(EXEC_COLUMNS)}) VALUES ({placeholders})",
                [[e.get(c) for c in EXEC_COLUMNS] for e in execs],
            )
            after = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]

            for cb in cash_bals:
                conn.execute(
                    """INSERT INTO account_balances (account_id, currency, cash_balance, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(account_id, currency) DO UPDATE SET
                           cash_balance = excluded.cash_balance,
                           updated_at = excluded.updated_at""",
                    [cb["account_id"], cb["currency"], cb["cash_balance"], now],
                )

            result = {
                "status": "success",
                "fetched": len(execs),
                "new_executions": after - before,
                "total_executions": after,
                "skipped_non_stock": parsed["skipped"],
                "accounts": parsed["accounts"],
                "has_fifo_pnl": parsed["has_fifo_pnl"],
                "synced_at": now,
            }
            conn.execute(
                "INSERT OR REPLACE INTO journal_meta (key, value) VALUES ('last_sync', ?)",
                [json.dumps(result)],
            )

        # Auto-sync IBKR trades into Trade Study ("My Trades") for the live journal DB only
        if os.path.abspath(self.db_path) == os.path.abspath(JOURNAL_DB_PATH):
            try:
                from application.services.trade_study_service import trade_study_service
                journal_trades = self.get_trades(include_ignored=False)
                result["trade_study_sync"] = trade_study_service.sync_from_journal_trades(
                    journal_trades, trader_label="My Trades"
                )
            except Exception as e:
                logger.warning(f"Failed to auto-sync IBKR trades into Trade Study: {e}")

        return result

    def sync_from_flex(self, target_query_id: Optional[str] = None,
                       from_date: Optional[str] = None,
                       to_date: Optional[str] = None) -> Dict[str, Any]:
        cfg = self._load_flex_config()
        default_token = cfg.get("token") or ""
        raw_queries = cfg.get("queries") or []
        if not default_token and raw_queries:
            default_token = next((q.get("token") for q in raw_queries if q.get("token")), "") or ""

        query_targets: List[Dict[str, str]] = []
        if raw_queries:
            for q in raw_queries:
                qid = str(q.get("query_id") or "").strip()
                if not qid:
                    continue
                if target_query_id and qid != str(target_query_id).strip():
                    continue
                tok = q.get("token") or default_token
                query_targets.append({
                    "name": q.get("name") or f"Query {qid}",
                    "query_id": qid,
                    "token": tok,
                })
        elif cfg.get("query_id"):
            qid = str(cfg.get("query_id")).strip()
            if not target_query_id or qid == str(target_query_id).strip():
                query_targets.append({
                    "name": "Primary Query",
                    "query_id": qid,
                    "token": default_token,
                })

        if not query_targets:
            raise FlexError("No IBKR Flex Queries configured. Please configure your token and Query ID first.")

        all_executions: List[Dict[str, Any]] = []
        all_cash_balances: List[Dict[str, Any]] = []
        total_skipped = 0
        all_accounts = set()
        has_fifo_pnl = False
        query_results = []
        errors = []

        used_tokens = set()
        for qt in query_targets:
            name = qt["name"]
            qid = qt["query_id"]
            tok = qt["token"]
            if not tok:
                err = f"Missing token for query '{name}' ({qid})"
                errors.append(err)
                query_results.append({"name": name, "query_id": qid, "status": "error", "error": err})
                continue

            if tok in used_tokens:
                # IBKR enforces a 1 request/sec rate limit per Flex token (Error 1018).
                time.sleep(2.0)
            used_tokens.add(tok)

            try:
                content = IBKRFlexClient(tok, qid).fetch_statement(from_date=from_date, to_date=to_date)
                parsed = parse_flex_trades(content)
                execs = parsed["executions"]
                all_executions.extend(execs)
                all_cash_balances.extend(parsed.get("cash_balances", []))
                total_skipped += parsed.get("skipped", 0)
                if parsed.get("has_fifo_pnl"):
                    has_fifo_pnl = True
                for a in parsed.get("accounts", []):
                    all_accounts.add(a)
                query_results.append({
                    "name": name,
                    "query_id": qid,
                    "status": "success",
                    "fetched": len(execs),
                    "accounts": parsed.get("accounts", []),
                })
            except Exception as e:
                logger.error(f"Failed to fetch Flex statement for query '{name}' ({qid}): {e}")
                errors.append(f"{name} ({qid}): {e}")
                query_results.append({"name": name, "query_id": qid, "status": "error", "error": str(e)})

        if not query_results or (errors and len(errors) == len(query_targets)):
            raise FlexError("Flex sync failed:\n" + "\n".join(errors))

        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            before = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]
            placeholders = ",".join("?" for _ in EXEC_COLUMNS)
            conn.executemany(
                f"INSERT OR REPLACE INTO executions ({','.join(EXEC_COLUMNS)}) VALUES ({placeholders})",
                [[e.get(c) for c in EXEC_COLUMNS] for e in all_executions],
            )
            after = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]

            for cb in all_cash_balances:
                conn.execute(
                    """INSERT INTO account_balances (account_id, currency, cash_balance, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(account_id, currency) DO UPDATE SET
                           cash_balance = excluded.cash_balance,
                           updated_at = excluded.updated_at""",
                    [cb["account_id"], cb["currency"], cb["cash_balance"], now],
                )

            result = {
                "status": "success" if not errors else "partial",
                "fetched": len(all_executions),
                "new_executions": after - before,
                "total_executions": after,
                "skipped_non_stock": total_skipped,
                "accounts": sorted(all_accounts),
                "has_fifo_pnl": has_fifo_pnl,
                "synced_at": now,
                "query_results": query_results,
                "errors": errors if errors else None,
            }
            conn.execute(
                "INSERT OR REPLACE INTO journal_meta (key, value) VALUES ('last_sync', ?)",
                [json.dumps(result)],
            )

        # Auto-sync IBKR trades into Trade Study ("My Trades") for the live journal DB only
        if os.path.abspath(self.db_path) == os.path.abspath(JOURNAL_DB_PATH):
            try:
                from application.services.trade_study_service import trade_study_service
                journal_trades = self.get_trades(include_ignored=False)
                result["trade_study_sync"] = trade_study_service.sync_from_journal_trades(
                    journal_trades, trader_label="My Trades"
                )
            except Exception as e:
                logger.warning(f"Failed to auto-sync IBKR trades into Trade Study: {e}")

        return result

    def get_last_sync(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM journal_meta WHERE key = 'last_sync'").fetchone()
        return json.loads(row[0]) if row else None

    # ----- Queries -----

    def load_executions(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {','.join(EXEC_COLUMNS)} FROM executions").fetchall()
            splits = conn.execute(
                "SELECT symbol, split_date, ratio, notes FROM stock_splits ORDER BY split_date ASC"
            ).fetchall()

        execs = [dict(r) for r in rows]
        if not splits:
            return execs

        # Map splits by uppercase symbol
        split_map: Dict[str, List[Dict[str, Any]]] = {}
        for s in splits:
            sym = str(s["symbol"]).strip().upper()
            ratio = float(s["ratio"])
            if ratio > 0 and abs(ratio - 1.0) > 1e-6:
                split_map.setdefault(sym, []).append({
                    "split_date": str(s["split_date"])[:10],
                    "ratio": ratio,
                    "notes": s["notes"] or "",
                })

        if not split_map:
            return execs

        for e in execs:
            sym = (e.get("symbol") or "").strip().upper()
            if sym not in split_map:
                continue
            exec_dt = (e.get("date_time") or e.get("trade_date") or "")[:10]
            if not exec_dt:
                continue
            for sp in split_map[sym]:
                split_date = sp["split_date"]
                ratio = sp["ratio"]
                # Pre-split execution: adjust quantity and per-share price
                if exec_dt < split_date:
                    qty = e.get("quantity")
                    if qty is not None:
                        e["quantity"] = round(float(qty) * ratio, 6)
                    price = e.get("price")
                    if price is not None and abs(ratio) > 1e-9:
                        e["price"] = round(float(price) / ratio, 4)
                    e["split_ratio"] = ratio

        return execs

    def get_stock_splits(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        query = "SELECT symbol, split_date, ratio, notes, created_at FROM stock_splits"
        params = []
        if symbol:
            query += " WHERE symbol = ?"
            params.append(symbol.strip().upper())
        query += " ORDER BY split_date ASC, symbol ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def add_stock_split(self, symbol: str, split_date: str, ratio: float, notes: str = "") -> Dict[str, Any]:
        sym = symbol.strip().upper()
        if not sym:
            raise ValueError("Symbol is required")
        if ratio <= 0:
            raise ValueError("Split ratio must be positive")
        s_date = split_date.strip()[:10]
        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO stock_splits (symbol, split_date, ratio, notes, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                [sym, s_date, float(ratio), notes.strip(), now],
            )
        return {"symbol": sym, "split_date": s_date, "ratio": float(ratio), "notes": notes.strip(), "created_at": now}

    def delete_stock_split(self, symbol: str, split_date: str) -> bool:
        sym = symbol.strip().upper()
        s_date = split_date.strip()[:10]
        with self._write_lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM stock_splits WHERE symbol = ? AND split_date = ?",
                [sym, s_date],
            )
            return cur.rowcount > 0

    def load_notes(self) -> Dict[str, Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT trade_id, notes, mistakes, tags, initial_stop, updated_at FROM trade_notes").fetchall()
        return {
            r["trade_id"]: {
                "notes": r["notes"] or "",
                "mistakes": r["mistakes"] or "",
                "tags": json.loads(r["tags"] or "[]"),
                "initial_stop": r["initial_stop"],
                "notes_updated_at": r["updated_at"],
            }
            for r in rows
        }

    def load_ignored_trade_ids(self) -> Dict[str, Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT trade_id, reason, ignored_at FROM ignored_trades").fetchall()
        return {
            r["trade_id"]: {"reason": r["reason"] or "", "ignored_at": r["ignored_at"]}
            for r in rows
        }

    def ignore_trade(self, trade_id: str, reason: str = "") -> Dict[str, Any]:
        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO ignored_trades (trade_id, reason, ignored_at) VALUES (?, ?, ?)
                   ON CONFLICT(trade_id) DO UPDATE SET reason = excluded.reason, ignored_at = excluded.ignored_at""",
                [trade_id, reason or "", now],
            )
        return {"trade_id": trade_id, "is_ignored": True, "reason": reason or "", "ignored_at": now}

    def unignore_trade(self, trade_id: str) -> Dict[str, Any]:
        with self._write_lock, self._connect() as conn:
            conn.execute("DELETE FROM ignored_trades WHERE trade_id = ?", [trade_id])
        return {"trade_id": trade_id, "is_ignored": False}

    def get_latest_close_prices(self, symbols: List[str]) -> Dict[str, Tuple[float, str]]:
        """Retrieve the latest available close price and bar date for symbols from daily_bars,
        falling back to live lookup for missing or stale symbols."""
        if not symbols:
            return {}
        clean_symbols = list({str(s).strip().upper() for s in symbols if s and str(s).strip()})
        if not clean_symbols:
            return {}
        results: Dict[str, Tuple[float, str]] = {}
        max_market_date: Optional[str] = None
        try:
            from application.services.database import db_service
            with db_service.get_read_only_conn() as conn:
                max_dt_row = conn.execute("SELECT CAST(MAX(date) AS VARCHAR) FROM daily_bars").fetchone()
                if max_dt_row and max_dt_row[0]:
                    max_market_date = str(max_dt_row[0])[:10]

                placeholders = ", ".join(["?"] * len(clean_symbols))
                q = f"""
                    SELECT symbol, close, CAST(date AS VARCHAR) as dt
                    FROM (
                        SELECT symbol, close, date,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                        FROM daily_bars
                        WHERE symbol IN ({placeholders})
                    )
                    WHERE rn = 1
                """
                rows = conn.execute(q, clean_symbols).fetchall()
                for r in rows:
                    if r[1] is not None:
                        results[str(r[0]).upper()] = (float(r[1]), str(r[2])[:10])
        except Exception as e:
            logger.warning(f"Could not fetch latest close prices from daily_bars: {e}")

        # Check for missing or stale symbols (> 4 days behind latest market date)
        stale_or_missing = []
        for s in clean_symbols:
            if s not in results:
                stale_or_missing.append(s)
            elif max_market_date and results[s][1] < max_market_date:
                try:
                    sym_d = date.fromisoformat(results[s][1])
                    mkt_d = date.fromisoformat(max_market_date)
                    if (mkt_d - sym_d).days > 4:
                        stale_or_missing.append(s)
                except Exception:
                    pass

        if stale_or_missing:
            for s in stale_or_missing:
                try:
                    import yfinance as yf
                    fi = getattr(yf.Ticker(s), "fast_info", None)
                    price = getattr(fi, "last_price", None) or getattr(fi, "previous_close", None)
                    if (not price or float(price) <= 0) and not s.endswith(".TO"):
                        # Fallback for Canadian stocks/ETFs on TSX
                        try:
                            fi_to = getattr(yf.Ticker(f"{s}.TO"), "fast_info", None)
                            price = getattr(fi_to, "last_price", None) or getattr(fi_to, "previous_close", None)
                        except Exception:
                            pass
                    if price and float(price) > 0:
                        results[s] = (float(price), max_market_date or date.today().isoformat())
                except Exception as ex:
                    logger.debug(f"Live fallback price lookup failed for {s}: {ex}")

        return results

    def _populate_open_trade_metrics(
        self,
        trades: List[Dict[str, Any]],
        price_map: Optional[Dict[str, Tuple[float, str]]] = None,
    ) -> None:
        """
        For open trades, calculate unrealized and total P/L, return %,
        and related metrics based on current close price.
        Excludes ignored trades from live price fetches.
        """
        open_trades = [t for t in trades if t.get("status") == "OPEN" and not t.get("is_ignored")]
        if not open_trades:
            return

        if price_map is None:
            symbols = [t["symbol"] for t in open_trades if t.get("symbol")]
            price_map = self.get_latest_close_prices(symbols)

        for t in open_trades:
            sym = (t.get("symbol") or "").strip().upper()
            price_info = price_map.get(sym)
            if not price_info:
                t["current_price"] = None
                t["current_price_date"] = None
                t["unrealized_pnl"] = None
                t["unrealized_pnl_pct"] = None
                t["realized_pnl"] = t.get("pnl") or 0.0
                continue

            current_price, price_date = price_info
            t["current_price"] = current_price
            t["current_price_date"] = price_date

            direction = t.get("direction", "LONG")
            avg_entry = t.get("avg_entry") or 0.0
            open_qty = t.get("open_qty") or 0.0
            fx = t.get("fx_rate_to_base") or 1.0

            # Unrealized P&L on remaining open shares
            if direction == "LONG":
                unrealized_pnl_local = (current_price - avg_entry) * open_qty
                unrealized_pct = ((current_price - avg_entry) / avg_entry * 100.0) if avg_entry > EPS else None
            else:
                unrealized_pnl_local = (avg_entry - current_price) * open_qty
                unrealized_pct = ((avg_entry - current_price) / avg_entry * 100.0) if avg_entry > EPS else None

            unrealized_pnl_base = unrealized_pnl_local * fx

            # Realized P&L from any partial scale-outs
            realized_pnl_base = t.get("pnl") or 0.0
            realized_pnl_local = t.get("pnl_local") or 0.0

            total_pnl_base = realized_pnl_base + unrealized_pnl_base
            total_pnl_local = realized_pnl_local + unrealized_pnl_local

            t["unrealized_pnl"] = unrealized_pnl_base
            t["unrealized_pnl_pct"] = unrealized_pct
            t["realized_pnl"] = realized_pnl_base
            t["pnl"] = total_pnl_base
            t["pnl_local"] = total_pnl_local

            # Total Return %
            entry_notional = t.get("entry_notional") or 0.0
            if entry_notional > EPS:
                t["pnl_pct"] = (total_pnl_base / entry_notional) * 100.0
            else:
                t["pnl_pct"] = unrealized_pct

    def _populate_trade_excursion_metrics(
        self,
        trades: List[Dict[str, Any]],
        bars_map: Optional[Dict[str, List[Tuple[str, float, float, float]]]] = None,
    ) -> None:
        """
        Calculate actual risk (aRisk / MAE) and maximum favorable excursion (MFE)
        for trades based on daily_bars during the trade holding window.
        """
        if not trades:
            return

        valid_trades = [
            t for t in trades
            if t.get("avg_entry") and t.get("avg_entry") > EPS and t.get("open_date")
        ]
        if not valid_trades:
            return

        # Fetch daily bars from DuckDB if bars_map is not provided
        if bars_map is None:
            symbols = list({str(t["symbol"]).strip().upper() for t in valid_trades if t.get("symbol")})
            if symbols:
                min_date = min(t["open_date"] for t in valid_trades)
                has_open = any(t.get("status") == "OPEN" for t in valid_trades)
                max_date = (
                    date.today().isoformat()
                    if has_open
                    else max(t.get("close_date") or t.get("open_date") for t in valid_trades)
                )
                bars_map = {}
                try:
                    from application.services.database import db_service
                    with db_service.get_read_only_conn() as conn:
                        placeholders = ", ".join(["?"] * len(symbols))
                        q = f"""
                            SELECT symbol, CAST(date AS VARCHAR) as dt, low, high, close
                            FROM daily_bars
                            WHERE symbol IN ({placeholders}) AND date >= ? AND date <= ?
                            ORDER BY symbol, date ASC
                        """
                        rows = conn.execute(q, symbols + [min_date, max_date]).fetchall()
                        for sym, dt, low, high, close in rows:
                            if low is not None and high is not None:
                                bars_map.setdefault(str(sym).upper(), []).append(
                                    (str(dt)[:10], float(low), float(high), float(close) if close is not None else float(low))
                                )
                except Exception as e:
                    logger.warning(f"Could not fetch excursion bars from daily_bars: {e}")
                    bars_map = {}
            else:
                bars_map = {}

        today_str = date.today().isoformat()
        for t in trades:
            avg_entry = t.get("avg_entry")
            open_date = t.get("open_date")
            if not avg_entry or avg_entry <= EPS or not open_date:
                t["actual_risk_pct"] = None
                t["actual_risk_price"] = None
                t["actual_risk_date"] = None
                t["mfe_pct"] = None
                t["mfe_price"] = None
                t["mfe_date"] = None
                continue

            direction = t.get("direction", "LONG")
            status = t.get("status", "CLOSED")
            close_date = t.get("close_date")
            end_date = close_date if status == "CLOSED" and close_date else today_str

            sym = str(t.get("symbol") or "").strip().upper()
            sym_bars = [b for b in bars_map.get(sym, []) if open_date <= b[0] <= end_date]

            exit_prices = [
                float(e["price"]) for e in t.get("executions", [])
                if e.get("action") == "EXIT" and e.get("price") is not None and float(e["price"]) > 0
            ]
            if status == "OPEN" and t.get("current_price"):
                exit_prices.append(float(t["current_price"]))

            worst_price = None
            worst_date = None
            best_price = None
            best_date = None
            actual_risk_pct = None
            mfe_pct = None

            if sym_bars:
                # Determine exit price on close_date if closed
                exit_price_on_close = None
                if status == "CLOSED" and close_date:
                    close_day_exits = [
                        float(e["price"]) for e in t.get("executions", [])
                        if e.get("action") == "EXIT" and e.get("price") is not None and (e.get("date_time") or "")[:10] == close_date
                    ]
                    if close_day_exits:
                        exit_price_on_close = min(close_day_exits) if direction == "LONG" else max(close_day_exits)
                    elif t.get("avg_exit"):
                        exit_price_on_close = float(t["avg_exit"])

                open_dt = t.get("open_datetime") or ""
                open_time = open_dt[11:19] if len(open_dt) >= 19 else "09:30:00"
                is_intraday_entry = open_time > "09:35:00"

                if direction == "LONG":
                    effective_bars_low = []
                    for b in sym_bars:
                        dt, b_low, b_high, b_close = b[0], b[1], b[2], b[3]
                        if open_date == close_date and dt == open_date and exit_price_on_close is not None:
                            effective_bars_low.append((dt, min(avg_entry, exit_price_on_close)))
                        elif dt == open_date and is_intraday_entry:
                            # Intraday entry: prior morning lows occurred before entry
                            effective_bars_low.append((dt, min(avg_entry, b_close)))
                        elif status == "CLOSED" and close_date and dt == close_date and exit_price_on_close is not None:
                            # Exit day: drops after exit do not belong to the trade
                            effective_bars_low.append((dt, exit_price_on_close))
                        else:
                            effective_bars_low.append((dt, b_low))

                    worst_bar = min(effective_bars_low, key=lambda b: b[1])
                    worst_price = worst_bar[1]
                    worst_date = worst_bar[0]
                    if exit_prices:
                        min_exit = min(exit_prices)
                        if min_exit < worst_price:
                            worst_price = min_exit
                            worst_date = close_date or open_date

                    best_bar = max(sym_bars, key=lambda b: b[2])
                    best_price = best_bar[2]
                    best_date = best_bar[0]
                    if exit_prices:
                        max_exit = max(exit_prices)
                        if max_exit > best_price:
                            best_price = max_exit
                            best_date = close_date or open_date

                    actual_risk_pct = max(0.0, (avg_entry - worst_price) / avg_entry * 100.0) if worst_price < avg_entry else 0.0
                    mfe_pct = max(0.0, (best_price - avg_entry) / avg_entry * 100.0) if best_price > avg_entry else 0.0
                else:  # SHORT
                    effective_bars_high = []
                    for b in sym_bars:
                        dt, b_low, b_high, b_close = b[0], b[1], b[2], b[3]
                        if open_date == close_date and dt == open_date and exit_price_on_close is not None:
                            effective_bars_high.append((dt, max(avg_entry, exit_price_on_close)))
                        elif dt == open_date and is_intraday_entry:
                            # Intraday entry: prior morning highs occurred before entry
                            effective_bars_high.append((dt, max(avg_entry, b_close)))
                        elif status == "CLOSED" and close_date and dt == close_date and exit_price_on_close is not None:
                            # Exit day: rallies after exit do not belong to the trade
                            effective_bars_high.append((dt, exit_price_on_close))
                        else:
                            effective_bars_high.append((dt, b_high))

                    worst_bar = max(effective_bars_high, key=lambda b: b[1])
                    worst_price = worst_bar[1]
                    worst_date = worst_bar[0]
                    if exit_prices:
                        max_exit = max(exit_prices)
                        if max_exit > worst_price:
                            worst_price = max_exit
                            worst_date = close_date or open_date

                    best_bar = min(sym_bars, key=lambda b: b[1])
                    best_price = best_bar[1]
                    best_date = best_bar[0]
                    if exit_prices:
                        min_exit = min(exit_prices)
                        if min_exit < best_price:
                            best_price = min_exit
                            best_date = close_date or open_date

                    actual_risk_pct = max(0.0, (worst_price - avg_entry) / avg_entry * 100.0) if worst_price > avg_entry else 0.0
                    mfe_pct = max(0.0, (avg_entry - best_price) / avg_entry * 100.0) if best_price < avg_entry else 0.0

            elif exit_prices:
                if direction == "LONG":
                    worst_price = min(exit_prices)
                    best_price = max(exit_prices)
                    worst_date = close_date or open_date
                    best_date = close_date or open_date
                    actual_risk_pct = max(0.0, (avg_entry - worst_price) / avg_entry * 100.0) if worst_price < avg_entry else 0.0
                    mfe_pct = max(0.0, (best_price - avg_entry) / avg_entry * 100.0) if best_price > avg_entry else 0.0
                else:  # SHORT
                    worst_price = max(exit_prices)
                    best_price = min(exit_prices)
                    worst_date = close_date or open_date
                    best_date = close_date or open_date
                    actual_risk_pct = max(0.0, (worst_price - avg_entry) / avg_entry * 100.0) if worst_price > avg_entry else 0.0
                    mfe_pct = max(0.0, (avg_entry - best_price) / avg_entry * 100.0) if best_price < avg_entry else 0.0

            t["actual_risk_pct"] = actual_risk_pct
            t["actual_risk_price"] = round(worst_price, 4) if worst_price is not None else None
            t["actual_risk_date"] = worst_date
            t["mfe_pct"] = mfe_pct
            t["mfe_price"] = round(best_price, 4) if best_price is not None else None
            t["mfe_date"] = best_date

    def _get_account_name_map(self) -> Dict[str, str]:
        """Map account_id -> human-friendly name (e.g. 'U16814594' -> 'RRSP')."""
        last_sync = self.get_last_sync() or {}
        out = {}
        for qr in last_sync.get("query_results") or []:
            name = qr.get("name")
            qr_accounts = qr.get("accounts") or []
            if name and len(qr_accounts) == 1:
                out[qr_accounts[0]] = name
        cfg = self._load_flex_config()
        queries = cfg.get("queries") or []
        if len(queries) == 1 and not out:
            with self._connect() as conn:
                accts = conn.execute("SELECT DISTINCT account_id FROM executions WHERE account_id IS NOT NULL").fetchall()
                if len(accts) == 1:
                    out[accts[0][0]] = queries[0].get("name") or "Primary Account"
        aliases = cfg.get("account_aliases") or {}
        for acct, alias in aliases.items():
            if alias:
                out[acct] = alias
        return out

    def get_trades(self, start: Optional[str] = None, end: Optional[str] = None,
                   symbol: Optional[str] = None, account: Optional[str] = None,
                   include_ignored: bool = False,
                   price_map: Optional[Dict[str, Tuple[float, str]]] = None,
                   bars_map: Optional[Dict[str, List[Tuple[str, float, float, float]]]] = None) -> List[Dict[str, Any]]:
        trades = build_round_trips(self.load_executions())
        notes = self.load_notes()
        ignored_map = self.load_ignored_trade_ids()

        # Tag ignored status before live price metrics to prevent querying excluded trades
        for t in trades:
            is_ignored = t["id"] in ignored_map
            t["is_ignored"] = is_ignored
            if is_ignored:
                t["ignored_reason"] = ignored_map[t["id"]].get("reason", "")
                t["ignored_at"] = ignored_map[t["id"]].get("ignored_at", "")

        self._populate_open_trade_metrics(trades, price_map=price_map)

        acct_name_map = self._get_account_name_map() if account else {}
        acct_filter_clean = account.strip().lower() if account else None

        sym = (symbol or "").strip().upper()
        out = []
        for t in trades:
            if t.get("is_ignored") and not include_ignored:
                continue
            is_open = t.get("status") == "OPEN"
            if is_open:
                open_d = t.get("open_date") or ""
                if end and open_d and open_d > end:
                    continue
                if start:
                    opened_in_window = bool(open_d and open_d >= start)
                    has_exec_in_window = any(
                        start <= (e.get("date_time") or e.get("trade_date") or "")[:10] <= (end or "9999-99-99")
                        for e in t.get("executions", [])
                        if (e.get("date_time") or e.get("trade_date"))
                    )
                    today_str = date.today().isoformat()
                    is_current_holding = (end is None or end >= today_str)
                    if not (opened_in_window or has_exec_in_window or is_current_holding):
                        continue
            else:
                ref_date = t.get("close_date") or t.get("open_date")
                if start and ref_date and ref_date < start:
                    continue
                if end and ref_date and ref_date > end:
                    continue
            if sym and sym not in t["symbol"].upper():
                continue
            if acct_filter_clean:
                t_acct = (t.get("account_id") or "").strip().lower()
                t_name = (acct_name_map.get(t.get("account_id")) or "").strip().lower()
                if acct_filter_clean not in (t_acct, t_name):
                    continue
            n = notes.get(t["id"], {})
            t["notes"] = n.get("notes", "")
            t["mistakes"] = n.get("mistakes", "")
            t["tags"] = n.get("tags", [])
            initial_stop = n.get("initial_stop")
            t["initial_stop"] = initial_stop
            t["notes_updated_at"] = n.get("notes_updated_at")

            # Calculate Initial Risk and Real R-Multiple if initial_stop is provided
            # For LONG: initial_risk_per_share = avg_entry - initial_stop
            # For SHORT: initial_risk_per_share = initial_stop - avg_entry
            initial_risk_per_share = None
            initial_risk_total = None
            initial_risk_pct = None
            r_multiple = None
            avg_entry = t.get("avg_entry")
            if initial_stop is not None and avg_entry is not None:
                if t.get("direction") == "LONG" and avg_entry > initial_stop:
                    initial_risk_per_share = avg_entry - initial_stop
                elif t.get("direction") == "SHORT" and initial_stop > avg_entry:
                    initial_risk_per_share = initial_stop - avg_entry

                if initial_risk_per_share and initial_risk_per_share > EPS:
                    initial_risk_pct = (initial_risk_per_share / avg_entry) * 100.0
                    max_pos = t.get("max_position") or t.get("entry_qty") or 0.0
                    initial_risk_total = initial_risk_per_share * max_pos
                    if t.get("pnl") is not None and initial_risk_total > EPS:
                        r_multiple = t["pnl"] / initial_risk_total

            t["initial_risk_per_share"] = initial_risk_per_share
            t["initial_risk_total"] = initial_risk_total
            t["initial_risk_pct"] = initial_risk_pct
            t["r_multiple"] = r_multiple
            out.append(t)
        self._populate_trade_excursion_metrics(out, bars_map=bars_map)
        return out

    def get_journal(self, start: Optional[str] = None, end: Optional[str] = None,
                    symbol: Optional[str] = None, account: Optional[str] = None,
                    include_ignored: bool = False) -> Dict[str, Any]:
        trades = self.get_trades(start, end, symbol, account, include_ignored=include_ignored)
        active_trades = [t for t in trades if not t.get("is_ignored")]
        all_execs = self.load_executions()
        ignored_map = self.load_ignored_trade_ids()
        balances = self.get_account_balances()

        # Unified accounts list from all known accounts in balances
        all_acct_ids = [a["account_id"] for a in balances.get("accounts", [])]
        if not all_acct_ids:
            all_acct_ids = sorted({e["account_id"] for e in all_execs if e.get("account_id")})

        ignored_count = (
            sum(1 for tid in ignored_map if tid.startswith(f"{account}:"))
            if account else len(ignored_map)
        )
        current_equity = balances.get("total_usd_equity")
        if account:
            acct_obj = next((a for a in balances.get("accounts", []) if a.get("account_id") == account), None)
            if acct_obj is not None:
                current_equity = acct_obj.get("total_usd_equity")

        return {
            "trades": trades,
            "stats": compute_statistics(active_trades),
            "monthly": compute_period_pnl(active_trades, "month"),
            "yearly": compute_period_pnl(active_trades, "year"),
            "equity_curve": compute_equity_curve(active_trades, current_equity=current_equity),
            "accounts": all_acct_ids,
            "years": sorted({e["trade_date"][:4] for e in all_execs if e.get("trade_date")}, reverse=True),
            "ignored_count": ignored_count,
            "last_sync": self.get_last_sync(),
            "balances": balances,
            "splits": self.get_stock_splits(),
        }

    def get_account_balances(self, trades: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Return all known accounts with their USD and CAD cash balances, open positions value,
        Total Equity (Cash + Open Trades in USD, excluding ignored trades), and 1% risk budget.
        Accounts include synced IBKR accounts, configured Flex Query accounts, and manually edited accounts."""
        with self._connect() as conn:
            exec_accounts = {
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT account_id FROM executions WHERE account_id IS NOT NULL AND account_id != ''"
                ).fetchall()
            }
            balance_accounts = {
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT account_id FROM account_balances WHERE account_id IS NOT NULL AND account_id != ''"
                ).fetchall()
            }
            rows = conn.execute(
                "SELECT account_id, currency, cash_balance, updated_at FROM account_balances"
            ).fetchall()
            balance_map: Dict[Tuple[str, str], Tuple[float, str]] = {
                (r["account_id"], str(r["currency"]).upper()): (float(r["cash_balance"] or 0.0), r["updated_at"])
                for r in rows
            }

        cfg = self._load_flex_config()
        queries = cfg.get("queries") or []
        last_sync = self.get_last_sync() or {}
        query_results = last_sync.get("query_results") or []

        # Map queries to accounts based on last sync results
        acct_to_query_name: Dict[str, str] = {}
        query_status_map: Dict[str, Dict[str, Any]] = {}
        for qr in query_results:
            q_name = qr.get("name")
            if q_name:
                query_status_map[q_name] = qr
            qr_accounts = qr.get("accounts") or []
            for acct in qr_accounts:
                if q_name and (acct not in acct_to_query_name or len(qr_accounts) == 1):
                    acct_to_query_name[acct] = q_name

        account_names: Dict[str, str] = {}
        for qr in query_results:
            q_name = qr.get("name")
            qr_accounts = qr.get("accounts") or []
            if q_name and len(qr_accounts) == 1:
                account_names[qr_accounts[0]] = q_name
        if len(queries) == 1 and len(exec_accounts | balance_accounts) == 1:
            only_acct = list(exec_accounts | balance_accounts)[0]
            if only_acct not in account_names:
                account_names[only_acct] = queries[0].get("name") or "Primary Account"

        # Apply user-defined custom aliases if present
        account_aliases = cfg.get("account_aliases") or {}
        for acct_id, alias in account_aliases.items():
            if alias:
                account_names[acct_id] = alias

        # Discover configured queries that have not mapped to an IBKR account ID yet (e.g. failed or never synced)
        configured_unmapped: List[Dict[str, Any]] = []
        known_real_accounts = exec_accounts | balance_accounts
        for q in queries:
            q_name = str(q.get("name") or f"Query {q.get('query_id')}").strip()
            qr = query_status_map.get(q_name)
            # If the query already synced and returned known accounts (or succeeded alongside existing real accounts),
            # it is a query definition rather than a standalone missing account.
            if qr and (qr.get("status") == "success" or any(a in known_real_accounts for a in (qr.get("accounts") or []))):
                continue
            mapped = any(
                name == q_name or acct_to_query_name.get(acct) == q_name
                for acct, name in account_names.items()
                if acct in known_real_accounts
            )
            if not mapped and q_name not in known_real_accounts:
                configured_unmapped.append({
                    "account_id": q_name,
                    "name": q_name,
                    "query_id": q.get("query_id"),
                })

        # Calculate Open Positions Value per account (Total Equity method)
        # Note: excludes ignored trades and counts USD only
        if trades is None:
            trades = self.get_trades(include_ignored=False)

        open_positions_value_by_account: Dict[str, float] = {}
        open_trades_count_by_account: Dict[str, int] = {}
        trades_count_by_account: Dict[str, int] = {}
        for t in trades:
            acct = t.get("account_id") or ""
            trades_count_by_account[acct] = trades_count_by_account.get(acct, 0) + 1
            if t.get("status") == "OPEN" and not t.get("is_ignored"):
                curr = (t.get("currency") or "USD").upper()
                if curr != "USD":
                    continue  # Only USD trades counted for equity
                qty = abs(t.get("open_qty") or 0.0)
                price = t.get("current_price")
                if price is None:
                    price = t.get("avg_entry") or 0.0

                direction = t.get("direction", "LONG")
                val = qty * price if direction == "LONG" else -qty * price
                open_positions_value_by_account[acct] = open_positions_value_by_account.get(acct, 0.0) + val
                open_trades_count_by_account[acct] = open_trades_count_by_account.get(acct, 0) + 1

        all_accounts = sorted(exec_accounts | balance_accounts | {c["account_id"] for c in configured_unmapped})
        accounts_data = []
        for acct in all_accounts:
            usd_tuple = balance_map.get((acct, "USD"))
            cad_tuple = balance_map.get((acct, "CAD"))

            usd_bal = usd_tuple[0] if usd_tuple is not None else 0.0
            cad_bal = cad_tuple[0] if cad_tuple is not None else 0.0
            usd_updated = usd_tuple[1] if usd_tuple is not None else None
            cad_updated = cad_tuple[1] if cad_tuple is not None else None
            updated_at = usd_updated or cad_updated

            name = account_names.get(acct)
            if not name:
                matching_query = next((q for q in queries if q.get("name") == acct), None)
                if matching_query:
                    name = matching_query.get("name")
                else:
                    name = f"Account {acct}"

            # Sync status & error tracking
            sync_info = None
            if acct in acct_to_query_name and acct_to_query_name[acct] in query_status_map:
                sync_info = query_status_map[acct_to_query_name[acct]]
            elif name in query_status_map:
                sync_info = query_status_map[name]

            sync_status = sync_info.get("status") if sync_info else None
            sync_error = sync_info.get("error") if sync_info else None
            query_id = sync_info.get("query_id") if sync_info else None
            if not query_id:
                matching_q = next((q for q in queries if q.get("name") in (name, acct)), None)
                if matching_q:
                    query_id = matching_q.get("query_id")

            usd_cash = round(usd_bal, 2)
            open_pos_val = round(open_positions_value_by_account.get(acct, 0.0), 2)
            open_count = open_trades_count_by_account.get(acct, 0)
            trades_count = trades_count_by_account.get(acct, 0)

            # Total Equity Method: Cash + Open Trades Market Value (USD)
            total_usd_equity = round(usd_cash + open_pos_val, 2)
            risk_1pct_usd = round(total_usd_equity * 0.01, 2)

            accounts_data.append({
                "account_id": acct,
                "name": name,
                "query_id": query_id,
                "sync_status": sync_status,
                "sync_error": sync_error,
                "usd_balance": usd_cash,
                "cad_balance": round(cad_bal, 2),
                "open_positions_value": open_pos_val,
                "open_trades_count": open_count,
                "trades_count": trades_count,
                "total_usd_equity": total_usd_equity,
                "risk_1pct_usd": risk_1pct_usd,
                "updated_at": updated_at,
            })

        total_usd_cash = round(sum(a["usd_balance"] for a in accounts_data), 2)
        total_cad_cash = round(sum(a["cad_balance"] for a in accounts_data), 2)
        total_open_positions_val = round(sum(a["open_positions_value"] for a in accounts_data), 2)
        total_usd_equity = round(total_usd_cash + total_open_positions_val, 2)
        total_risk_1pct = round(total_usd_equity * 0.01, 2)

        return {
            "accounts": accounts_data,
            "total_usd_balance": total_usd_cash,
            "total_cad_balance": total_cad_cash,
            "total_open_positions_value": total_open_positions_val,
            "total_usd_equity": total_usd_equity,
            "total_risk_1pct_usd": total_risk_1pct,
        }

    def update_account_balance(self, account_id: str, usd_balance: Optional[float] = None,
                               cad_balance: Optional[float] = None,
                               name: Optional[str] = None) -> Dict[str, Any]:
        """Update or insert USD and/or CAD cash balances, and optional friendly name for an account."""
        account_id = str(account_id).strip()
        if not account_id:
            raise ValueError("Account ID is required")
        if name is not None:
            cfg = self._load_flex_config()
            aliases = cfg.get("account_aliases") or {}
            cleaned_name = name.strip()
            if cleaned_name:
                aliases[account_id] = cleaned_name
            else:
                aliases.pop(account_id, None)
            cfg["account_aliases"] = aliases
            os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)

        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            if usd_balance is not None:
                conn.execute(
                    """INSERT INTO account_balances (account_id, currency, cash_balance, updated_at)
                       VALUES (?, 'USD', ?, ?)
                       ON CONFLICT(account_id, currency) DO UPDATE SET
                           cash_balance = excluded.cash_balance,
                           updated_at = excluded.updated_at""",
                    [account_id, float(usd_balance), now],
                )
            if cad_balance is not None:
                conn.execute(
                    """INSERT INTO account_balances (account_id, currency, cash_balance, updated_at)
                       VALUES (?, 'CAD', ?, ?)
                       ON CONFLICT(account_id, currency) DO UPDATE SET
                           cash_balance = excluded.cash_balance,
                           updated_at = excluded.updated_at""",
                    [account_id, float(cad_balance), now],
                )
        return self.get_account_balances()

    def update_notes(self, trade_id: str, notes: str, tags: Optional[List[str]] = None,
                     initial_stop: Optional[float] = None, mistakes: str = "") -> Dict[str, Any]:
        clean_tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
        now = datetime.now().isoformat(timespec="seconds")
        with self._write_lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO trade_notes (trade_id, notes, mistakes, tags, initial_stop, updated_at) VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(trade_id) DO UPDATE SET notes = excluded.notes, mistakes = excluded.mistakes,
                   tags = excluded.tags, initial_stop = excluded.initial_stop, updated_at = excluded.updated_at""",
                [trade_id, notes or "", mistakes or "", json.dumps(clean_tags), initial_stop, now],
            )
        return {
            "trade_id": trade_id,
            "notes": notes or "",
            "mistakes": mistakes or "",
            "tags": clean_tags,
            "initial_stop": initial_stop,
            "notes_updated_at": now,
        }




journal_service = JournalService()
