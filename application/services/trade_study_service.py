import os
import re
import json
import uuid
import logging
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse, parse_qs

import requests

from application.services.config import config_service

logger = logging.getLogger("pivottrader.trade_study")

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(REPO_ROOT, "data")
TRADES_FILE_PATH = os.path.join(DATA_DIR, "trade_studies.json")
INTRADAY_CACHE_DIR = os.path.join(DATA_DIR, "study_intraday")

ET_TZ = ZoneInfo("America/New_York")

SETUP_CATEGORIES = [
    "PB LONG",
    "PB SHORT",
    "BO",
    "EP",
    "PS",
    "PL",
    "BD",
    "HEDGE",
    "OTHER",
]

SHORT_SETUPS = {"PB SHORT", "PS", "BD"}


def parse_timestamp_to_seconds(ts: Any) -> int:
    """
    Parse a video timestamp like '1:04:59', '29:18', '1h4m59s', or '3899' into integer seconds.
    """
    if ts is None or ts == "":
        return 0
    if isinstance(ts, (int, float)):
        return max(0, int(ts))

    s = str(ts).strip().lower()
    if not s:
        return 0

    if s.isdigit():
        return int(s)

    # Handle HH:MM:SS or MM:SS
    if ":" in s:
        parts = s.split(":")
        try:
            nums = [int(p) for p in parts]
            if len(nums) == 2:
                return max(0, nums[0] * 60 + nums[1])
            if len(nums) == 3:
                return max(0, nums[0] * 3600 + nums[1] * 60 + nums[2])
        except ValueError:
            pass

    # Handle 1h4m59s style
    m = re.match(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$", s)
    if m and any(m.groups()):
        h = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        sec = int(m.group(3) or 0)
        return max(0, h * 3600 + mins * 60 + sec)

    return 0


def format_seconds_to_timestamp(seconds: int) -> str:
    """Format integer seconds into MM:SS or H:MM:SS."""
    sec = max(0, int(seconds or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def extract_youtube_info(url: Optional[str]) -> Tuple[Optional[str], int]:
    """
    Extract (youtube_video_id, timestamp_seconds) from common YouTube URL formats.
    """
    if not url or not isinstance(url, str):
        return None, 0
    raw = url.strip()
    if not raw:
        return None, 0

    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
        qs = parse_qs(parsed.query)
        ts_val = (qs.get("t") or qs.get("start") or [None])[0]
        ts_seconds = parse_timestamp_to_seconds(ts_val) if ts_val else 0

        video_id = None
        if "youtu.be" in host:
            video_id = parsed.path.lstrip("/").split("/")[0] or None
        elif "youtube.com" in host or "youtube-nocookie.com" in host:
            if parsed.path.startswith("/watch"):
                video_id = (qs.get("v") or [None])[0]
            elif parsed.path.startswith(("/embed/", "/live/", "/shorts/")):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) >= 2:
                    video_id = parts[1]
        return video_id, ts_seconds
    except Exception:
        return None, 0


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return round(f, 4)
    except (TypeError, ValueError):
        return None


def _compute_trade_metrics(trade: Dict[str, Any]) -> Dict[str, Any]:
    """Compute derived stats (risk_pct, gain_pct, r_multiple, hold_days, video_id)."""
    direction = (trade.get("direction") or "").upper()
    setup_type = (trade.get("setup_type") or "OTHER").upper()
    if direction not in ("LONG", "SHORT"):
        direction = "SHORT" if setup_type in SHORT_SETUPS else "LONG"
    trade["direction"] = direction

    entry_price = _safe_float(trade.get("entry_price"))
    stop_price = _safe_float(trade.get("stop_price"))
    exit_price = _safe_float(trade.get("exit_price"))

    trade["entry_price"] = entry_price
    trade["stop_price"] = stop_price
    trade["exit_price"] = exit_price

    risk_pct = None
    if entry_price and stop_price and entry_price > 0:
        risk_pct = round(abs(entry_price - stop_price) / entry_price * 100.0, 2)
    trade["risk_pct"] = risk_pct

    gain_pct = None
    if entry_price and exit_price and entry_price > 0:
        if direction == "SHORT":
            gain_pct = round((entry_price - exit_price) / entry_price * 100.0, 2)
        else:
            gain_pct = round((exit_price - entry_price) / entry_price * 100.0, 2)
    trade["gain_pct"] = gain_pct

    r_multiple = None
    if gain_pct is not None and risk_pct and risk_pct > 0:
        r_multiple = round(gain_pct / risk_pct, 2)
    trade["r_multiple"] = r_multiple

    hold_days = None
    entry_date_str = trade.get("entry_date")
    exit_date_str = trade.get("exit_date")
    if entry_date_str and exit_date_str:
        try:
            d1 = date.fromisoformat(str(entry_date_str)[:10])
            d2 = date.fromisoformat(str(exit_date_str)[:10])
            hold_days = max(0, (d2 - d1).days)
        except ValueError:
            pass
    trade["hold_days"] = hold_days

    vid_id, url_ts = extract_youtube_info(trade.get("video_url"))
    trade["video_id"] = vid_id

    raw_ts = trade.get("video_timestamp")
    if raw_ts:
        sec = parse_timestamp_to_seconds(raw_ts)
        trade["video_seconds"] = sec
        trade["video_timestamp"] = format_seconds_to_timestamp(sec)
    elif url_ts > 0:
        trade["video_seconds"] = url_ts
        trade["video_timestamp"] = format_seconds_to_timestamp(url_ts)
    else:
        trade["video_seconds"] = int(trade.get("video_seconds") or 0)
        trade["video_timestamp"] = (
            format_seconds_to_timestamp(trade["video_seconds"])
            if trade["video_seconds"] > 0
            else ""
        )

    return trade


class TradeStudyService:
    def __init__(
        self,
        file_path: str = TRADES_FILE_PATH,
        cache_dir: str = INTRADAY_CACHE_DIR,
    ):
        self.file_path = file_path
        self.cache_dir = cache_dir
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        os.makedirs(self.cache_dir, exist_ok=True)
        if not os.path.exists(self.file_path):
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump([], f, indent=2)

    def _load_trades(self) -> List[Dict[str, Any]]:
        self._ensure_storage()
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            logger.error(f"Failed to read {self.file_path}: {e}")
            return []

    def _save_trades(self, trades: List[Dict[str, Any]]) -> None:
        self._ensure_storage()
        tmp_path = f"{self.file_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(trades, f, indent=2)
        os.replace(tmp_path, self.file_path)

    def _resolve_market_regime(self, entry_date: str) -> Optional[str]:
        try:
            from application.services.saved_trades_service import saved_trades_service
            return saved_trades_service.resolve_market_regime(entry_date)
        except Exception:
            return None

    # ----------------- Alpaca Config Helpers -----------------

    def get_alpaca_credentials(self) -> Tuple[Optional[str], Optional[str]]:
        api_key = (
            os.environ.get("ALPACA_API_KEY")
            or os.environ.get("APCA_API_KEY_ID")
            or config_service.get("provider.alpaca.api_key")
        )
        api_secret = (
            os.environ.get("ALPACA_API_SECRET")
            or os.environ.get("APCA_API_SECRET_KEY")
            or config_service.get("provider.alpaca.api_secret")
        )
        if api_key and api_secret:
            return str(api_key).strip(), str(api_secret).strip()
        return None, None

    def get_alpaca_status(self) -> Dict[str, Any]:
        api_key, api_secret = self.get_alpaca_credentials()
        configured = bool(api_key and api_secret)
        masked = ""
        if api_key:
            masked = f"{api_key[:4]}...{api_key[-4:]}" if len(api_key) > 8 else "****"
        return {
            "configured": configured,
            "masked_key": masked,
            "source": "env"
            if (os.environ.get("ALPACA_API_KEY") or os.environ.get("APCA_API_KEY_ID"))
            else ("config" if configured else "none"),
        }

    def save_alpaca_credentials(self, api_key: str, api_secret: str) -> Dict[str, Any]:
        raw = config_service.load_config_raw(config_service.config_path)
        if "provider" not in raw or not isinstance(raw["provider"], dict):
            raw["provider"] = {}
        raw["provider"]["alpaca"] = {
            "api_key": api_key.strip(),
            "api_secret": api_secret.strip(),
        }
        config_service.save_config_raw(raw, config_service.config_path)
        return self.get_alpaca_status()

    # ----------------- Trade CRUD -----------------

    def list_trades(self) -> List[Dict[str, Any]]:
        trades = self._load_trades()
        result = [_compute_trade_metrics(dict(t)) for t in trades]
        result.sort(
            key=lambda x: (x.get("entry_date") or "", x.get("created_at") or ""),
            reverse=True,
        )
        return result

    def get_trade(self, trade_id: str) -> Optional[Dict[str, Any]]:
        for t in self._load_trades():
            if t.get("id") == trade_id:
                return _compute_trade_metrics(dict(t))
        return None

    def create_trade(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        trades = self._load_trades()
        now_iso = datetime.now(timezone.utc).isoformat()

        symbol = str(payload.get("symbol") or "").strip().upper()
        if not symbol:
            raise ValueError("Symbol is required")
        entry_date = str(payload.get("entry_date") or "").strip()[:10]
        if not entry_date:
            raise ValueError("Entry date is required")

        traded_symbol = str(payload.get("traded_symbol") or "").strip().upper() or None
        setup_type = str(payload.get("setup_type") or "BO").strip().upper()
        direction = str(payload.get("direction") or "").strip().upper()
        if direction not in ("LONG", "SHORT"):
            direction = "SHORT" if setup_type in SHORT_SETUPS else "LONG"

        video_url = str(payload.get("video_url") or "").strip() or None
        video_timestamp = str(payload.get("video_timestamp") or "").strip()

        # Build initial timeline entries
        timeline: List[Dict[str, Any]] = []
        raw_timeline = payload.get("timeline")
        if isinstance(raw_timeline, list):
            for item in raw_timeline:
                if isinstance(item, dict) and str(item.get("text") or "").strip():
                    sec = parse_timestamp_to_seconds(
                        item.get("timestamp") or item.get("seconds")
                    )
                    timeline.append(
                        {
                            "id": item.get("id") or str(uuid.uuid4()),
                            "date": str(item.get("date") or entry_date)[:10],
                            "timestamp": format_seconds_to_timestamp(sec),
                            "seconds": sec,
                            "ticker": str(item.get("ticker") or symbol).strip().upper(),
                            "text": str(item.get("text")).strip(),
                            "video_url": item.get("video_url") or video_url,
                        }
                    )

        initial_quote = str(payload.get("initial_quote") or "").strip()
        if initial_quote:
            _, url_sec = extract_youtube_info(video_url)
            sec = parse_timestamp_to_seconds(video_timestamp) if video_timestamp else url_sec
            timeline.append(
                {
                    "id": str(uuid.uuid4()),
                    "date": entry_date,
                    "timestamp": format_seconds_to_timestamp(sec),
                    "seconds": sec,
                    "ticker": traded_symbol or symbol,
                    "text": initial_quote,
                    "video_url": video_url,
                }
            )

        # Normalize executions list
        executions: List[Dict[str, Any]] = []
        raw_execs = payload.get("executions")
        if isinstance(raw_execs, list):
            for ex in raw_execs:
                if isinstance(ex, dict) and ex.get("type"):
                    executions.append(
                        {
                            "id": ex.get("id") or str(uuid.uuid4()),
                            "type": str(ex.get("type")).upper(),
                            "date": str(ex.get("date") or entry_date)[:10],
                            "time": str(ex.get("time") or "").strip(),
                            "price": _safe_float(ex.get("price")),
                            "note": str(ex.get("note") or "").strip(),
                        }
                    )

        trade: Dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "symbol": symbol,
            "traded_symbol": traded_symbol,
            "trader": str(payload.get("trader") or "Martin Luk").strip(),
            "setup_type": setup_type,
            "direction": direction,
            "entry_date": entry_date,
            "entry_time": str(payload.get("entry_time") or "").strip(),
            "entry_price": _safe_float(payload.get("entry_price")),
            "stop_price": _safe_float(payload.get("stop_price")),
            "exit_date": str(payload.get("exit_date") or "").strip()[:10] or None,
            "exit_price": _safe_float(payload.get("exit_price")),
            "status": str(payload.get("status") or ("CLOSED" if payload.get("exit_price") else "OPEN")).upper(),
            "study_status": str(payload.get("study_status") or "UNSEEN").upper(),
            "saved": bool(payload.get("saved", False)),
            "video_url": video_url,
            "video_timestamp": video_timestamp,
            "notes": str(payload.get("notes") or ""),
            "executions": executions,
            "timeline": timeline,
            "market_regime": payload.get("market_regime") or self._resolve_market_regime(entry_date),
            "created_at": now_iso,
            "updated_at": now_iso,
        }

        trade = _compute_trade_metrics(trade)
        trades.append(trade)
        self._save_trades(trades)
        return trade

    def update_trade(self, trade_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        trades = self._load_trades()
        for idx, t in enumerate(trades):
            if t.get("id") == trade_id:
                updatable_fields = [
                    "symbol",
                    "traded_symbol",
                    "trader",
                    "setup_type",
                    "direction",
                    "entry_date",
                    "entry_time",
                    "entry_price",
                    "stop_price",
                    "exit_date",
                    "exit_price",
                    "status",
                    "study_status",
                    "saved",
                    "video_url",
                    "video_timestamp",
                    "notes",
                    "executions",
                    "timeline",
                    "market_regime",
                ]
                for field in updatable_fields:
                    if field in payload and payload[field] is not None:
                        val = payload[field]
                        if field in ("symbol", "setup_type", "direction", "status", "study_status"):
                            val = str(val).strip().upper()
                        elif field == "traded_symbol":
                            val = str(val).strip().upper() or None
                        elif field in ("entry_date", "exit_date"):
                            val = str(val).strip()[:10] or None
                        elif field == "video_url":
                            val = str(val).strip() or None
                        t[field] = val
                    elif field in payload and payload[field] is None:
                        if field in ("traded_symbol", "exit_date", "exit_price", "entry_price", "stop_price", "video_url"):
                            t[field] = None

                if "entry_date" in payload and payload["entry_date"]:
                    t["market_regime"] = self._resolve_market_regime(t["entry_date"])

                t["updated_at"] = datetime.now(timezone.utc).isoformat()
                t = _compute_trade_metrics(t)
                trades[idx] = t
                self._save_trades(trades)
                return t
        return None

    def delete_trade(self, trade_id: str) -> bool:
        trades = self._load_trades()
        new_trades = [t for t in trades if t.get("id") != trade_id]
        if len(new_trades) == len(trades):
            return False
        self._save_trades(new_trades)
        return True

    def add_timeline_note(self, trade_id: str, note_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        trades = self._load_trades()
        for idx, t in enumerate(trades):
            if t.get("id") == trade_id:
                text = str(note_payload.get("text") or "").strip()
                if not text:
                    raise ValueError("Note text is required")
                sec = parse_timestamp_to_seconds(
                    note_payload.get("timestamp") or note_payload.get("seconds")
                )
                entry = {
                    "id": str(uuid.uuid4()),
                    "date": str(note_payload.get("date") or t.get("entry_date") or "")[:10],
                    "timestamp": format_seconds_to_timestamp(sec),
                    "seconds": sec,
                    "ticker": str(note_payload.get("ticker") or t.get("symbol") or "").strip().upper(),
                    "text": text,
                    "video_url": str(note_payload.get("video_url") or "").strip() or t.get("video_url"),
                }
                timeline = t.get("timeline")
                if not isinstance(timeline, list):
                    timeline = []
                timeline.append(entry)
                timeline.sort(key=lambda x: (x.get("date") or "", int(x.get("seconds") or 0)))
                t["timeline"] = timeline
                t["updated_at"] = datetime.now(timezone.utc).isoformat()
                trades[idx] = _compute_trade_metrics(t)
                self._save_trades(trades)
                return trades[idx]
        return None

    def delete_timeline_note(self, trade_id: str, note_id: str) -> Optional[Dict[str, Any]]:
        trades = self._load_trades()
        for idx, t in enumerate(trades):
            if t.get("id") == trade_id:
                timeline = t.get("timeline") or []
                t["timeline"] = [n for n in timeline if n.get("id") != note_id]
                t["updated_at"] = datetime.now(timezone.utc).isoformat()
                trades[idx] = _compute_trade_metrics(t)
                self._save_trades(trades)
                return trades[idx]
        return None

    # ----------------- IBKR Journal Auto-Sync -----------------

    @staticmethod
    def _map_journal_setup_type(tags: Optional[List[str]], direction: str) -> str:
        is_short = (direction or "LONG").upper() == "SHORT"
        if isinstance(tags, list):
            joined = " ".join(str(x).upper() for x in tags if x)
            if "EPISODIC" in joined or " EP" in f" {joined}":
                return "EP"
            if "PULLBACK" in joined or "PB" in joined:
                return "PB SHORT" if is_short else "PB LONG"
            if "PARABOLIC" in joined:
                return "PS" if is_short else "PL"
            if "BREAKDOWN" in joined or "BD" in joined:
                return "BD"
            if "HEDGE" in joined:
                return "HEDGE"
            if "BREAKOUT" in joined or "BO" in joined or "VCP" in joined or "ORB" in joined:
                return "BO"
        return "PB SHORT" if is_short else "BO"

    @staticmethod
    def _map_journal_executions(raw_execs: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        mapped: List[Dict[str, Any]] = []
        if not isinstance(raw_execs, list):
            return mapped
        for ex in raw_execs:
            action = str(ex.get("action") or "").upper()
            if action not in ("ADD", "TRIM", "EXIT"):
                continue
            dt_str = str(ex.get("date_time") or "")
            ex_date = dt_str[:10] if len(dt_str) >= 10 else ""
            ex_time = dt_str[11:16] if len(dt_str) >= 16 else ""
            qty = ex.get("quantity")
            note = f"{int(qty) if qty and float(qty).is_integer() else qty} sh" if qty else ""
            mapped.append(
                {
                    "id": str(ex.get("exec_id") or uuid.uuid4()),
                    "type": action,
                    "date": ex_date,
                    "time": ex_time,
                    "price": _safe_float(ex.get("price")),
                    "note": note,
                }
            )
        return mapped

    def sync_from_journal_trades(
        self,
        journal_trades: List[Dict[str, Any]],
        trader_label: str = "My Trades",
    ) -> Dict[str, int]:
        """
        Idempotently import/update IBKR Journal round-trip trades into Trade Study
        under the given style/trader label (default: 'My Trades').
        Preserves user study_status, saved, notes, video_url, and timeline on existing trades.
        """
        trades = self._load_trades()
        by_journal_id: Dict[str, int] = {}
        for idx, t in enumerate(trades):
            jid = t.get("journal_trade_id")
            if jid:
                by_journal_id[jid] = idx

        now_iso = datetime.now(timezone.utc).isoformat()
        added = 0
        updated = 0

        for jt in journal_trades:
            jid = jt.get("id")
            symbol = str(jt.get("symbol") or "").strip().upper()
            open_date = str(jt.get("open_date") or "").strip()[:10]
            if not jid or not symbol or not open_date:
                continue

            direction = str(jt.get("direction") or "LONG").strip().upper()
            if direction not in ("LONG", "SHORT"):
                direction = "LONG"

            open_dt = str(jt.get("open_datetime") or "")
            entry_time = open_dt[11:16] if len(open_dt) >= 16 else ""
            close_date = str(jt.get("close_date") or "").strip()[:10] or None
            status = str(jt.get("status") or ("CLOSED" if close_date else "OPEN")).strip().upper()
            entry_price = _safe_float(jt.get("avg_entry"))
            exit_price = _safe_float(jt.get("avg_exit"))
            stop_price = _safe_float(jt.get("initial_stop"))
            executions = self._map_journal_executions(jt.get("executions"))
            setup_type = self._map_journal_setup_type(jt.get("tags"), direction)

            notes_parts = []
            if jt.get("notes"):
                notes_parts.append(str(jt["notes"]).strip())
            if jt.get("mistakes"):
                notes_parts.append(f"Mistakes: {str(jt['mistakes']).strip()}")
            combined_notes = "\n\n".join(p for p in notes_parts if p)

            if jid in by_journal_id:
                idx = by_journal_id[jid]
                existing = trades[idx]
                changed = False
                for k, v in (
                    ("entry_price", entry_price),
                    ("exit_date", close_date),
                    ("exit_price", exit_price),
                    ("status", status),
                    ("executions", executions),
                ):
                    if existing.get(k) != v:
                        existing[k] = v
                        changed = True
                if stop_price is not None and existing.get("stop_price") is None:
                    existing["stop_price"] = stop_price
                    changed = True
                if combined_notes and not (existing.get("notes") or "").strip():
                    existing["notes"] = combined_notes
                    changed = True
                if changed:
                    existing["updated_at"] = now_iso
                    trades[idx] = _compute_trade_metrics(existing)
                    updated += 1
            else:
                record: Dict[str, Any] = {
                    "id": str(uuid.uuid4()),
                    "journal_trade_id": jid,
                    "symbol": symbol,
                    "traded_symbol": None,
                    "trader": trader_label,
                    "setup_type": setup_type,
                    "direction": direction,
                    "entry_date": open_date,
                    "entry_time": entry_time,
                    "entry_price": entry_price,
                    "stop_price": stop_price,
                    "exit_date": close_date,
                    "exit_price": exit_price,
                    "status": status,
                    "study_status": "UNSEEN",
                    "saved": False,
                    "video_url": None,
                    "video_timestamp": "",
                    "notes": combined_notes,
                    "executions": executions,
                    "timeline": [],
                    "market_regime": self._resolve_market_regime(open_date),
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                trades.append(_compute_trade_metrics(record))
                by_journal_id[jid] = len(trades) - 1
                added += 1

        if added > 0 or updated > 0:
            self._save_trades(trades)

        total_my = sum(1 for t in trades if (t.get("trader") or "").strip() == trader_label)
        return {"added": added, "updated": updated, "total_my_trades": total_my}

    # ----------------- Bars Fetching & Caching -----------------

    def _cache_path(self, symbol: str, entry_date: str, timeframe: str) -> str:
        safe_sym = re.sub(r"[^A-Z0-9._-]", "", symbol.upper())
        safe_date = re.sub(r"[^0-9-]", "", entry_date[:10])
        return os.path.join(self.cache_dir, f"{safe_sym}_{safe_date}_{timeframe}.json")

    def _fetch_alpaca_bars(
        self,
        symbol: str,
        start_dt: datetime,
        end_dt: datetime,
        timeframe: str,
        rth_only: bool = True,
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """
        Fetch split-adjusted SIP historical bars from Alpaca v2 Market Data REST API.
        Supports timeframes: '5m', '30m', 'daily'.
        """
        api_key, api_secret = self.get_alpaca_credentials()
        if not api_key or not api_secret:
            return [], "alpaca_not_configured"

        tf_map = {"5m": "5Min", "30m": "30Min", "daily": "1Day"}
        alpaca_tf = tf_map.get(timeframe)
        if not alpaca_tf:
            return [], f"unsupported_timeframe:{timeframe}"

        # Respect Alpaca free-tier SIP rule: bars must be older than 15 minutes
        now_utc = datetime.now(timezone.utc)
        safe_end = min(end_dt, now_utc - timedelta(minutes=16))
        if safe_end <= start_dt:
            return [], "end_before_start"

        url = f"https://data.alpaca.markets/v2/stocks/{symbol.upper()}/bars"
        headers = {
            "APCA-API-KEY-ID": api_key,
            "APCA-API-SECRET-KEY": api_secret,
            "Accept": "application/json",
        }
        params: Dict[str, Any] = {
            "timeframe": alpaca_tf,
            "start": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": safe_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "adjustment": "split",
            "feed": "sip",
            "limit": 10000,
            "sort": "asc",
        }

        all_bars: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        pages = 0

        try:
            while pages < 10:
                if page_token:
                    params["page_token"] = page_token
                resp = requests.get(url, headers=headers, params=params, timeout=15)
                if resp.status_code in (401, 403):
                    return [], f"alpaca_auth_error:{resp.status_code}"
                if resp.status_code != 200:
                    return [], f"alpaca_http_{resp.status_code}:{resp.text[:160]}"

                body = resp.json()
                raw_bars = body.get("bars") or []
                for b in raw_bars:
                    ts_str = b.get("t")
                    if not ts_str:
                        continue
                    dt_utc = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    dt_et = dt_utc.astimezone(ET_TZ)

                    if timeframe != "daily" and rth_only:
                        hm = dt_et.hour * 60 + dt_et.minute
                        # Regular US market hours: 09:30 to 15:55/15:59 ET
                        if hm < 9 * 60 + 30 or hm >= 16 * 60:
                            continue

                    if timeframe == "daily":
                        all_bars.append(
                            {
                                "date": dt_et.strftime("%Y-%m-%d"),
                                "open": round(float(b["o"]), 4),
                                "high": round(float(b["h"]), 4),
                                "low": round(float(b["l"]), 4),
                                "close": round(float(b["c"]), 4),
                                "volume": int(b.get("v") or 0),
                            }
                        )
                    else:
                        # Store ET wall-clock as pseudo-UTC epoch seconds for clean Lightweight Charts display
                        et_naive_ts = int(
                            datetime(
                                dt_et.year,
                                dt_et.month,
                                dt_et.day,
                                dt_et.hour,
                                dt_et.minute,
                                0,
                                tzinfo=timezone.utc,
                            ).timestamp()
                        )
                        all_bars.append(
                            {
                                "time": et_naive_ts,
                                "ts_et": dt_et.strftime("%Y-%m-%d %H:%M"),
                                "date": dt_et.strftime("%Y-%m-%d"),
                                "open": round(float(b["o"]), 4),
                                "high": round(float(b["h"]), 4),
                                "low": round(float(b["l"]), 4),
                                "close": round(float(b["c"]), 4),
                                "volume": int(b.get("v") or 0),
                                "vwap": round(float(b["vw"]), 4) if b.get("vw") is not None else None,
                            }
                        )

                page_token = body.get("next_page_token")
                pages += 1
                if not page_token:
                    break
        except Exception as e:
            logger.warning(f"Alpaca fetch failed for {symbol} ({timeframe}): {e}")
            return [], f"alpaca_exception:{e}"

        return all_bars, None

    def _fetch_yfinance_intraday_bars(
        self,
        symbol: str,
        start_dt: datetime,
        end_dt: datetime,
        timeframe: str,
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """Fallback intraday fetcher using yfinance (last ~59 days only)."""
        try:
            import yfinance as yf
        except ImportError:
            return [], "yfinance_not_installed"

        now_utc = datetime.now(timezone.utc)
        if (now_utc - start_dt).days > 59:
            return [], "yfinance_60d_limit"

        interval = "5m" if timeframe == "5m" else "30m"
        try:
            df = yf.Ticker(symbol.upper()).history(
                start=start_dt.strftime("%Y-%m-%d"),
                end=(end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
                interval=interval,
                auto_adjust=False,
                prepost=False,
            )
            if df is None or df.empty:
                return [], "yfinance_empty"

            bars: List[Dict[str, Any]] = []
            for idx_ts, row in df.iterrows():
                dt = idx_ts.to_pydatetime()
                if dt.tzinfo is None:
                    dt_et = dt.replace(tzinfo=ET_TZ)
                else:
                    dt_et = dt.astimezone(ET_TZ)

                hm = dt_et.hour * 60 + dt_et.minute
                if hm < 9 * 60 + 30 or hm >= 16 * 60:
                    continue

                et_naive_ts = int(
                    datetime(
                        dt_et.year,
                        dt_et.month,
                        dt_et.day,
                        dt_et.hour,
                        dt_et.minute,
                        0,
                        tzinfo=timezone.utc,
                    ).timestamp()
                )
                bars.append(
                    {
                        "time": et_naive_ts,
                        "ts_et": dt_et.strftime("%Y-%m-%d %H:%M"),
                        "date": dt_et.strftime("%Y-%m-%d"),
                        "open": round(float(row["Open"]), 4),
                        "high": round(float(row["High"]), 4),
                        "low": round(float(row["Low"]), 4),
                        "close": round(float(row["Close"]), 4),
                        "volume": int(row["Volume"] or 0),
                    }
                )
            return bars, None
        except Exception as e:
            logger.warning(f"yfinance intraday fetch failed for {symbol} ({timeframe}): {e}")
            return [], f"yfinance_error:{e}"

    def get_intraday_bars(
        self,
        symbol: str,
        entry_date: str,
        timeframe: str = "5m",
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """
        Return cached or freshly fetched 5m or 30m bars around entry_date.
        Primary: Alpaca (SIP, back to 2016). Fallback: yfinance (last 60 days).
        """
        sym = symbol.strip().upper()
        tf = timeframe.lower()
        if tf not in ("5m", "30m"):
            raise ValueError("Intraday timeframe must be '5m' or '30m'")

        try:
            anchor = date.fromisoformat(entry_date[:10])
        except ValueError:
            raise ValueError(f"Invalid entry_date: {entry_date}")

        cache_file = self._cache_path(sym, anchor.isoformat(), tf)
        if not force_refresh and os.path.exists(cache_file):
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                    if cached.get("bars"):
                        cached["cached"] = True
                        return cached
            except Exception:
                pass

        # Window around anchor date
        if tf == "5m":
            start_d = anchor - timedelta(days=7)
            end_d = anchor + timedelta(days=7)
        else:
            start_d = anchor - timedelta(days=28)
            end_d = anchor + timedelta(days=18)

        start_dt = datetime(start_d.year, start_d.month, start_d.day, 0, 0, tzinfo=timezone.utc)
        end_dt = datetime(end_d.year, end_d.month, end_d.day, 23, 59, tzinfo=timezone.utc)

        bars, alpaca_err = self._fetch_alpaca_bars(sym, start_dt, end_dt, tf)
        source = "alpaca_sip" if bars else "none"
        err_msg = alpaca_err

        if not bars:
            yf_bars, yf_err = self._fetch_yfinance_intraday_bars(sym, start_dt, end_dt, tf)
            if yf_bars:
                bars = yf_bars
                source = "yfinance"
                err_msg = None
            else:
                err_msg = alpaca_err or yf_err

        alpaca_configured = bool(self.get_alpaca_credentials()[0])
        needs_alpaca_key = (not bars) and (not alpaca_configured)

        result = {
            "symbol": sym,
            "entry_date": anchor.isoformat(),
            "timeframe": tf,
            "source": source,
            "cached": False,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "bars": bars,
            "needs_alpaca_key": needs_alpaca_key,
            "error": None if bars else err_msg,
        }

        if bars:
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump(result, f)
            except Exception as e:
                logger.warning(f"Failed to write intraday cache {cache_file}: {e}")

        return result

    def get_daily_bars(
        self,
        symbol: str,
        entry_date: Optional[str] = None,
        limit: int = 400,
    ) -> Dict[str, Any]:
        """
        Fetch daily bars from DuckDB (read-only) first; if missing (e.g., ETF or delisted),
        fall back to Alpaca SIP or yfinance.
        """
        sym = symbol.strip().upper()
        try:
            from application.services.database import db_service
            with db_service.get_read_only_conn() as conn:
                rows = conn.execute(
                    """
                    SELECT date, open, high, low, close, volume
                    FROM daily_bars
                    WHERE symbol = ?
                    ORDER BY date ASC
                    """,
                    [sym],
                ).fetchall()
                if rows:
                    bars = [
                        {
                            "date": str(r[0])[:10],
                            "open": round(float(r[1]), 4),
                            "high": round(float(r[2]), 4),
                            "low": round(float(r[3]), 4),
                            "close": round(float(r[4]), 4),
                            "volume": int(r[5] or 0),
                        }
                        for r in rows
                    ]
                    if entry_date:
                        # Return a generous window around entry_date
                        try:
                            anchor = date.fromisoformat(entry_date[:10])
                            start_cut = (anchor - timedelta(days=365)).isoformat()
                            end_cut = (anchor + timedelta(days=180)).isoformat()
                            windowed = [b for b in bars if start_cut <= b["date"] <= end_cut]
                            if windowed:
                                bars = windowed
                        except ValueError:
                            pass
                    elif len(bars) > limit:
                        bars = bars[-limit:]
                    return {
                        "symbol": sym,
                        "timeframe": "daily",
                        "source": "duckdb",
                        "bars": bars,
                    }
        except Exception as e:
            logger.warning(f"DuckDB daily lookup failed for {sym}: {e}")

        # Fallback: Alpaca daily bars
        anchor = date.today()
        if entry_date:
            try:
                anchor = date.fromisoformat(entry_date[:10])
            except ValueError:
                pass
        start_dt = datetime(anchor.year - 1, anchor.month, anchor.day, 0, 0, tzinfo=timezone.utc)
        end_d = min(date.today(), anchor + timedelta(days=180))
        end_dt = datetime(end_d.year, end_d.month, end_d.day, 23, 59, tzinfo=timezone.utc)

        bars, _ = self._fetch_alpaca_bars(sym, start_dt, end_dt, "daily")
        if bars:
            return {"symbol": sym, "timeframe": "daily", "source": "alpaca_sip", "bars": bars}

        # Final fallback: yfinance daily
        try:
            import yfinance as yf
            df = yf.Ticker(sym).history(
                start=start_dt.strftime("%Y-%m-%d"),
                end=(end_d + timedelta(days=1)).strftime("%Y-%m-%d"),
                interval="1d",
                auto_adjust=True,
            )
            if df is not None and not df.empty:
                yf_bars = [
                    {
                        "date": idx_ts.strftime("%Y-%m-%d"),
                        "open": round(float(row["Open"]), 4),
                        "high": round(float(row["High"]), 4),
                        "low": round(float(row["Low"]), 4),
                        "close": round(float(row["Close"]), 4),
                        "volume": int(row["Volume"] or 0),
                    }
                    for idx_ts, row in df.iterrows()
                ]
                return {"symbol": sym, "timeframe": "daily", "source": "yfinance", "bars": yf_bars}
        except Exception as e:
            logger.warning(f"yfinance daily fallback failed for {sym}: {e}")

        return {"symbol": sym, "timeframe": "daily", "source": "none", "bars": []}


trade_study_service = TradeStudyService()
