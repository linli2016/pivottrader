import os
import duckdb
import pandas as pd
import time
import logging
from typing import Dict, Any, List, Optional
from collections import defaultdict
from .config import config_service
from application.engine.market_regime import get_qullamaggie_market_summary, get_qullamaggie_daily_lookup, clear_qullamaggie_cache, calculate_composite_market_light
from application.engine.market_pulse import get_market_pulse, clear_market_pulse_cache, calculate_market_pulse_history
from application.engine.expression import ScanExpressionEngine

import threading

logger = logging.getLogger(__name__)

COMPANY_DESCRIPTIONS: Dict[str, str] = {
    "AAPL": "Apple Inc. designs consumer electronics such as the iPhone, Mac, iPad, and Watch, along with its own software and semiconductors, and earns most of its revenue from iPhone sales, supplemented by Services, Wearables, and iPad.",
    "MSFT": "Microsoft Corporation develops, licenses, and supports a range of software products, services, devices, and solutions worldwide, including Azure cloud infrastructure, Microsoft 365, Windows, and gaming.",
    "GOOG": "Alphabet Inc. offers products and platforms in the United States, Europe, the Middle East, Africa, the Asia-Pacific, Canada, and Latin America. It operates through Google Services, Google Cloud, and Other Bets segments.",
    "GOOGL": "Alphabet Inc. offers products and platforms in the United States, Europe, the Middle East, Africa, the Asia-Pacific, Canada, and Latin America. It operates through Google Services, Google Cloud, and Other Bets segments.",
    "AMZN": "Amazon.com, Inc. focuses on retail sale of consumer products, advertising, and subscriptions through online and physical stores. It also manufactures and sells electronic devices and develops media content, operating the world's leading cloud platform AWS.",
    "NVDA": "NVIDIA Corporation provides graphics, computing and networking solutions. It operates in Compute & Networking and Graphics segments, pioneering accelerated computing to tackle challenges in AI, high performance computing, and gaming.",
    "META": "Meta Platforms, Inc. engages in the development of products that enable people to connect and share through mobile devices, personal computers, virtual reality headsets, and wearables worldwide.",
    "TSLA": "Tesla, Inc. designs, develops, manufactures, sells, and leases fully electric vehicles, energy generation and storage systems, and offers services related to its products and autonomous driving AI technologies.",
}


class RWLock:
    """Thread-safe reentrant Reader-Writer Lock."""
    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._readers = 0
        self._reader_threads = defaultdict(int)
        self._writers_waiting = 0
        self._writing = False
        self._writer_thread = None
        self._writer_count = 0

    def acquire_read(self):
        tid = threading.get_ident()
        with self._lock:
            if self._reader_threads[tid] > 0:
                self._reader_threads[tid] += 1
                self._readers += 1
                return
            while self._writing or self._writers_waiting > 0:
                self._cond.wait()
            self._reader_threads[tid] = 1
            self._readers += 1

    def release_read(self) -> int:
        tid = threading.get_ident()
        with self._lock:
            if tid in self._reader_threads:
                self._reader_threads[tid] -= 1
                if self._reader_threads[tid] == 0:
                    del self._reader_threads[tid]
            self._readers = max(0, self._readers - 1)
            readers_left = self._readers
            if self._readers == 0:
                self._cond.notify_all()
        return readers_left

    def get_readers_count(self) -> int:
        with self._lock:
            return self._readers

    def acquire_write(self):
        tid = threading.get_ident()
        with self._lock:
            if self._writer_thread == tid:
                self._writer_count += 1
                return
            self._writers_waiting += 1
            while self._writing or self._readers > 0:
                self._cond.wait()
            self._writers_waiting -= 1
            self._writing = True
            self._writer_thread = tid
            self._writer_count = 1

    def release_write(self):
        tid = threading.get_ident()
        with self._lock:
            if self._writer_thread == tid:
                self._writer_count -= 1
                if self._writer_count == 0:
                    self._writer_thread = None
                    self._writing = False
                    self._cond.notify_all()


class ReadConnectionContext:
    """Thread-safe cursor context manager that behaves as a DuckDB connection/cursor."""
    def __init__(self, service):
        self.service = service
        self.cursor = None
        self._acquired = False

    def __enter__(self):
        self.service._rwlock.acquire_read()
        self._acquired = True
        try:
            self.cursor = self.service._get_cursor()
            return self.cursor
        except Exception:
            remaining = self.service._rwlock.release_read()
            self._acquired = False
            if remaining == 0:
                self.service.close_connection()
            raise

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.cursor:
            try:
                self.cursor.close()
            except Exception:
                pass
            self.cursor = None
        if self._acquired:
            remaining = self.service._rwlock.release_read()
            self._acquired = False
            if remaining == 0:
                self.service.close_connection()

    def execute(self, *args, **kwargs):
        if not self._acquired:
            self.service._rwlock.acquire_read()
            self._acquired = True
        if not self.cursor:
            self.cursor = self.service._get_cursor()
        return self.cursor.execute(*args, **kwargs)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    def df(self):
        return self.cursor.df()

    @property
    def description(self):
        return self.cursor.description if self.cursor else []

    def register(self, view_name, python_object):
        if not self._acquired:
            self.service._rwlock.acquire_read()
            self._acquired = True
        if not self.cursor:
            self.cursor = self.service._get_cursor()
        return self.cursor.register(view_name, python_object)

    def unregister(self, view_name):
        if self.cursor:
            return self.cursor.unregister(view_name)

    def close(self):
        if self.cursor:
            try:
                self.cursor.close()
            except Exception:
                pass
            self.cursor = None
        if self._acquired:
            remaining = self.service._rwlock.release_read()
            self._acquired = False
            if remaining == 0:
                self.service.close_connection()


class WriteConnectionContext:
    """Thread-safe write cursor context manager serialized across threads."""
    def __init__(self, service):
        self.service = service
        self.conn = None
        self.cursor = None
        self._acquired = False

    def __enter__(self):
        self.service._rwlock.acquire_write()
        self._acquired = True
        try:
            self.service.close_connection()
            from application.database import DatabaseManager
            self.conn = DatabaseManager(self.service.get_db_path(), init_schema=False).get_connection()
            self.cursor = self.conn.cursor()
            return self.cursor
        except Exception:
            if self.conn:
                try:
                    self.conn.close()
                except Exception:
                    pass
                self.conn = None
            self.service._rwlock.release_write()
            self._acquired = False
            raise

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.cursor:
            try:
                self.cursor.close()
            except Exception:
                pass
            self.cursor = None
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        if self._acquired:
            self.service._rwlock.release_write()
            self._acquired = False

    def execute(self, *args, **kwargs):
        if not self._acquired:
            self.service._rwlock.acquire_write()
            self._acquired = True
        if not self.cursor:
            self.service.close_connection()
            from application.database import DatabaseManager
            self.conn = DatabaseManager(self.service.get_db_path(), init_schema=False).get_connection()
            self.cursor = self.conn.cursor()
        return self.cursor.execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        if not self._acquired:
            self.service._rwlock.acquire_write()
            self._acquired = True
        if not self.cursor:
            self.service.close_connection()
            from application.database import DatabaseManager
            self.conn = DatabaseManager(self.service.get_db_path(), init_schema=False).get_connection()
            self.cursor = self.conn.cursor()
        return self.cursor.executemany(*args, **kwargs)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    def df(self):
        return self.cursor.df()

    @property
    def description(self):
        return self.cursor.description if self.cursor else []

    def close(self):
        if self.cursor:
            try:
                self.cursor.close()
            except Exception:
                pass
            self.cursor = None
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        if self._acquired:
            self.service._rwlock.release_write()
            self._acquired = False


class DatabaseService:
    def __init__(self, config_service):
        self.config_service = config_service
        self._custom_db_path: Optional[str] = None
        self._market_monitor_cache: Dict[int, Dict[str, Any]] = {}
        self._cache_timestamp: float = 0.0
        self._conn = None
        self._conn_lock = threading.RLock()
        self._rwlock = RWLock()
        self._spy_daily_cache: Dict[Any, float] = {}
        self._spy_weekly_cache: Dict[Any, float] = {}
        self._spy_cache_loaded = False
        self._schema_ensured = False

    def close_connection(self):
        """Explicitly closes the active DuckDB connection to release file locks for external processes."""
        with self._conn_lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def _get_connection(self):
        with self._conn_lock:
            if self._conn is None:
                db_path = self.get_db_path()
                from application.database import check_database_safety
                check_database_safety(db_path)
                if not self._schema_ensured:
                    self.ensure_schema()
                if not os.path.exists(db_path):
                    conn = duckdb.connect(db_path)
                    conn.close()
                import time
                max_retries = 35
                for attempt in range(max_retries):
                    try:
                        self._conn = duckdb.connect(db_path, read_only=True)
                        break
                    except Exception as e:
                        err_msg = str(e).lower()
                        is_lock = any(k in err_msg for k in ["lock", "conflict", "held in", "temporarily unavailable", "different configuration", "resource temporarily unavailable"])
                        if is_lock and attempt < max_retries - 1:
                            time.sleep(0.05 + attempt * 0.02)
                        else:
                            raise
            return self._conn

    def _get_cursor(self):
        try:
            return self._get_connection().cursor()
        except Exception:
            with self._conn_lock:
                try:
                    if self._conn is not None:
                        self._conn.close()
                except Exception:
                    pass
                self._conn = None
            return self._get_connection().cursor()

    def ensure_schema(self):
        """Ensures that schema structures and column migrations are applied to db_path."""
        if self._schema_ensured:
            return
        try:
            db_path = self.get_db_path()
            from application.database import DatabaseManager, check_database_safety
            check_database_safety(db_path)
            DatabaseManager(db_path)
            self._schema_ensured = True
        except Exception as e:
            logger.warning(f"Could not auto-migrate schema in ensure_schema: {e}")

    def clear_caches(self):
        """Clears in-memory market monitor and regime caches."""
        self._market_monitor_cache.clear()
        self._cache_timestamp = 0.0
        self._spy_daily_cache.clear()
        self._spy_weekly_cache.clear()
        self._spy_cache_loaded = False
        clear_qullamaggie_cache()
        clear_market_pulse_cache()
        try:
            from application.services.cross_asset_service import cross_asset_service
            cross_asset_service.clear_cache()
            from application.services.leaderboard_service import LeaderboardService
            LeaderboardService.clear_cache()
            from application.services.group_radar_service import GroupRadarService
            GroupRadarService.clear_strength_cache()
        except Exception:
            pass

    def _ensure_spy_cache(self):
        """Caches SPY daily and weekly closes in memory for ultra-fast 0ms RS line joins."""
        if not self._spy_cache_loaded:
            with self._conn_lock:
                if not self._spy_cache_loaded:
                    try:
                        with self.get_read_only_conn() as conn:
                            # 1. Daily closes for SPY
                            daily_rows = conn.execute("""
                                SELECT date, close 
                                FROM daily_bars 
                                WHERE symbol = 'SPY' 
                                ORDER BY date ASC
                            """).fetchall()
                            self._spy_daily_cache = {
                                r[0]: float(r[1]) for r in daily_rows if r[0] and r[1] is not None
                            }
                            # 2. Weekly closes for SPY
                            weekly_rows = conn.execute("""
                                SELECT date_trunc('week', date)::DATE as week_start,
                                       LAST(close ORDER BY date ASC) as spy_close
                                FROM daily_bars
                                WHERE symbol = 'SPY'
                                GROUP BY week_start
                                ORDER BY week_start ASC
                            """).fetchall()
                            self._spy_weekly_cache = {
                                r[0]: float(r[1]) for r in weekly_rows if r[0] and r[1] is not None
                            }
                            self._spy_cache_loaded = True
                    except Exception as e:
                        logger.warning(f"Could not preload SPY cache: {e}")

    def get_available_trading_dates(self) -> List[str]:
        with self.get_read_only_conn() as conn:
            tables = conn.execute("SHOW TABLES").fetchall()
            table_names = [t[0] for t in tables]
            if "daily_bars" not in table_names:
                return []
            rows = conn.execute("""
                SELECT DISTINCT CAST(date AS VARCHAR) as dt 
                FROM daily_bars 
                WHERE date <= CURRENT_DATE
                ORDER BY dt DESC
            """).fetchall()
            return [r[0] for r in rows if r[0]]

    def get_db_path(self) -> str:
        if self._custom_db_path:
            return self._custom_db_path
        if self.config_service:
            try:
                cfg_path = getattr(self.config_service, "get_db_path", lambda: None)()
                if cfg_path and os.path.basename(cfg_path) != "data.db":
                    return cfg_path
            except Exception:
                pass
        env_db_path = os.environ.get("PIVOTTRADER_DB_PATH")
        if env_db_path:
            return env_db_path
        from application.database import is_test_environment
        if is_test_environment():
            try:
                from tests.test_db_helper import get_or_create_default_test_db
                return get_or_create_default_test_db()
            except Exception:
                pass
        config = self.config_service.load_config_raw()
        return config.get("database", {}).get("db_path", "data.db")

    def set_db_path(self, path: Optional[str] = None):
        """Set a custom DB path (used primarily for test isolation)."""
        self._rwlock.acquire_write()
        try:
            self.close_connection()
            self.clear_caches()
            self._custom_db_path = path
            self._schema_ensured = False
            if path:
                self.ensure_schema()
        finally:
            self._rwlock.release_write()

    def get_read_only_conn(self):
        """Returns a thread-safe read cursor context with zero connection setup overhead."""
        return ReadConnectionContext(self)

    def get_write_conn(self):
        """Returns a thread-safe write cursor context serialized across threads."""
        return WriteConnectionContext(self)


    def get_summary(self) -> Dict[str, Any]:
        with self.get_read_only_conn() as conn:
            # Check if tables exist
            tables = conn.execute("SHOW TABLES").fetchall()
            table_names = [t[0] for t in tables]
            
            summary = {
                "symbols_count": 0,
                "daily_bars_count": 0,
                "fundamentals_count": 0,
                "earliest_price_date": "N/A",
                "last_price_date": "N/A"
            }
            
            if "symbols" in table_names:
                summary["symbols_count"] = conn.execute("SELECT count(*) FROM symbols").fetchone()[0]
            if "daily_bars" in table_names:
                summary["daily_bars_count"] = conn.execute("SELECT count(*) FROM daily_bars").fetchone()[0]
                min_max_dates = conn.execute("SELECT min(date), max(date) FROM daily_bars").fetchone()
                if min_max_dates:
                    min_date, latest_date = min_max_dates
                    summary["earliest_price_date"] = min_date.strftime("%Y-%m-%d") if min_date else "N/A"
                    summary["last_price_date"] = latest_date.strftime("%Y-%m-%d") if latest_date else "N/A"
            if "quarterly_fundamentals" in table_names:
                summary["fundamentals_count"] = conn.execute("SELECT count(*) FROM quarterly_fundamentals").fetchone()[0]
                
            return summary

    def get_candidates(
        self,
        target_date: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        expression: Optional[str] = None,
        sort_by: Optional[str] = None,
        sort_order: Optional[str] = None,
        screener_id: Optional[str] = None,
        compute_forward: bool = True,
        compute_rs: bool = True,
        sector_ranks_cache: Optional[Dict[str, int]] = None
    ) -> List[Dict[str, Any]]:
        sc_config = None
        if screener_id:
            from application.services.setup_service import setup_service
            sc_config = setup_service.get_setup_by_id(screener_id)

        with self.get_read_only_conn() as conn:
            # Check if tables exist
            tables = conn.execute("SHOW TABLES").fetchall()
            table_names = [t[0] for t in tables]
            if "daily_bars" not in table_names:
                return []

            # 1. Resolve actual target date
            if target_date and str(target_date).strip().lower() != "latest":
                target_dt_input = str(target_date).strip()
                row = conn.execute("SELECT MAX(date) FROM daily_bars WHERE date <= CAST(? AS DATE)", [target_dt_input]).fetchone()
                if row and row[0]:
                    actual_date = row[0]
                    actual_date_str = actual_date.strftime("%Y-%m-%d") if hasattr(actual_date, "strftime") else str(actual_date)
                else:
                    actual_date_str = target_dt_input
            else:
                max_dt = conn.execute("SELECT MAX(date) FROM daily_bars").fetchone()[0]
                if not max_dt:
                    return []
                actual_date_str = max_dt.strftime("%Y-%m-%d") if hasattr(max_dt, "strftime") else str(max_dt)

            # Build dynamic WHERE clauses based on filters or expression
            where_clauses = [
                "db.date = (SELECT val FROM target_date_const)",
                "db.rs_score IS NOT NULL",
                "(s.asset_type IS NULL OR (UPPER(s.asset_type) != 'ETF' AND UPPER(s.asset_type) NOT LIKE '%ETF%'))",
                "(s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')"
            ]
            params = [actual_date_str]

            f = filters or {}
            raw_expr = (expression or "").strip()
            if not raw_expr and sc_config and sc_config.get("expression"):
                raw_expr = str(sc_config["expression"]).strip()
            if not raw_expr and isinstance(f, dict) and f.get("expression"):
                raw_expr = str(f["expression"]).strip()

            has_lags = False
            used_variables = set()
            expr_order_by = None
            expr_limit = None
            expr_qualify = None

            db_tables = {t[0] for t in conn.execute("SHOW TABLES").fetchall()}
            has_ivp_table = "intraday_volume_profiles" in db_tables
            db_bar_cols = {c[1] for c in conn.execute("PRAGMA table_info('daily_bars')").fetchall()}
            has_vol_20d_col = "vol_20d_ma" in db_bar_cols
            has_precomputed_vol20 = False
            if has_vol_20d_col:
                try:
                    has_precomputed_vol20 = bool(
                        conn.execute(
                            "SELECT 1 FROM daily_bars WHERE date = CAST(? AS DATE) AND vol_20d_ma IS NOT NULL LIMIT 1",
                            [actual_date_str],
                        ).fetchone()
                    )
                except Exception:
                    has_precomputed_vol20 = False
            ivp_alias = "ivp" if has_ivp_table else None

            if raw_expr:
                try:
                    sql_clause, used_variables, has_lags, expr_order_by, expr_limit, expr_qualify = (
                        ScanExpressionEngine.transpile_to_sql(
                            raw_expr,
                            table_alias="db",
                            profile_alias=ivp_alias,
                        )
                    )
                    if not has_precomputed_vol20 and (
                        used_variables & {"PROJ_RVOL", "AVGV20", "VOL_20D_MA", "VOL_MA20"}
                    ):
                        has_lags = True
                    if sql_clause and sql_clause.strip() != "true":
                        where_clauses.append(sql_clause)
                except Exception as e:
                    logger.warning(f"Error compiling scan expression '{raw_expr}': {e}. Falling back to default filters.")
                    raw_expr = ""

            # Check if this target date has pre-computed setup metrics in daily_bars
            has_precomputed_setups = False
            has_precomputed_low_cheat = False
            try:
                check_row = conn.execute(
                    "SELECT 1 FROM daily_bars WHERE date = CAST(? AS DATE) AND pp_runup_pct IS NOT NULL LIMIT 1",
                    [actual_date_str]
                ).fetchone()
                if check_row:
                    has_precomputed_setups = True

                check_lc = conn.execute(
                    "SELECT 1 FROM daily_bars WHERE date = CAST(? AS DATE) AND low_cheat_is_setup IS NOT NULL LIMIT 1",
                    [actual_date_str]
                ).fetchone()
                if check_lc:
                    has_precomputed_low_cheat = True
            except Exception:
                has_precomputed_setups = False
                has_precomputed_low_cheat = False

            require_power_play = False
            require_episodic_pivot = False
            require_momentum = False
            require_ipo_base = False
            require_pivot_tightness = False
            enable_vcp_pattern = False
            enable_low_cheat = False
            enable_cheat = False
            require_low_cheat = False

            if raw_expr:
                require_power_play = any(v in used_variables for v in ("POWER_PLAY", "PP_RUNUP", "RUNUP", "RUNUP_PCT", "RUNUP_DAYS", "PULLBACK", "PULLBACK_PCT", "DAYS_SINCE_PEAK", "BASE_DAYS"))
                require_episodic_pivot = "EPISODIC_PIVOT" in used_variables
                require_momentum = False
                require_ipo_base = "IPO_BASE" in used_variables
                require_pivot_tightness = "PIVOT_SPREAD" in used_variables or "PIVOT_CLUSTERING" in used_variables
                enable_vcp_pattern = "VCP" in used_variables
                enable_low_cheat = "LOW_CHEAT_SETUP" in used_variables
                enable_cheat = "CHEAT" in used_variables
                require_low_cheat = enable_low_cheat
            else:
                # Price & Volume filters
                min_price = f.get("min_price")
                if min_price is not None and float(min_price) > 0:
                    where_clauses.append("db.close >= ?")
                    params.append(float(min_price))

                min_vol = f.get("min_volume_sma_50")
                if min_vol is not None and float(min_vol) > 0:
                    where_clauses.append("db.vol_50d_ma >= ?")
                    params.append(float(min_vol))

                min_dollar_vol = f.get("min_dollar_vol", f.get("min_dollar_volume_50d"))
                if min_dollar_vol is not None and float(min_dollar_vol) > 0:
                    where_clauses.append("COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) >= ?")
                    params.append(float(min_dollar_vol))

                # Stage 2 Trend Template
                if f.get("enforce_stage2"):
                    where_clauses.append(ScanExpressionEngine.get_alias_sql("CONFIRMED_STAGED", table_alias="db"))

                # Relative Strength Rank
                if f.get("enable_rs"):
                    min_rs = f.get("min_rs_percentile", 70)
                    where_clauses.append("db.rs_rank >= ?")
                    params.append(float(min_rs))

                # Stockbee Trend Intensity (TI65) Filter
                if f.get("enable_ti65"):
                    min_ti65 = f.get("min_ti65", 1.05)
                    where_clauses.append("db.ti_65 IS NOT NULL AND db.ti_65 >= ?")
                    params.append(float(min_ti65))

                # ADR% (Average Daily Range 20d) filter
                if f.get("enable_adr"):
                    min_adr = f.get("min_adr_20d", 4.0)
                    where_clauses.append("db.adr_20d IS NOT NULL AND db.adr_20d >= ?")
                    params.append(float(min_adr))

                # Pivot Tightness & Volume Dry-Up (VDU) Filter
                require_pivot_tightness = bool(f.get("require_pivot_tightness", False))
                if require_pivot_tightness and has_precomputed_setups:
                    max_pivot_spread = f.get("max_pivot_spread", 8.0)
                    max_pivot_clustering = f.get("max_pivot_clustering", 3.0)
                    max_pivot_vol_ratio = f.get("max_pivot_vol_ratio", 0.8)
                    where_clauses.append("db.pivot_spread_pct IS NOT NULL AND db.pivot_spread_pct <= ?")
                    params.append(float(max_pivot_spread))
                    where_clauses.append("db.pivot_close_clustering_pct IS NOT NULL AND db.pivot_close_clustering_pct <= ?")
                    params.append(float(max_pivot_clustering))
                    where_clauses.append("(db.volume / NULLIF(db.vol_50d_ma, 0)) <= ?")
                    params.append(float(max_pivot_vol_ratio))

                # RS Rank New High
                if f.get("enable_rs_new_high"):
                    where_clauses.append("COALESCE(db.is_52w_high, false) = true")

                # Pattern Flags
                require_power_play = bool(f.get("require_power_play", False))
                require_episodic_pivot = bool(f.get("require_episodic_pivot", False))
                require_momentum = bool(f.get("require_momentum", False))
                require_ipo_base = bool(f.get("require_ipo_base", False))
                vcp_subview = str(f.get("vcp_subview", ""))
                enable_vcp_pattern = bool(f.get("enable_vcp_pattern", False) or f.get("require_vcp", False) or vcp_subview == "cup_and_handle")
                enable_low_cheat = bool(f.get("enable_low_cheat", False) or f.get("require_low_cheat", False) or vcp_subview == "low_cheat")
                enable_cheat = bool(f.get("enable_cheat", False) or vcp_subview == "cheat")
                require_low_cheat = enable_low_cheat

                # Power Play Overlay
                if require_power_play:
                    min_pp_runup = float(f.get("min_pp_runup", 100.0))
                    max_pp_drawdown = float(f.get("max_pp_drawdown", 25.0))
                    min_pp_days = int(f.get("min_pp_days_since_peak", 10))
                    enable_pp_vol = f.get("enable_pp_vol_ratio", False)
                    max_pp_vol = float(f.get("max_pp_vol_ratio", 0.5))

                    if has_precomputed_setups:
                        where_clauses.append("db.pp_runup_pct IS NOT NULL AND db.pp_runup_pct >= ?")
                        params.append(min_pp_runup)
                        where_clauses.append("db.pp_drawdown_pct IS NOT NULL AND db.pp_drawdown_pct <= ?")
                        params.append(max_pp_drawdown)
                        where_clauses.append("db.pp_days_since_peak IS NOT NULL AND db.pp_days_since_peak >= ?")
                        params.append(min_pp_days)
                        if enable_pp_vol:
                            where_clauses.append("(db.volume / NULLIF(db.vol_50d_ma, 0)) <= ?")
                            params.append(max_pp_vol)
                    else:
                        where_clauses.append("(COALESCE(db.ret_1m, 0) >= 15.0 OR COALESCE(db.ret_3m, 0) >= 30.0 OR COALESCE(db.dist_from_52w_low, 0) >= 40.0)")

                # IPO Base Overlay
                if require_ipo_base:
                    max_ipo_age = f.get("max_ipo_age", 350)
                    max_ipo_dist = f.get("max_ipo_dist", 25.0)
                    max_ipo_depth = f.get("max_ipo_depth", 35.0)
                    where_clauses.append("db.ipo_days_count IS NOT NULL AND db.ipo_days_count >= 10 AND db.ipo_days_count <= ?")
                    params.append(int(max_ipo_age))
                    where_clauses.append("db.ipo_drawdown_from_high IS NOT NULL AND db.ipo_drawdown_from_high <= ?")
                    params.append(float(max_ipo_dist))
                    where_clauses.append("db.ipo_base_depth IS NOT NULL AND db.ipo_base_depth <= ?")
                    params.append(float(max_ipo_depth))

                # VCP Pattern Detection (Contraction Waves)
                if enable_vcp_pattern:
                    if has_precomputed_setups:
                        where_clauses.append("COALESCE(db.vcp_is_setup, false) = true")

                # VCP High EPS Growth Filter
                if f.get("enable_vcp_eps_growth", False):
                    min_eps_growth = f.get("min_eps_growth_qoq", 20.0)
                    where_clauses.append("f.eps_qoq_growth IS NOT NULL AND f.eps_qoq_growth >= ?")
                    params.append(float(min_eps_growth))

                # Episodic Pivot Overlay
                if require_episodic_pivot:
                    min_ep_gap = f.get("min_ep_gap", 10.0)
                    min_ep_rel_vol = f.get("min_ep_rel_vol", 2.5)
                    where_clauses.append("db.gap_pct IS NOT NULL AND db.gap_pct >= ?")
                    params.append(float(min_ep_gap))
                    where_clauses.append("db.rel_vol_50d IS NOT NULL AND db.rel_vol_50d >= ?")
                    params.append(float(min_ep_rel_vol))

                # Minervini Low Cheat Overlay
                if enable_low_cheat and not enable_cheat:
                    if has_precomputed_low_cheat:
                        where_clauses.append("COALESCE(db.low_cheat_is_setup, false) = true")
                        min_base_depth = f.get("min_base_depth")
                        max_base_depth = f.get("max_base_depth")
                        if min_base_depth is not None:
                            where_clauses.append("db.low_cheat_base_depth IS NOT NULL AND db.low_cheat_base_depth >= ?")
                            params.append(float(min_base_depth))
                        if max_base_depth is not None:
                            where_clauses.append("db.low_cheat_base_depth IS NOT NULL AND db.low_cheat_base_depth <= ?")
                            params.append(float(max_base_depth))

                # Consolidation Days / Base Days Filter (for Momentum / My Universe)
                if require_momentum and f.get("min_breakout_days") is not None and int(f.get("min_breakout_days", 0)) > 0:
                    min_c_days = int(f.get("min_breakout_days"))
                    if has_precomputed_setups:
                        where_clauses.append("db.pp_days_since_peak IS NOT NULL AND db.pp_days_since_peak >= ?")
                        params.append(min_c_days)

            where_str = "\n                  AND ".join(where_clauses)

            needs_double_rev = bool(raw_expr and ("DOUBLE_REVERSAL" in used_variables))
            lag_window_days = 65 if needs_double_rev else 45
            lag_vol20_select = (
                "db.* EXCLUDE (vol_20d_ma),\n"
                "                        COALESCE(db.vol_20d_ma, AVG(db.volume) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING)) as vol_20d_ma,"
                if has_vol_20d_col else
                "db.*,\n"
                "                        AVG(db.volume) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) as vol_20d_ma,"
            )
            if has_lags and needs_double_rev:
                cte_lags = f"""
                lagged_bars_raw AS (
                    SELECT 
                        {lag_vol20_select}
                        LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c1,
                        LAG(db.close, 2) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c2,
                        LAG(db.close, 3) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c3,
                        LAG(db.close, 4) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c4,
                        LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c5,
                        LAG(db.open, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_o1,
                        LAG(db.high, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_h1,
                        LAG(db.low, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_l1,
                        LAG(db.volume, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_v1,
                        AVG(db.close) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) as sma_10,
                        AVG(db.close) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) as sma_20,
                        ROUND((db.close * 0.3839 + 
                            LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.2559 + 
                            LAG(db.close, 2) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.1706 + 
                            LAG(db.close, 3) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.1137 + 
                            LAG(db.close, 4) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.0758), 2) as ema_5,
                        ROUND((db.close - LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date)) / NULLIF(LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date), 0) * 100.0, 2) as ret_1w,
                        MAX(db.high) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) as dr_high_20d,
                        ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date) as dr_rn
                    FROM daily_bars db
                    WHERE db.date >= CAST('{actual_date_str}' AS DATE) - INTERVAL {lag_window_days} DAY
                      AND db.date <= CAST('{actual_date_str}' AS DATE)
                ),
                double_rev_bars AS (
                    SELECT
                        *,
                        (
                            low <= COALESCE(ema_10, sma_10)
                            AND atr_20d > 0
                            AND ((dr_high_20d - low) / NULLIF(close, 0) * 100.0) >= 1.2 * atr_20d
                            AND ((high - low) / NULLIF(close, 0) * 100.0) >= 0.8 * atr_20d
                            AND ((close - low) / NULLIF(high - low, 0)) >= 0.50
                            AND ((LEAST(open, close) - low) / NULLIF(high - low, 0)) >= 0.30
                        ) AS dr_is_rev
                    FROM lagged_bars_raw
                ),
                lagged_bars AS (
                    SELECT
                        r2.*,
                        (
                            r2.dr_is_rev
                            AND EXISTS (
                                SELECT 1 FROM double_rev_bars r1
                                WHERE r1.symbol = r2.symbol
                                  AND r1.dr_rn BETWEEN r2.dr_rn - 22 AND r2.dr_rn - 1
                                  AND r1.dr_is_rev
                                  AND ABS(r2.low - r1.low) / NULLIF(r2.close, 0) * 100.0 <= 0.75 * r2.atr_20d
                                  AND r2.volume < r1.volume
                                  AND NOT EXISTS (
                                      SELECT 1 FROM double_rev_bars rm
                                      WHERE rm.symbol = r2.symbol
                                        AND rm.dr_rn > r1.dr_rn AND rm.dr_rn < r2.dr_rn
                                        AND rm.close < LEAST(r1.low, r2.low) - 0.3 * (r2.close * r2.atr_20d / 100.0)
                                  )
                            )
                        ) AS double_reversal
                    FROM double_rev_bars r2
                ),
            """
            elif has_lags:
                cte_lags = f"""
                lagged_bars AS (
                    SELECT 
                        {lag_vol20_select}
                        LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c1,
                        LAG(db.close, 2) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c2,
                        LAG(db.close, 3) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c3,
                        LAG(db.close, 4) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c4,
                        LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_c5,
                        LAG(db.open, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_o1,
                        LAG(db.high, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_h1,
                        LAG(db.low, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_l1,
                        LAG(db.volume, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as lag_v1,
                        AVG(db.close) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) as sma_10,
                        AVG(db.close) OVER (PARTITION BY db.symbol ORDER BY db.date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) as sma_20,
                        ROUND((db.close * 0.3839 + 
                            LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.2559 + 
                            LAG(db.close, 2) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.1706 + 
                            LAG(db.close, 3) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.1137 + 
                            LAG(db.close, 4) OVER (PARTITION BY db.symbol ORDER BY db.date) * 0.0758), 2) as ema_5,
                        ROUND((db.close - LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date)) / NULLIF(LAG(db.close, 5) OVER (PARTITION BY db.symbol ORDER BY db.date), 0) * 100.0, 2) as ret_1w
                    FROM daily_bars db
                    WHERE db.date >= CAST('{actual_date_str}' AS DATE) - INTERVAL {lag_window_days} DAY
                      AND db.date <= CAST('{actual_date_str}' AS DATE)
                ),
            """
            else:
                cte_lags = ""
            from_table = "lagged_bars db" if has_lags else "daily_bars db"

            qualify_clause = f"QUALIFY {expr_qualify}" if expr_qualify else ""

            if expr_order_by:
                order_clause = f"ORDER BY {expr_order_by}"
            elif sort_by:
                order_dir = (sort_order or "DESC").upper()
                sort_col_map = {
                    "eps_qoq_growth": "f.eps_qoq_growth",
                    "sales_yoy_growth": "f.sales_yoy_growth",
                    "eps_seq_qoq_growth": "f.eps_seq_qoq_growth",
                    "sales_seq_qoq_growth": "f.sales_seq_qoq_growth",
                    "total_revenue": "f.total_revenue",
                    "float_shares": "s.float_shares",
                    "market_cap": "s.market_cap",
                    "proj_rvol": ScanExpressionEngine.get_proj_rvol_sql(table_alias="db"),
                }
                target_sort_col = sort_col_map.get(sort_by, f"db.{sort_by}")
                order_clause = f"ORDER BY {target_sort_col} {order_dir} NULLS LAST"
            else:
                order_clause = "ORDER BY db.rs_rank DESC"

            limit_clause = f"LIMIT {int(expr_limit)}" if expr_limit else ""
            vol20_sel_sql = "db.vol_20d_ma" if (has_vol_20d_col or has_lags) else "NULL as vol_20d_ma"
            ivp_sel_sql = "ivp.curve_5m" if has_ivp_table else "NULL as curve_5m"
            ivp_join_sql = "LEFT JOIN intraday_volume_profiles ivp ON db.symbol = ivp.symbol" if has_ivp_table else ""

            query = f"""
                WITH target_date_const AS (
                    SELECT CAST(? AS DATE) as val
                ),
                {cte_lags}
                prev_bars AS (
                    SELECT symbol, close as prev_close
                    FROM daily_bars
                    WHERE date = (SELECT MAX(date) FROM daily_bars WHERE date < (SELECT val FROM target_date_const))
                ),
                latest_fundamentals AS (
                    SELECT 
                        symbol,
                        report_date,
                        fiscal_quarter,
                        eps_diluted,
                        eps_qoq_growth,
                        total_revenue,
                        sales_yoy_growth,
                        eps_seq_qoq_growth,
                        sales_seq_qoq_growth,
                        eps_ttm_yoy_growth,
                        sales_ttm_yoy_growth,
                        inst_holders_count,
                        inst_holders_qoq_change,
                        inst_ownership_pct,
                        sponsorship_streak,
                        ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY fiscal_quarter DESC) as rn
                    FROM quarterly_fundamentals
                    WHERE report_date <= (SELECT val FROM target_date_const)
                )
                SELECT 
                    db.symbol,
                    db.close,
                    db.vol_50d_ma,
                    COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) as dollar_vol_50d_ma,
                    db.rs_score,
                    db.rs_rank,
                    f.report_date,
                    f.fiscal_quarter,
                    f.eps_diluted,
                    f.eps_qoq_growth,
                    f.total_revenue,
                    s.exchange,
                    db.atr_20d,
                    db.pp_runup_pct,
                    db.pp_drawdown_pct,
                    db.pp_days_since_peak,
                    db.volume,
                    db.sma_50,
                    db.sma_150,
                    db.sma_200,
                    db.vcp_is_setup,
                    db.vcp_troughs,
                    db.vcp_depths,
                    db.ipo_days_count,
                    db.ipo_all_time_high,
                    db.ipo_drawdown_from_high,
                    db.ipo_base_depth,
                    COALESCE(db.is_52w_high, false) as rs_rank_is_new_high,
                    db.high_52w,
                    db.dist_from_52w_high,
                    db.dist_from_52w_low,
                    db.is_52w_high,
                    db.ret_1m,
                    db.ema_10,
                    db.ema_20,
                    db.dist_ema10_pct,
                    db.dist_ema20_pct,
                    db.gap_pct,
                    db.rel_vol_50d,
                    db.ep_is_setup,
                    db.ep_gap_pct,
                    db.ep_rel_vol,
                    db.parabolic_short_is_setup,
                    db.parabolic_long_is_setup,
                    db.parabolic_runup_pct,
                    db.parabolic_up_days,
                    db.pivot_spread_pct,
                    db.pivot_close_clustering_pct,
                    db.pivot_vol_ratio,
                    s.sector,
                    s.industry,
                    s.name,
                    db.ti_65,
                    db.adr_20d,
                    db.ret_3m,
                    db.ret_6m,
                    s.next_earnings_date,
                    s.asset_type,
                    db.low_cheat_is_setup,
                    db.low_cheat_pivot_price,
                    db.low_cheat_stop_loss,
                    db.low_cheat_risk_pct,
                    db.low_cheat_base_depth,
                    db.sma_200_20d_ago,
                    ({ScanExpressionEngine.get_alias_sql('CONFIRMED_STAGED', table_alias='db')}) as is_stage2,
                    db.ema_50,
                    db.dist_ema50_pct,
                    s.active,
                    f.inst_holders_count,
                    f.inst_holders_qoq_change,
                    f.inst_ownership_pct,
                    f.sponsorship_streak,
                    db.days_since_52w_high,
                    db.pp_runup_days,
                    db.stage2_days,
                    db.weinstein_stage,
                    ROUND((db.close - pb.prev_close) / NULLIF(pb.prev_close, 0) * 100.0, 2) as chg_pct,
                    db.normalized_rs,
                    f.sales_yoy_growth,
                    f.eps_seq_qoq_growth,
                    f.sales_seq_qoq_growth,
                    f.eps_ttm_yoy_growth,
                    f.sales_ttm_yoy_growth,
                    s.float_shares,
                    s.market_cap,
                    {vol20_sel_sql},
                    {ivp_sel_sql},
                    db.ret_1y
                FROM {from_table}
                LEFT JOIN prev_bars pb ON db.symbol = pb.symbol
                LEFT JOIN latest_fundamentals f ON db.symbol = f.symbol AND f.rn = 1
                {ivp_join_sql}
                JOIN symbols s ON db.symbol = s.symbol
                WHERE {where_str}
                {qualify_clause}
                {order_clause}
                {limit_clause};
            """
            
            # Calculate point-in-time sector ranks from the 30 tactical sectors
            if sector_ranks_cache is not None:
                sector_ranks = sector_ranks_cache
            else:
                sector_ranks = {}
                try:
                    sector_rows = conn.execute("""
                        WITH sec_bars AS (
                            SELECT s.sector, AVG(d.rs_score) as avg_rs
                            FROM daily_bars d
                            JOIN symbols s ON d.symbol = s.symbol
                            WHERE d.date = CAST(? AS DATE)
                              AND s.active = true
                              AND s.asset_type = 'Common Stock'
                              AND s.sector IS NOT NULL AND s.sector != ''
                              AND d.close >= 3.0
                            GROUP BY s.sector
                        )
                        SELECT sector, ROW_NUMBER() OVER (ORDER BY avg_rs DESC) as rk
                        FROM sec_bars
                    """, [actual_date_str]).fetchall()
                    for sec_name, rk in sector_rows:
                        sector_ranks[sec_name] = rk
                except Exception as e:
                    print(f"Error calculating sector ranks: {e}")

            res = conn.execute(query, params).fetchall()
            from application.engine.expression import (
                get_intraday_volume_fraction,
                get_intraday_elapsed_minutes,
            )
            vol_frac = get_intraday_volume_fraction(target_date=actual_date_str)
            is_intraday_active = get_intraday_elapsed_minutes(target_date=actual_date_str) is not None
            
            candidates = []
            for row in res:
                sec_val = row[49]
                sec_rank = sector_ranks.get(sec_val) if sec_val else None
                vol_val = row[16]
                vol_ma = row[2]
                rel_vol = row[38]
                vol_20d_ma = float(row[85]) if len(row) > 85 and row[85] is not None else None
                curve_5m = list(row[86]) if len(row) > 86 and row[86] is not None and len(row[86]) == 78 else None
                baseline_vol = vol_20d_ma if (vol_20d_ma is not None and vol_20d_ma > 0) else vol_ma
                if vol_val is not None and baseline_vol is not None and baseline_vol > 0 and vol_frac > 0:
                    proj_rvol = round(float(vol_val) / (float(baseline_vol) * vol_frac), 2)
                elif rel_vol is not None and vol_frac > 0:
                    proj_rvol = round(float(rel_vol) / vol_frac, 2)
                else:
                    proj_rvol = None
                candidates.append({
                    "symbol": row[0],
                    "name": row[51],
                    "asset_type": row[57],
                    "close": row[1],
                    "vol_50d_ma": row[2],
                    "dollar_vol_50d_ma": row[3],
                    "rs_score": row[4],
                    "rs_rank": row[5],
                    "report_date": row[6].strftime("%Y-%m-%d") if row[6] else None,
                    "fiscal_quarter": row[7],
                    "eps_diluted": row[8],
                    "eps_qoq_growth": row[9],
                    "total_revenue": row[10],
                    "exchange": row[11],
                    "atr_20d": row[12],
                    "pp_runup_pct": row[13],
                    "pp_drawdown_pct": row[14],
                    "pp_days_since_peak": row[15],
                    "volume": row[16],
                    "sma_50": row[17],
                    "sma_150": row[18],
                    "sma_200": row[19],
                    "vcp_is_setup": bool(row[20]) if row[20] is not None else False,
                    "vcp_troughs": row[21],
                    "vcp_depths": row[22],
                    "ipo_days_count": row[23],
                    "ipo_all_time_high": row[24],
                    "ipo_drawdown_from_high": row[25],
                    "ipo_base_depth": row[26],
                    "rs_rank_is_new_high": bool(row[27]) if row[27] is not None else False,
                    "high_52w": row[28],
                    "dist_from_52w_high": row[29],
                    "dist_from_52w_low": row[30],
                    "surge_off_low_pct": row[30],
                    "is_52w_high": bool(row[31]) if row[31] is not None else False,
                    "ret_1m": row[32],
                    "ema_10": row[33],
                    "ema_20": row[34],
                    "dist_ema10_pct": row[35],
                    "dist_ema20_pct": row[36],
                    "gap_pct": row[37],
                    "rel_vol_50d": row[38],
                    "proj_rvol": proj_rvol,
                    "ep_is_setup": bool(row[39]) if row[39] is not None else False,
                    "ep_gap_pct": row[40],
                    "ep_rel_vol": row[41],
                    "parabolic_short_is_setup": bool(row[42]) if row[42] is not None else False,
                    "parabolic_long_is_setup": bool(row[43]) if row[43] is not None else False,
                    "parabolic_runup_pct": row[44],
                    "parabolic_up_days": row[45],
                    "pivot_spread_pct": row[46],
                    "pivot_close_clustering_pct": row[47],
                    "pivot_vol_ratio": row[48],
                    "sector": sec_val,
                    "sector_rank": sec_rank,
                    "industry": row[50],
                    "ti_65": row[52],
                    "adr_20d": row[53],
                    "ret_3m": row[54],
                    "ret_6m": row[55],
                    "next_earnings_date": row[56],
                    "screen_date": actual_date_str,
                    "low_cheat_is_setup": bool(row[58]) if len(row) > 58 and row[58] is not None else False,
                    "low_cheat_pivot_price": row[59] if len(row) > 59 else None,
                    "low_cheat_stop_loss": row[60] if len(row) > 60 else None,
                    "low_cheat_risk_pct": row[61] if len(row) > 61 else None,
                    "low_cheat_base_depth": row[62] if len(row) > 62 else None,
                    "sma_200_20d_ago": row[63] if len(row) > 63 else None,
                    "is_stage2": bool(row[64]) if len(row) > 64 and row[64] is not None else False,
                    "ema_50": row[65] if len(row) > 65 else None,
                    "dist_ema50_pct": row[66] if len(row) > 66 else None,
                    "active": bool(row[67]) if len(row) > 67 and row[67] is not None else True,
                    "inst_holders_count": row[68] if len(row) > 68 else None,
                    "inst_holders_qoq_change": row[69] if len(row) > 69 else None,
                    "inst_ownership_pct": row[70] if len(row) > 70 else None,
                    "sponsorship_streak": int(row[71]) if len(row) > 71 and row[71] is not None else 0,
                    "days_since_52w_high": int(row[72]) if len(row) > 72 and row[72] is not None else None,
                    "pp_runup_days": int(row[73]) if len(row) > 73 and row[73] is not None else 0,
                    "stage2_days": int(row[74]) if len(row) > 74 and row[74] is not None else 0,
                    "weinstein_stage": int(row[75]) if len(row) > 75 and row[75] is not None else None,
                    "stage": int(row[75]) if len(row) > 75 and row[75] is not None else None,
                    "is_confirmed_staged": bool(row[64]) if len(row) > 64 and row[64] is not None else False,
                    "chg_pct": float(row[76]) if len(row) > 76 and row[76] is not None else None,
                    "today_pct": float(row[76]) if len(row) > 76 and row[76] is not None else None,
                    "ext_atr_50": round(((row[1] - row[17]) / row[17]) / (row[12] / 100.0), 2) if (row[1] is not None and row[17] is not None and row[17] > 0 and row[12] is not None and row[12] > 0) else None,
                    "normalized_rs": float(row[77]) if len(row) > 77 and row[77] is not None else None,
                    "sales_yoy_growth": float(row[78]) if len(row) > 78 and row[78] is not None else None,
                    "eps_seq_qoq_growth": float(row[79]) if len(row) > 79 and row[79] is not None else None,
                    "sales_seq_qoq_growth": float(row[80]) if len(row) > 80 and row[80] is not None else None,
                    "eps_ttm_yoy_growth": float(row[81]) if len(row) > 81 and row[81] is not None else None,
                    "sales_ttm_yoy_growth": float(row[82]) if len(row) > 82 and row[82] is not None else None,
                    "float_shares": float(row[83]) if len(row) > 83 and row[83] is not None else None,
                    "market_cap": float(row[84]) if len(row) > 84 and row[84] is not None else None,
                    "vol_20d_ma": vol_20d_ma,
                    "ret_1y": row[87] if len(row) > 87 else None
                })

            if not candidates:
                return []

            # 3b. Dynamic setup evaluation in memory (Conditional)
            # Evaluate dynamic patterns if:
            # 1. Breakout setup is enabled (always needs dynamic evaluation), OR
            # 2. Pre-computed setups do NOT exist on this date (historical date) and a pattern is active, OR
            # 3. Candidates list is small (<= 200) and a pattern is active.
            needs_dynamic_history = bool(
                enable_cheat or (
                    require_low_cheat and not has_precomputed_low_cheat
                ) or (
                    not has_precomputed_setups and (
                        require_power_play or enable_vcp_pattern or require_episodic_pivot
                    )
                ) or (
                    candidates and len(candidates) <= 200 and (
                        require_power_play or enable_vcp_pattern or require_episodic_pivot or require_low_cheat or enable_cheat
                    )
                )
            )

            if needs_dynamic_history and candidates:
                try:
                    from application.engine.setups.power_play import detect_power_play
                    from application.engine.setups.vcp import detect_vcp
                    from application.engine.setups.episodic_pivot import detect_episodic_pivot
                    from application.engine.setups.low_cheat import detect_low_cheat, detect_cheat

                    cand_symbols = [c["symbol"] for c in candidates]
                    symbols_str = ", ".join(f"'{s}'" for s in cand_symbols)
                    history_rows = conn.execute(f"""
                        SELECT symbol, date, open, high, low, close, volume 
                        FROM (
                            SELECT symbol, date, open, high, low, close, volume,
                                   ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                            FROM daily_bars 
                            WHERE symbol IN ({symbols_str}) AND date <= CAST(? AS DATE)
                        )
                        WHERE rn <= 80
                        ORDER BY symbol, date ASC
                    """, [actual_date_str]).fetchall()

                    sym_history = defaultdict(list)
                    for sym, dt, op, h, l, cl, vol in history_rows:
                        sym_history[sym].append((op, h, l, cl, vol, dt))

                    for c in candidates:
                        symbol = c["symbol"]
                        bars = sym_history.get(symbol, [])
                        if len(bars) >= 20:
                            op_list = [b[0] for b in bars]
                            h_list = [b[1] for b in bars]
                            l_list = [b[2] for b in bars]
                            cl_list = [b[3] for b in bars]
                            vol_list = [b[4] for b in bars]
                            dt_list = [b[5] for b in bars]

                            # Calculate EMA 10, EMA 20 & EMA 50 dynamically if not present
                            if c.get("ema_10") is None or c.get("ema_20") is None or c.get("ema_50") is None:
                                from application.engine.indicators import calculate_ema as _calc_ema

                                ema_10_val = _calc_ema(cl_list, 10)
                                ema_20_val = _calc_ema(cl_list, 20)
                                ema_50_val = _calc_ema(cl_list, 50)

                                if ema_10_val and ema_10_val > 0:
                                    c["ema_10"] = ema_10_val
                                    if c.get("close"):
                                        c["dist_ema10_pct"] = round(((c["close"] - ema_10_val) / ema_10_val) * 100.0, 2)
                                if ema_20_val and ema_20_val > 0:
                                    c["ema_20"] = ema_20_val
                                    if c.get("close"):
                                        c["dist_ema20_pct"] = round(((c["close"] - ema_20_val) / ema_20_val) * 100.0, 2)
                                if ema_50_val and ema_50_val > 0:
                                    c["ema_50"] = ema_50_val
                                    if c.get("close"):
                                        c["dist_ema50_pct"] = round(((c["close"] - ema_50_val) / ema_50_val) * 100.0, 2)

                            # Calculate 3-day pivot spread and close clustering dynamically if not present
                            if len(bars) >= 3:
                                if c.get("pivot_spread_pct") is None and cl_list[-1] > 0:
                                    peak_h3 = max(h_list[-3:])
                                    low_l3 = min(l_list[-3:])
                                    c["pivot_spread_pct"] = round((peak_h3 - low_l3) / cl_list[-1] * 100.0, 2)
                                if c.get("pivot_close_clustering_pct") is None and cl_list[-1] > 0:
                                    peak_c3 = max(cl_list[-3:])
                                    low_c3 = min(cl_list[-3:])
                                    c["pivot_close_clustering_pct"] = round((peak_c3 - low_c3) / cl_list[-1] * 100.0, 2)
                                if c.get("pivot_vol_ratio") is None and c.get("vol_50d_ma") and c["vol_50d_ma"] > 0:
                                    c["pivot_vol_ratio"] = round(vol_list[-1] / c["vol_50d_ma"], 2)

                            # Power Play Evaluation
                            if require_power_play:
                                pp_res = detect_power_play(h_list, l_list, cl_list, dt_list)
                                c["pp_is_setup"] = pp_res.get("pp_is_setup", False)
                                c["pp_is_trigger"] = pp_res.get("pp_is_trigger", False)
                                c["pp_pivot_price"] = pp_res.get("pp_pivot_price", 0.0)
                                c["pp_runup_pct"] = pp_res.get("pp_runup_pct", c.get("pp_runup_pct", 0.0))
                                c["pp_runup_days"] = pp_res.get("pp_runup_days", c.get("pp_runup_days", 0))
                                c["pp_drawdown_pct"] = pp_res.get("pp_drawdown_pct", c.get("pp_drawdown_pct", 0.0))
                                c["pp_days_since_peak"] = pp_res.get("pp_days_since_peak", c.get("pp_days_since_peak", 0))

                            # VCP Contraction Fingerprint Evaluation
                            if enable_vcp_pattern and not has_precomputed_setups:
                                v_res = detect_vcp(h_list, l_list, dt_list, closes=cl_list, window=3)
                                if v_res:
                                    c["vcp_is_setup"] = v_res.get("vcp_is_setup", False)
                                    c["vcp_troughs"] = v_res.get("vcp_troughs")
                                    c["vcp_depths"] = v_res.get("vcp_depths")

                            # Episodic Pivot Evaluation
                            if require_episodic_pivot:
                                ep_res = detect_episodic_pivot(op_list, h_list, l_list, cl_list, vol_list, dt_list)
                                if ep_res:
                                    c["ep_is_setup"] = ep_res.get("ep_is_setup", True)
                                    c["ep_gap_pct"] = ep_res.get("ep_gap_pct")
                                    c["ep_rel_vol"] = ep_res.get("ep_rel_vol")

                            # Minervini Low Cheat Evaluation
                            if require_low_cheat and not enable_cheat:
                                min_base_depth = float(f.get("min_base_depth", 12.0))
                                max_base_depth = float(f.get("max_base_depth", 45.0))
                                min_base_position = float(f.get("min_base_position", 0.0))
                                max_base_position = float(f.get("max_base_position", 50.0))
                                req_exhaustion = bool(f.get("require_exhaustion_or_shakeout", True))

                                lc_res = detect_low_cheat(
                                    op_list, h_list, l_list, cl_list, vol_list, dt_list,
                                    vol_50d_ma=c.get("vol_50d_ma"),
                                    sma_50=c.get("sma_50"),
                                    sma_150=c.get("sma_150"),
                                    sma_200=c.get("sma_200"),
                                    ipo_days=c.get("ipo_days_count"),
                                    min_base_depth=min_base_depth,
                                    max_base_depth=max_base_depth,
                                    min_base_position=min_base_position,
                                    max_base_position=max_base_position,
                                    require_exhaustion_or_shakeout=req_exhaustion,
                                    enforce_stage2=bool(f.get("enforce_stage2", True))
                                )
                                if lc_res:
                                    c["low_cheat_is_setup"] = lc_res.get("low_cheat_is_setup", False)
                                    c["low_cheat_is_trigger"] = lc_res.get("low_cheat_is_trigger", False)
                                    c["low_cheat_pivot_price"] = lc_res.get("low_cheat_pivot_price")
                                    c["low_cheat_stop_loss"] = lc_res.get("low_cheat_stop_loss")
                                    c["low_cheat_risk_pct"] = lc_res.get("low_cheat_risk_pct")
                                    c["low_cheat_base_depth"] = lc_res.get("base_depth_pct")
                                    c["low_cheat_base_position"] = lc_res.get("base_position_pct")
                                    c["low_cheat_exhaustion_type"] = lc_res.get("exhaustion_type")
                                    c["low_cheat_trigger_vol_ratio"] = lc_res.get("trigger_vol_ratio")
                                    c["low_cheat_reward_risk_ratio"] = lc_res.get("reward_risk_ratio")
                                    c["low_cheat_stage2_qualified"] = lc_res.get("stage2_qualified", False)

                            # Minervini Cheat (3-C) Evaluation
                            if enable_cheat:
                                min_base_depth = float(f.get("min_base_depth", 12.0))
                                max_base_depth = float(f.get("max_base_depth", 45.0))
                                min_base_position = float(f.get("min_base_position", 40.0))
                                max_base_position = float(f.get("max_base_position", 80.0))
                                req_exhaustion = bool(f.get("require_exhaustion_or_shakeout", False))

                                ch_res = detect_cheat(
                                    op_list, h_list, l_list, cl_list, vol_list, dt_list,
                                    vol_50d_ma=c.get("vol_50d_ma"),
                                    sma_50=c.get("sma_50"),
                                    sma_150=c.get("sma_150"),
                                    sma_200=c.get("sma_200"),
                                    ipo_days=c.get("ipo_days_count"),
                                    min_base_depth=min_base_depth,
                                    max_base_depth=max_base_depth,
                                    min_base_position=min_base_position,
                                    max_base_position=max_base_position,
                                    require_exhaustion_or_shakeout=req_exhaustion,
                                    enforce_stage2=bool(f.get("enforce_stage2", True))
                                )
                                if ch_res:
                                    c["cheat_is_setup"] = ch_res.get("cheat_is_setup", False)
                                    c["cheat_is_trigger"] = ch_res.get("cheat_is_trigger", False)
                                    c["cheat_pivot_price"] = ch_res.get("cheat_pivot_price")
                                    c["cheat_stop_loss"] = ch_res.get("cheat_stop_loss")
                                    c["cheat_risk_pct"] = ch_res.get("cheat_risk_pct")
                                    c["cheat_base_depth"] = ch_res.get("cheat_base_depth")
                                    c["cheat_base_position"] = ch_res.get("cheat_base_position")
                                    c["cheat_exhaustion_type"] = ch_res.get("exhaustion_type")
                                    c["cheat_trigger_vol_ratio"] = ch_res.get("trigger_vol_ratio")
                                    c["cheat_reward_risk_ratio"] = ch_res.get("reward_risk_ratio")
                                    c["cheat_stage2_qualified"] = ch_res.get("stage2_qualified", False)
                                    # Populate low_cheat fields so existing footprint cards and tables display correctly
                                    c["low_cheat_is_setup"] = ch_res.get("cheat_is_setup", False)
                                    c["low_cheat_is_trigger"] = ch_res.get("cheat_is_trigger", False)
                                    c["low_cheat_pivot_price"] = ch_res.get("cheat_pivot_price")
                                    c["low_cheat_stop_loss"] = ch_res.get("cheat_stop_loss")
                                    c["low_cheat_risk_pct"] = ch_res.get("cheat_risk_pct")
                                    c["low_cheat_base_depth"] = ch_res.get("cheat_base_depth")
                                    c["low_cheat_base_position"] = ch_res.get("cheat_base_position")
                except Exception as e:
                    print(f"Error calculating dynamic setups for candidates on {actual_date_str}: {e}")

            # Ensure default boolean and metrics for all candidates
            for c in candidates:
                c.setdefault("pp_is_setup", bool((c.get("pp_runup_pct") or 0) >= 100.0 and (c.get("pp_drawdown_pct") or 100) <= 25.0 and (c.get("pp_days_since_peak") or 0) >= 10))
                c.setdefault("pp_is_trigger", False)
                c.setdefault("pp_pivot_price", 0.0)
                c.setdefault("pp_runup_pct", 0.0)
                c.setdefault("pp_runup_days", 0)
                c.setdefault("pp_drawdown_pct", 0.0)
                c.setdefault("pp_days_since_peak", 0)
                c.setdefault("breakout_is_setup", False)
                c.setdefault("breakout_runup_pct", 0.0)
                c.setdefault("breakout_drawdown_pct", 0.0)
                c.setdefault("breakout_consolidation_days", 0)
                c.setdefault("breakout_pivot_dist_pct", 0.0)
                c.setdefault("breakout_peak_high", 0.0)
                c.setdefault("is_htf", False)
                c.setdefault("ema_surfing", False)
                c.setdefault("vcp_is_setup", False)
                c.setdefault("parabolic_short_is_setup", False)
                c.setdefault("parabolic_long_is_setup", False)
                c.setdefault("ep_is_setup", False)
                c.setdefault("low_cheat_is_setup", False)
                c.setdefault("low_cheat_is_trigger", False)
                c.setdefault("low_cheat_pivot_price", 0.0)
                c.setdefault("low_cheat_stop_loss", 0.0)
                c.setdefault("low_cheat_risk_pct", 0.0)
                c.setdefault("cheat_is_setup", False)
                c.setdefault("cheat_is_trigger", False)
                c.setdefault("cheat_pivot_price", 0.0)
                c.setdefault("cheat_stop_loss", 0.0)
                c.setdefault("cheat_risk_pct", 0.0)

            # If not precomputed on this date, apply in-memory setup filtering based on dynamically calculated values
            if not has_precomputed_setups:
                if require_power_play:
                    min_pp_runup = float(f.get("min_pp_runup", 100.0))
                    max_pp_drawdown = float(f.get("max_pp_drawdown", 25.0))
                    min_pp_days = int(f.get("min_pp_days_since_peak", 10))
                    enable_pp_vol = f.get("enable_pp_vol_ratio", False)
                    max_pp_vol = float(f.get("max_pp_vol_ratio", 0.5))

                    candidates = [
                        c for c in candidates
                        if (c.get("pp_runup_pct") is not None and c["pp_runup_pct"] >= min_pp_runup)
                        and (c.get("pp_drawdown_pct") is not None and c["pp_drawdown_pct"] <= max_pp_drawdown)
                        and (c.get("pp_is_trigger") or (c.get("pp_days_since_peak") is not None and c["pp_days_since_peak"] >= min_pp_days))
                        and (not enable_pp_vol or not c.get("volume") or not c.get("vol_50d_ma") or ((c["volume"] / c["vol_50d_ma"]) <= max_pp_vol))
                    ]

                if enable_vcp_pattern:
                    candidates = [c for c in candidates if c.get("vcp_is_setup")]

            # If low cheat was requested, ensure low_cheat_is_setup is True
            if require_low_cheat and not enable_cheat:
                candidates = [c for c in candidates if c.get("low_cheat_is_setup")]
                min_bp = float(f.get("min_base_position", 0.0))
                max_bp = float(f.get("max_base_position", 50.0))
                candidates = [
                    c for c in candidates
                    if c.get("low_cheat_base_position") is None or (
                        c["low_cheat_base_position"] >= min_bp and c["low_cheat_base_position"] <= max_bp
                    )
                ]

            # If cheat was enabled, filter by dynamically computed cheat_is_setup
            if enable_cheat:
                candidates = [c for c in candidates if c.get("cheat_is_setup")]

            # If pivot tightness was not precomputed on this date, apply in-memory filter
            if require_pivot_tightness and not has_precomputed_setups:
                max_pivot_spread = float(f.get("max_pivot_spread", 8.0))
                max_pivot_clustering = float(f.get("max_pivot_clustering", 3.0))
                max_pivot_vol_ratio = float(f.get("max_pivot_vol_ratio", 0.8))
                candidates = [
                    c for c in candidates
                    if (c.get("pivot_spread_pct") is not None and c["pivot_spread_pct"] <= max_pivot_spread)
                    and (c.get("pivot_close_clustering_pct") is not None and c["pivot_close_clustering_pct"] <= max_pivot_clustering)
                    and (c.get("pivot_vol_ratio") is None or c["pivot_vol_ratio"] <= max_pivot_vol_ratio)
                ]

            # 3c. Qullamaggie Momentum / My Universe Screening
            if require_momentum:
                qm_subview = str(f.get("qm_subview", "all")).lower()
                min_c_days = int(f.get("min_breakout_days", 0)) if f.get("min_breakout_days") is not None else 0
                if min_c_days > 0:
                    candidates = [
                        c for c in candidates
                        if (c.get("pp_days_since_peak") is not None and c["pp_days_since_peak"] >= min_c_days)
                        or (c.get("breakout_consolidation_days") is not None and c["breakout_consolidation_days"] >= min_c_days)
                    ]

                qm_top_n = int(f.get("qm_top_n", 100))

                # Scan 1: 1-Month Gainers
                c_1m = [c for c in candidates if c.get("ret_1m") is not None and c["ret_1m"] > 0]
                c_1m.sort(key=lambda x: x["ret_1m"], reverse=True)
                top_1m = c_1m[:qm_top_n]
                top_1m_map = {c["symbol"]: (rank, c) for rank, c in enumerate(top_1m, 1)}

                # Scan 2: 3-Month Gainers
                c_3m = [c for c in candidates if c.get("ret_3m") is not None and c["ret_3m"] > 0]
                c_3m.sort(key=lambda x: x["ret_3m"], reverse=True)
                top_3m = c_3m[:qm_top_n]
                top_3m_map = {c["symbol"]: (rank, c) for rank, c in enumerate(top_3m, 1)}

                # Scan 3: 6-Month Gainers
                c_6m = [c for c in candidates if c.get("ret_6m") is not None and c["ret_6m"] > 0]
                c_6m.sort(key=lambda x: x["ret_6m"], reverse=True)
                top_6m = c_6m[:qm_top_n]
                top_6m_map = {c["symbol"]: (rank, c) for rank, c in enumerate(top_6m, 1)}

                # Deduplicate and combine gainers into unified focus list
                merged_gainers = {}
                all_gainers_syms = set(top_1m_map.keys()) | set(top_3m_map.keys()) | set(top_6m_map.keys())
                for sym in all_gainers_syms:
                    c = (top_1m_map.get(sym) or top_3m_map.get(sym) or top_6m_map.get(sym))[1]
                    timeframes = []
                    ranks = {}
                    if sym in top_1m_map:
                        timeframes.append("1M")
                        ranks["1m"] = top_1m_map[sym][0]
                    if sym in top_3m_map:
                        timeframes.append("3M")
                        ranks["3m"] = top_3m_map[sym][0]
                    if sym in top_6m_map:
                        timeframes.append("6M")
                        ranks["6m"] = top_6m_map[sym][0]

                    ema_10 = c.get("ema_10")
                    ema_20 = c.get("ema_20")
                    sma_50 = c.get("sma_50")
                    close = c.get("close")
                    ma_aligned = bool(ema_10 and ema_20 and sma_50 and close and close > ema_10 and ema_10 > ema_20 and ema_20 > sma_50)

                    c["qm_timeframes"] = timeframes
                    c["qm_ranks"] = ranks
                    c["ma_aligned"] = ma_aligned
                    merged_gainers[sym] = c

                # Stage 2: all stocks in stage template + match base filter conditions (not capped by qm_top_n)
                stage2_candidates = [c for c in candidates if c.get("is_stage2")]
                stage2_map = {}
                for c in stage2_candidates:
                    sym = c["symbol"]
                    if sym in merged_gainers:
                        stage2_map[sym] = merged_gainers[sym]
                    else:
                        ema_10 = c.get("ema_10")
                        ema_20 = c.get("ema_20")
                        sma_50 = c.get("sma_50")
                        close = c.get("close")
                        c["ma_aligned"] = bool(ema_10 and ema_20 and sma_50 and close and close > ema_10 and ema_10 > ema_20 and ema_20 > sma_50)
                        c["qm_timeframes"] = []
                        c["qm_ranks"] = {}
                        stage2_map[sym] = c

                if qm_subview == '1m':
                    candidates = [merged_gainers[sym] for sym in top_1m_map.keys() if sym in merged_gainers]
                    candidates.sort(key=lambda x: x.get("ret_1m") or 0, reverse=True)
                elif qm_subview == '3m':
                    candidates = [merged_gainers[sym] for sym in top_3m_map.keys() if sym in merged_gainers]
                    candidates.sort(key=lambda x: x.get("ret_3m") or 0, reverse=True)
                elif qm_subview == '6m':
                    candidates = [merged_gainers[sym] for sym in top_6m_map.keys() if sym in merged_gainers]
                    candidates.sort(key=lambda x: x.get("ret_6m") or 0, reverse=True)
                elif qm_subview in ('gainers', 'all_gainers'):
                    candidates = list(merged_gainers.values())
                    candidates.sort(
                        key=lambda x: (
                            len(x.get("qm_timeframes", [])),
                            max(x.get("ret_1m") or 0, x.get("ret_3m") or 0, x.get("ret_6m") or 0)
                        ),
                        reverse=True
                    )
                elif qm_subview in ('stage2', 'confirmed_staged'):
                    candidates = list(stage2_map.values())
                    candidates.sort(key=lambda x: x.get("rs_rank") or 0, reverse=True)
                elif qm_subview == 'stage1':
                    candidates = [c for c in candidates if c.get("stage") == 1 or c.get("weinstein_stage") == 1]
                    candidates.sort(key=lambda x: x.get("rs_rank") or 0, reverse=True)
                elif qm_subview == 'stage3':
                    candidates = [c for c in candidates if c.get("stage") == 3 or c.get("weinstein_stage") == 3]
                    candidates.sort(key=lambda x: x.get("rs_rank") or 0, reverse=True)
                elif qm_subview == 'stage4':
                    candidates = [c for c in candidates if c.get("stage") == 4 or c.get("weinstein_stage") == 4]
                    candidates.sort(key=lambda x: x.get("rs_rank") or 0, reverse=True)
                elif qm_subview == 'leaders':
                    target_min_price = float(f.get("min_price", 10.0)) if f.get("min_price") is not None else 10.0
                    target_adr = float(f.get("min_adr_20d", 4.0)) if f.get("min_adr_20d") is not None else 4.0
                    target_rs = float(f.get("min_rs_percentile", 90)) if f.get("min_rs_percentile") is not None else 90.0
                    leaders_candidates = []
                    for c in candidates:
                        close = c.get("close")
                        adr = c.get("adr_20d")
                        rs = c.get("rs_rank")
                        sma_50 = c.get("sma_50")
                        ema_10 = c.get("ema_10")
                        ema_20 = c.get("ema_20")
                        surge = c.get("dist_from_52w_low") if c.get("dist_from_52w_low") is not None else c.get("surge_off_low_pct")

                        if (
                            close is not None and close >= target_min_price
                            and adr is not None and adr >= target_adr
                            and rs is not None and rs >= target_rs
                            and sma_50 is not None and close > sma_50
                            and (ema_10 is None or ema_20 is None or ema_10 > ema_20)
                            and surge is not None and surge >= 70.0
                        ):
                            sym = c["symbol"]
                            if sym in merged_gainers:
                                leaders_candidates.append(merged_gainers[sym])
                            else:
                                c["qm_timeframes"] = []
                                c["qm_ranks"] = {}
                                c["ma_aligned"] = bool(ema_10 and ema_20 and sma_50 and close and close > ema_10 and ema_10 > ema_20 and ema_20 > sma_50)
                                leaders_candidates.append(c)

                    leaders_candidates.sort(
                        key=lambda x: (x.get("rs_rank") or 0, x.get("dist_from_52w_low") or x.get("surge_off_low_pct") or 0),
                        reverse=True
                    )
                    candidates = leaders_candidates
                else:
                    # 'all': Union of Stage 2 candidates and All Gainers (1M/3M/6M)
                    combined_map = dict(stage2_map)
                    combined_map.update(merged_gainers)
                    candidates = list(combined_map.values())
                    candidates.sort(
                        key=lambda x: (
                            (1 if x.get("is_stage2") else 0) + len(x.get("qm_timeframes", [])),
                            x.get("rs_rank") or 0
                        ),
                        reverse=True
                    )

                # If enforce_stage2 is explicitly toggled by user in filters (and not already stage2 or leaders view)
                if f.get("enforce_stage2") and qm_subview not in ('stage2', 'confirmed_staged', 'leaders'):
                    candidates = [c for c in candidates if c.get("is_stage2")]
            else:
                for c in candidates:
                    ema_10 = c.get("ema_10")
                    ema_20 = c.get("ema_20")
                    sma_50 = c.get("sma_50")
                    close = c.get("close")
                    c["ma_aligned"] = bool(ema_10 and ema_20 and sma_50 and close and close > ema_10 and ema_10 > ema_20 and ema_20 > sma_50)

            # Optional dynamic sorting
            eff_sort_by = sort_by or f.get("sort_by")
            if eff_sort_by:
                eff_sort_order = str(sort_order or f.get("sort_order", "desc")).lower()
                is_reverse = eff_sort_order != "asc"
                candidates.sort(key=lambda x: (x.get(eff_sort_by) is not None, x.get(eff_sort_by) or 0), reverse=is_reverse)

            if not candidates:
                return []

            # 4. Forward performance calculation
            if compute_forward:
                try:
                    cand_symbols = [c["symbol"] for c in candidates]
                    symbols_str = ", ".join(f"'{s}'" for s in cand_symbols)
                    forward_rows = conn.execute(f"""
                        SELECT symbol, date, open, high, low, close 
                        FROM daily_bars 
                        WHERE symbol IN ({symbols_str}) AND date > CAST(? AS DATE)
                        ORDER BY symbol, date ASC
                    """, [actual_date_str]).fetchall()

                    sym_forward = defaultdict(list)
                    for sym, dt, op, h, l, cl in forward_rows:
                        sym_forward[sym].append((op, h, l, cl, dt))

                    for c in candidates:
                        symbol = c["symbol"]
                        f_bars = sym_forward.get(symbol, [])
                        if f_bars:
                            # Next Day Open is entry price
                            entry_bar = f_bars[0]
                            entry_dt = entry_bar[4]
                            entry_date_str = entry_dt.strftime("%Y-%m-%d") if hasattr(entry_dt, "strftime") else str(entry_dt)
                            entry_price = round(float(entry_bar[0]), 2)

                            c["entry_date"] = entry_date_str
                            c["entry_price"] = entry_price

                            # 5-Day Window
                            b5 = f_bars[:5]
                            close_5 = b5[-1][3]
                            c["return_5d"] = round(((close_5 - entry_price) / entry_price) * 100.0, 2)
                            max_h_5 = max(b[1] for b in b5)
                            c["max_runup_5d"] = round(((max_h_5 - entry_price) / entry_price) * 100.0, 2)
                            min_l_5 = min(b[2] for b in b5)
                            c["max_drawdown_5d"] = round(((min_l_5 - entry_price) / entry_price) * 100.0, 2)
                            c["forward_bars_count_5d"] = len(b5)

                            # 20-Day Window
                            b20 = f_bars[:20]
                            close_20 = b20[-1][3]
                            c["return_20d"] = round(((close_20 - entry_price) / entry_price) * 100.0, 2)
                            max_h_20 = max(b[1] for b in b20)
                            c["max_runup_20d"] = round(((max_h_20 - entry_price) / entry_price) * 100.0, 2)
                            min_l_20 = min(b[2] for b in b20)
                            c["max_drawdown_20d"] = round(((min_l_20 - entry_price) / entry_price) * 100.0, 2)
                            c["forward_bars_count_20d"] = len(b20)
                        else:
                            c["entry_date"] = None
                            c["entry_price"] = None
                            c["return_5d"] = None
                            c["max_runup_5d"] = None
                            c["max_drawdown_5d"] = None
                            c["forward_bars_count_5d"] = 0
                            c["return_20d"] = None
                            c["max_runup_20d"] = None
                            c["max_drawdown_20d"] = None
                            c["forward_bars_count_20d"] = 0
                except Exception as e:
                    print(f"Error calculating forward performance for candidates on {actual_date_str}: {e}")

            if candidates and compute_rs:
                try:
                    from application.services.group_radar_service import GroupRadarService
                    gr_service = GroupRadarService(self.get_db_path())
                    candidates = gr_service.enrich_stocks_with_groups(candidates, date=actual_date_str)
                except Exception as e:
                    logger.error(f"Error enriching candidates with groups on {actual_date_str}: {e}")

                try:
                    cand_symbols = list({c["symbol"] for c in candidates if c.get("symbol")})
                    if cand_symbols:
                        rs_query = """
                            WITH spy_bars AS (
                                SELECT date, close as spy_close 
                                FROM daily_bars 
                                WHERE symbol = 'SPY' AND date <= CAST(? AS DATE)
                            ),
                            stock_bars AS (
                                SELECT d.symbol, d.date, d.close, s.spy_close,
                                       (d.close / NULLIF(s.spy_close, 0)) * 100.0 as rs_line,
                                       ROW_NUMBER() OVER (PARTITION BY d.symbol ORDER BY d.date DESC) as rn
                                FROM daily_bars d
                                JOIN spy_bars s ON d.date = s.date
                                WHERE d.symbol IN (SELECT unnest(?)) AND d.date <= CAST(? AS DATE)
                            ),
                            rs_win AS (
                                SELECT symbol, date, close, rs_line, rn,
                                       MIN(rs_line) OVER (PARTITION BY symbol) as min_rs,
                                       MAX(rs_line) OVER (PARTITION BY symbol) as max_rs,
                                       MAX(rs_line) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) as prev_max_rs,
                                       MAX(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) as prev_max_close
                                FROM stock_bars
                                WHERE rn <= 252
                            )
                            SELECT symbol,
                                   ROUND(GREATEST(-1.0, LEAST(1.0, ((rs_line - min_rs) / NULLIF(max_rs - min_rs, 0)) * 2.0 - 1.0)), 2) as normalized_rs,
                                   (rs_line >= prev_max_rs AND close < prev_max_close) as is_rs_blue_dot,
                                   ROUND(rs_line, 2) as rs_line
                            FROM rs_win
                            WHERE rn = 1;
                        """
                        rs_rows = conn.execute(rs_query, [actual_date_str, cand_symbols, actual_date_str]).fetchall()
                        rs_data = {r[0]: {"normalized_rs": r[1], "is_rs_blue_dot": bool(r[2]), "rs_line": r[3]} for r in rs_rows}
                        for c in candidates:
                            sym = c.get("symbol")
                            if sym in rs_data:
                                c["normalized_rs"] = rs_data[sym]["normalized_rs"]
                                if not c.get("is_rs_blue_dot"):
                                    c["is_rs_blue_dot"] = rs_data[sym]["is_rs_blue_dot"]
                                c["rs_line"] = rs_data[sym]["rs_line"]
                            else:
                                c.setdefault("normalized_rs", None)
                                c.setdefault("is_rs_blue_dot", False)
                                c.setdefault("rs_line", None)
                except Exception as e:
                    logger.error(f"Error enriching candidates with normalized RS on {actual_date_str}: {e}")

            if sc_config and candidates:
                sc_tag = sc_config.get("tag") or "Others"
                sc_name = sc_config.get("name") or sc_config.get("id")
                is_parabolic_short = (screener_id == "parabolic_short")
                is_parabolic_long = (screener_id == "parabolic_long")
                for c in candidates:
                    if not c.get("setup_tag"):
                        c["setup_tag"] = sc_tag
                    if not c.get("setup_name"):
                        c["setup_name"] = sc_name
                    if not c.get("tags"):
                        c["tags"] = [sc_tag]
                    if is_parabolic_short:
                        c["parabolic_short_is_setup"] = True
                    elif is_parabolic_long:
                        c["parabolic_long_is_setup"] = True

            return candidates


    def get_stock_detail(self, symbol: str) -> Dict[str, Any]:
        symbol = symbol.upper()
        with self.get_read_only_conn() as conn:
            # Metadata
            meta = conn.execute("SELECT symbol, exchange, name, asset_type, active, ipo_date, sector, industry, next_earnings_date, market_cap, float_shares FROM symbols WHERE symbol = ?", [symbol]).fetchone()
            if not meta:
                return {}
                
            company_desc = COMPANY_DESCRIPTIONS.get(symbol)
            if not company_desc:
                c_name = (meta[2] or symbol).split(" Common Stock")[0].split(" Class")[0]
                company_desc = f"{c_name} operates in the {meta[6] or 'Equity'} sector ({meta[7] or 'Diversified'}), listed on the {meta[1]}."

            themes = []
            try:
                if not hasattr(self, "theme_service") or self.theme_service is None:
                    from application.services.theme_service import ThemeService
                    self.theme_service = ThemeService()
                themes = self.theme_service.get_themes_for_symbol(symbol)
            except Exception as e:
                logger.error(f"Error resolving themes for {symbol}: {e}")

            meta_dict = {
                "symbol": meta[0],
                "exchange": meta[1],
                "name": meta[2],
                "asset_type": meta[3],
                "active": meta[4],
                "ipo_date": meta[5] if len(meta) > 5 else None,
                "sector": meta[6] if len(meta) > 6 else None,
                "industry": meta[7] if len(meta) > 7 else None,
                "themes": themes,
                "theme": themes[0] if themes else None,
                "next_earnings_date": meta[8] if len(meta) > 8 else None,
                "market_cap": meta[9] if len(meta) > 9 else None,
                "float_shares": meta[10] if len(meta) > 10 else None,
                "description": company_desc
            }
            
            # Fundamentals
            funds = conn.execute("""
                SELECT report_date, fiscal_quarter, eps_diluted, eps_qoq_growth, total_revenue,
                       inst_holders_count, inst_holders_qoq_change, inst_ownership_pct, sponsorship_streak,
                       sales_yoy_growth, eps_seq_qoq_growth, sales_seq_qoq_growth, eps_ttm_yoy_growth, sales_ttm_yoy_growth
                FROM quarterly_fundamentals 
                WHERE symbol = ?
                ORDER BY fiscal_quarter DESC
            """, [symbol]).fetchall()
            
            fund_list = []
            for row in funds:
                fund_list.append({
                    "report_date": row[0].strftime("%Y-%m-%d") if hasattr(row[0], "strftime") else (str(row[0])[:10] if row[0] else None),
                    "fiscal_quarter": row[1],
                    "eps_diluted": row[2],
                    "eps_qoq_growth": row[3],
                    "total_revenue": row[4],
                    "inst_holders_count": row[5] if len(row) > 5 else None,
                    "inst_holders_qoq_change": row[6] if len(row) > 6 else None,
                    "inst_ownership_pct": row[7] if len(row) > 7 else None,
                    "sponsorship_streak": row[8] if len(row) > 8 else None,
                    "sales_yoy_growth": row[9] if len(row) > 9 else None,
                    "eps_seq_qoq_growth": row[10] if len(row) > 10 else None,
                    "sales_seq_qoq_growth": row[11] if len(row) > 11 else None,
                    "eps_ttm_yoy_growth": row[12] if len(row) > 12 else None,
                    "sales_ttm_yoy_growth": row[13] if len(row) > 13 else None,
                })

            # Institutional Sponsorship History
            s_rows = conn.execute("""
                SELECT 
                    i.fiscal_quarter,
                    i.report_date,
                    i.holders_count,
                    i.holders_qoq_change,
                    i.holders_growth_pct,
                    i.ownership_pct,
                    i.source,
                    qf.sponsorship_streak
                FROM institutional_sponsorship i
                LEFT JOIN quarterly_fundamentals qf 
                    ON i.symbol = qf.symbol AND i.fiscal_quarter = qf.fiscal_quarter
                WHERE i.symbol = ?
                ORDER BY i.fiscal_quarter DESC
            """, [symbol]).fetchall()

            if not s_rows:
                s_rows = conn.execute("""
                    SELECT 
                        fiscal_quarter,
                        report_date,
                        inst_holders_count,
                        inst_holders_qoq_change,
                        CASE WHEN inst_holders_count - inst_holders_qoq_change > 0 
                             THEN (inst_holders_qoq_change * 100.0 / (inst_holders_count - inst_holders_qoq_change))
                             ELSE NULL END as growth_pct,
                        inst_ownership_pct,
                        'fundamentals' as source,
                        sponsorship_streak
                    FROM quarterly_fundamentals
                    WHERE symbol = ? AND inst_holders_count IS NOT NULL
                    ORDER BY fiscal_quarter DESC
                """, [symbol]).fetchall()

            sponsorship_history = [
                {
                    "fiscal_quarter": r[0],
                    "report_date": r[1].strftime("%Y-%m-%d") if hasattr(r[1], "strftime") else (str(r[1])[:10] if r[1] else None),
                    "holders_count": r[2],
                    "holders_qoq_change": r[3],
                    "holders_growth_pct": round(r[4], 2) if r[4] is not None else None,
                    "ownership_pct": r[5],
                    "source": r[6],
                    "sponsorship_streak": r[7] if len(r) > 7 and r[7] is not None else 0
                }
                for r in s_rows
            ]
            latest_sponsorship = sponsorship_history[0] if sponsorship_history else None
            
            # Get latest RS, ATR, TI65, and Volume metrics (fast lookup with index)
            latest_bar = conn.execute("""
                SELECT rs_score, rs_rank, atr_20d, ti_65, COALESCE(dollar_vol_50d_ma, close * vol_50d_ma) as dollar_vol_50d_ma, vol_50d_ma, adr_20d, ret_1m, ret_3m, ret_6m, is_52w_high, high_52w, low_52w, dist_from_52w_high, ret_1y
                FROM daily_bars
                WHERE symbol = ?
                ORDER BY date DESC
                LIMIT 1
            """, [symbol]).fetchone()
            
            rs_score = latest_bar[0] if latest_bar else None
            rs_rank = latest_bar[1] if latest_bar else None
            atr_20d = latest_bar[2] if latest_bar else None
            ti_65 = latest_bar[3] if latest_bar else None
            dollar_vol_50d_ma = latest_bar[4] if latest_bar else None
            vol_50d_ma = latest_bar[5] if latest_bar else None
            adr_20d = latest_bar[6] if latest_bar and len(latest_bar) > 6 else None
            ret_1m = latest_bar[7] if latest_bar and len(latest_bar) > 7 else None
            ret_3m = latest_bar[8] if latest_bar and len(latest_bar) > 8 else None
            ret_6m = latest_bar[9] if latest_bar and len(latest_bar) > 9 else None
            is_rs_blue_dot = latest_bar[10] if latest_bar and len(latest_bar) > 10 else False
            high_52w = float(latest_bar[11]) if latest_bar and len(latest_bar) > 11 and latest_bar[11] is not None else None
            low_52w = float(latest_bar[12]) if latest_bar and len(latest_bar) > 12 and latest_bar[12] is not None else None
            dist_from_52w_high = float(latest_bar[13]) if latest_bar and len(latest_bar) > 13 and latest_bar[13] is not None else None
            ret_1y = latest_bar[14] if latest_bar and len(latest_bar) > 14 else None

            return {
                "metadata": meta_dict,
                "fundamentals": fund_list,
                "sponsorship_history": sponsorship_history,
                "sponsorship_summary": latest_sponsorship,
                "rs_score": rs_score,
                "rs_rank": rs_rank,
                "adr_20d": adr_20d if adr_20d is not None else atr_20d,
                "atr_20d": atr_20d,
                "ti_65": ti_65,
                "ret_1m": ret_1m,
                "ret_3m": ret_3m,
                "ret_6m": ret_6m,
                "ret_1y": ret_1y,
                "is_rs_blue_dot": bool(is_rs_blue_dot) if is_rs_blue_dot is not None else False,
                "dollar_vol_50d_ma": dollar_vol_50d_ma,
                "vol_50d_ma": vol_50d_ma,
                "high_52w": high_52w,
                "low_52w": low_52w,
                "dist_from_52w_high": dist_from_52w_high,
                "metrics": {
                    "high_52w": high_52w,
                    "low_52w": low_52w,
                    "dist_from_52w_high": dist_from_52w_high,
                    "vol_50d_ma": vol_50d_ma,
                    "dollar_vol_50d_ma": dollar_vol_50d_ma,
                    "market_cap": meta_dict.get("market_cap"),
                    "rs_rank": rs_rank,
                    "ti_65": ti_65,
                    "adr_20d": adr_20d if adr_20d is not None else atr_20d,
                    "ret_1m": ret_1m,
                    "ret_3m": ret_3m,
                    "ret_6m": ret_6m,
                    "ret_1y": ret_1y
                },
                "market_cap": meta_dict.get("market_cap"),
                "next_earnings_date": meta_dict.get("next_earnings_date"),
                "sector": meta_dict.get("sector"),
                "industry": meta_dict.get("industry"),
                "themes": themes,
                "theme": themes[0] if themes else None
            }


    def get_stock_prices(self, symbol: str, limit: Optional[int] = None, timeframe: str = "daily") -> List[Dict[str, Any]]:
        symbol = symbol.upper()
        tf = (timeframe or "daily").strip().lower()

        if limit is None:
            limit = 750
        elif limit <= 0:
            limit = None

        self._ensure_spy_cache()

        if tf == "weekly":
            with self.get_read_only_conn() as conn:
                if limit and limit > 0:
                    lookback_days = (limit + 60) * 7
                    rows = conn.execute("""
                        WITH sym_recent AS (
                            SELECT date, open, high, low, close, volume, rs_rank, ti_65,
                                   date_trunc('week', date)::DATE as week_start
                            FROM daily_bars 
                            WHERE symbol = ? 
                            ORDER BY date DESC 
                            LIMIT ?
                        ),
                        sym_ordered AS (
                            SELECT * FROM sym_recent ORDER BY date ASC
                        )
                        SELECT 
                            week_start as date,
                            FIRST(open ORDER BY date ASC) as open,
                            MAX(high) as high,
                            MIN(low) as low,
                            LAST(close ORDER BY date ASC) as close,
                            SUM(volume) as volume,
                            LAST(rs_rank ORDER BY date ASC) as rs_rank,
                            LAST(ti_65 ORDER BY date ASC) as ti_65
                        FROM sym_ordered
                        GROUP BY week_start
                        ORDER BY week_start ASC
                    """, [symbol, lookback_days]).fetchall()
                else:
                    rows = conn.execute("""
                        WITH sym_daily AS (
                            SELECT date, open, high, low, close, volume, rs_rank, ti_65,
                                   date_trunc('week', date)::DATE as week_start
                            FROM daily_bars 
                            WHERE symbol = ?
                        ),
                        sym_ordered AS (
                            SELECT * FROM sym_daily ORDER BY date ASC
                        )
                        SELECT 
                            week_start as date,
                            FIRST(open ORDER BY date ASC) as open,
                            MAX(high) as high,
                            MIN(low) as low,
                            LAST(close ORDER BY date ASC) as close,
                            SUM(volume) as volume,
                            LAST(rs_rank ORDER BY date ASC) as rs_rank,
                            LAST(ti_65 ORDER BY date ASC) as ti_65
                        FROM sym_ordered
                        GROUP BY week_start
                        ORDER BY week_start ASC
                    """, [symbol]).fetchall()

            bars_list = []
            rs_lines = []
            closes = []
            for i, r in enumerate(rows):
                d, o, h, l, cl, v, rs_r, ti = r
                sc = self._spy_weekly_cache.get(d)
                rsl = round((cl / sc * 100.0), 4) if sc else None

                # SMAs: 10w, 30w, 40w
                window_10 = [rows[j][4] for j in range(max(0, i - 9), i + 1)]
                sma_10w = round(sum(window_10) / len(window_10), 2) if len(window_10) == 10 else None

                window_30 = [rows[j][4] for j in range(max(0, i - 29), i + 1)]
                sma_30w = round(sum(window_30) / len(window_30), 2) if len(window_30) == 30 else None

                window_40 = [rows[j][4] for j in range(max(0, i - 39), i + 1)]
                sma_40w = round(sum(window_40) / len(window_40), 2) if len(window_40) == 40 else None

                prev_rsl_max = max(rs_lines[-52:]) if rs_lines else None
                prev_c_max = max(closes[-52:]) if closes else None
                bd = bool(rsl and prev_rsl_max and rsl >= prev_rsl_max and prev_c_max and cl < prev_c_max)
                rs_lines.append(rsl if rsl is not None else -999999)
                closes.append(cl)

                bars_list.append({
                    "symbol": symbol,
                    "time": d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else (str(d)[:10] if d else None),
                    "open": float(o) if o is not None else 0.0,
                    "high": float(h) if h is not None else 0.0,
                    "low": float(l) if l is not None else 0.0,
                    "close": float(cl) if cl is not None else 0.0,
                    "volume": float(v) if v is not None else 0.0,
                    "sma_10w": sma_10w,
                    "sma_30w": sma_30w,
                    "sma_40w": sma_40w,
                    "rs_rank": rs_r,
                    "ti_65": ti,
                    "rs_line": rsl,
                    "is_rs_blue_dot": bd
                })

            if limit and len(bars_list) > limit:
                bars_list = bars_list[-limit:]
            return bars_list

        elif tf == "monthly":
            with self.get_read_only_conn() as conn:
                rows = conn.execute("""
                    WITH sym_daily AS (
                        SELECT date, open, high, low, close, volume, rs_rank, ti_65,
                               date_trunc('month', date)::DATE as month_start
                        FROM daily_bars 
                        WHERE symbol = ?
                    ),
                    sym_ordered AS (
                        SELECT * FROM sym_daily ORDER BY date ASC
                    )
                    SELECT 
                        month_start as date,
                        FIRST(open ORDER BY date ASC) as open,
                        MAX(high) as high,
                        MIN(low) as low,
                        LAST(close ORDER BY date ASC) as close,
                        SUM(volume) as volume,
                        LAST(rs_rank ORDER BY date ASC) as rs_rank,
                        LAST(ti_65 ORDER BY date ASC) as ti_65
                    FROM sym_ordered
                    GROUP BY month_start
                    ORDER BY month_start ASC
                """, [symbol]).fetchall()

            bars_list = []
            for r in rows:
                d, o, h, l, cl, v, rs_r, ti = r
                bars_list.append({
                    "symbol": symbol,
                    "time": d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else (str(d)[:10] if d else None),
                    "open": float(o) if o is not None else 0.0,
                    "high": float(h) if h is not None else 0.0,
                    "low": float(l) if l is not None else 0.0,
                    "close": float(cl) if cl is not None else 0.0,
                    "volume": float(v) if v is not None else 0.0,
                    "rs_rank": rs_r,
                    "ti_65": ti,
                })

            if limit and len(bars_list) > limit:
                bars_list = bars_list[-limit:]
            return bars_list

        elif tf == "yearly":
            with self.get_read_only_conn() as conn:
                rows = conn.execute("""
                    WITH sym_daily AS (
                        SELECT date, open, high, low, close, volume, rs_rank, ti_65,
                               date_trunc('year', date)::DATE as year_start
                        FROM daily_bars 
                        WHERE symbol = ?
                    ),
                    sym_ordered AS (
                        SELECT * FROM sym_daily ORDER BY date ASC
                    )
                    SELECT 
                        year_start as date,
                        FIRST(open ORDER BY date ASC) as open,
                        MAX(high) as high,
                        MIN(low) as low,
                        LAST(close ORDER BY date ASC) as close,
                        SUM(volume) as volume,
                        LAST(rs_rank ORDER BY date ASC) as rs_rank,
                        LAST(ti_65 ORDER BY date ASC) as ti_65
                    FROM sym_ordered
                    GROUP BY year_start
                    ORDER BY year_start ASC
                """, [symbol]).fetchall()

            bars_list = []
            for r in rows:
                d, o, h, l, cl, v, rs_r, ti = r
                bars_list.append({
                    "symbol": symbol,
                    "time": d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else (str(d)[:10] if d else None),
                    "year": d.year if hasattr(d, "year") else int(str(d)[:4]),
                    "open": float(o) if o is not None else 0.0,
                    "high": float(h) if h is not None else 0.0,
                    "low": float(l) if l is not None else 0.0,
                    "close": float(cl) if cl is not None else 0.0,
                    "volume": float(v) if v is not None else 0.0,
                    "rs_rank": rs_r,
                    "ti_65": ti,
                })

            if limit and len(bars_list) > limit:
                bars_list = bars_list[-limit:]
            return bars_list

        # Daily timeframe
        sym_curve_5m = None
        with self.get_read_only_conn() as conn:
            try:
                db_tables = {t[0] for t in conn.execute("SHOW TABLES").fetchall()}
                if "intraday_volume_profiles" in db_tables:
                    prof_row = conn.execute(
                        "SELECT curve_5m FROM intraday_volume_profiles WHERE symbol = ?",
                        [symbol],
                    ).fetchone()
                    if prof_row and prof_row[0] and len(prof_row[0]) == 78:
                        sym_curve_5m = list(prof_row[0])
            except Exception:
                sym_curve_5m = None

            if limit and limit > 0:
                lookback = limit + 260
                rows = conn.execute("""
                    SELECT date, open, high, low, close, volume, sma_50, sma_150, sma_200, rs_rank, ti_65, vol_50d_ma, high_52w, low_52w, dist_from_52w_high, atr_20d, adr_20d
                    FROM daily_bars
                    WHERE symbol = ?
                    ORDER BY date DESC
                    LIMIT ?
                """, [symbol, lookback]).fetchall()
            else:
                rows = conn.execute("""
                    SELECT date, open, high, low, close, volume, sma_50, sma_150, sma_200, rs_rank, ti_65, vol_50d_ma, high_52w, low_52w, dist_from_52w_high, atr_20d, adr_20d
                    FROM daily_bars
                    WHERE symbol = ?
                    ORDER BY date ASC
                """, [symbol]).fetchall()

        if limit and limit > 0:
            rows.reverse()

        from application.engine.expression import get_current_et_date_str, get_intraday_volume_fraction
        today_et_str = get_current_et_date_str()

        bars_list = []
        rs_lines = []
        closes = []
        prior_vols = []
        for r in rows:
            d, o, h, l, cl, v, s50, s150, s200, rs_r, ti, v50m, h52, l52, d52h, atr, adr = r
            d_str = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else (str(d)[:10] if d else None)
            sc = self._spy_daily_cache.get(d)
            rsl = round((cl / sc * 100.0), 4) if sc else None
            prev_rsl_max = max(rs_lines[-252:]) if rs_lines else None
            prev_c_max = max(closes[-252:]) if closes else None
            bd = bool(rsl and prev_rsl_max and rsl >= prev_rsl_max and prev_c_max and cl < prev_c_max)
            rs_lines.append(rsl if rsl is not None else -999999)
            closes.append(cl)

            vol_num = float(v) if v is not None else 0.0
            vol_20d_ma = (sum(prior_vols[-20:]) / len(prior_vols[-20:])) if prior_vols else (float(v50m) if v50m is not None else None)
            if d_str == today_et_str:
                vol_frac = get_intraday_volume_fraction(target_date=d_str)
                proj_rvol = round(vol_num / (vol_20d_ma * vol_frac), 2) if (vol_20d_ma and vol_20d_ma > 0 and vol_frac > 0) else None
            else:
                proj_rvol = round(vol_num / vol_20d_ma, 2) if (vol_20d_ma and vol_20d_ma > 0) else None
            prior_vols.append(vol_num)

            ext_atr_50 = round(((cl - s50) / s50) / (atr / 100.0), 2) if (cl and s50 and s50 > 0 and atr and atr > 0) else None

            bars_list.append({
                "symbol": symbol,
                "time": d_str,
                "open": float(o) if o is not None else 0.0,
                "high": float(h) if h is not None else 0.0,
                "low": float(l) if l is not None else 0.0,
                "close": float(cl) if cl is not None else 0.0,
                "volume": vol_num,
                "vol_20d_ma": round(vol_20d_ma, 0) if vol_20d_ma is not None else None,
                "vol_50d_ma": float(v50m) if v50m is not None else None,
                "proj_rvol": proj_rvol,
                "high_52w": float(h52) if h52 is not None else None,
                "low_52w": float(l52) if l52 is not None else None,
                "dist_from_52w_high": float(d52h) if d52h is not None else None,
                "sma_50": float(s50) if s50 is not None else None,
                "sma_150": float(s150) if s150 is not None else None,
                "sma_200": float(s200) if s200 is not None else None,
                "rs_rank": rs_r,
                "ti_65": ti,
                "rs_line": rsl,
                "is_rs_blue_dot": bd,
                "atr_20d": float(atr) if atr is not None else None,
                "adr_20d": float(adr) if adr is not None else None,
                "ext_atr_50": ext_atr_50
            })

        if limit and len(bars_list) > limit:
            bars_list = bars_list[-limit:]
        return bars_list

    def fetch_earnings_history(self, symbol: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Fetches up to `limit` quarterly earnings reports (up to 25 years) from yfinance and caches them in DuckDB."""
        symbol = symbol.upper().strip()
        import yfinance as yf
        import pandas as pd
        ticker = yf.Ticker(symbol)
        try:
            ed = ticker.get_earnings_dates(limit=limit)
        except Exception as e:
            logger.debug(f"get_earnings_dates(limit={limit}) failed for {symbol}: {e}, falling back to earnings_dates")
            ed = getattr(ticker, "earnings_dates", None)

        new_records = []
        if ed is not None and not ed.empty:
            for dt, row in ed.iterrows():
                if pd.isna(dt):
                    continue
                d_str = dt.strftime("%Y-%m-%d") if hasattr(dt, "strftime") else str(dt)[:10]
                est = float(row["EPS Estimate"]) if "EPS Estimate" in row and not pd.isna(row["EPS Estimate"]) else None
                act = float(row["Reported EPS"]) if "Reported EPS" in row and not pd.isna(row["Reported EPS"]) else None
                surp = float(row["Surprise(%)"]) if "Surprise(%)" in row and not pd.isna(row["Surprise(%)"]) else None
                hour = dt.hour if hasattr(dt, "hour") else 0
                tod = "amc" if hour >= 15 else ("bmo" if hour <= 10 and hour > 0 else None)
                new_records.append({
                    "symbol": symbol,
                    "earnings_date": d_str,
                    "eps_estimate": est,
                    "eps_actual": act,
                    "surprise_pct": surp,
                    "time_of_day": tod
                })

        # Fallback to ticker.calendar for upcoming earnings date if not present
        try:
            cal = getattr(ticker, "calendar", None)
            if cal is not None:
                cal_ed = cal.get("Earnings Date") if isinstance(cal, dict) else (cal.loc["Earnings Date"] if hasattr(cal, "loc") and "Earnings Date" in cal.index else None)
                if cal_ed is not None:
                    first_d = cal_ed[0] if isinstance(cal_ed, (list, tuple)) and len(cal_ed) > 0 else cal_ed
                    cal_d_str = first_d.strftime("%Y-%m-%d") if hasattr(first_d, "strftime") else str(first_d)[:10]
                    if cal_d_str and len(cal_d_str) == 10 and not any(r["earnings_date"] == cal_d_str for r in new_records):
                        new_records.append({
                            "symbol": symbol,
                            "earnings_date": cal_d_str,
                            "eps_estimate": None,
                            "eps_actual": None,
                            "surprise_pct": None,
                            "time_of_day": None
                        })
        except Exception:
            pass

        if not new_records:
            return []

        # Deduplicate by earnings_date, preferring entries with reported actuals
        deduped = {}
        for nr in new_records:
            d = nr["earnings_date"]
            if d not in deduped:
                deduped[d] = nr
            elif nr["eps_actual"] is not None and deduped[d]["eps_actual"] is None:
                deduped[d] = nr

        records_to_save = list(deduped.values())
        try:
            with self.get_write_conn() as write_conn:
                df = pd.DataFrame(records_to_save)
                columns = ["symbol", "earnings_date", "eps_estimate", "eps_actual", "surprise_pct", "time_of_day"]
                for col in columns:
                    if col not in df.columns:
                        df[col] = None
                df = df[columns]
                write_conn.execute("CREATE OR REPLACE TEMP TABLE temp_earnings_calendar AS SELECT * FROM df")
                write_conn.execute("""
                    INSERT OR REPLACE INTO earnings_calendar (symbol, earnings_date, eps_estimate, eps_actual, surprise_pct, time_of_day)
                    SELECT symbol, CAST(earnings_date AS DATE), CAST(eps_estimate AS DOUBLE), CAST(eps_actual AS DOUBLE), CAST(surprise_pct AS DOUBLE), CAST(time_of_day AS VARCHAR)
                    FROM temp_earnings_calendar
                """)
        except Exception as write_err:
            logger.warning(f"Failed to cache earnings for {symbol}: {write_err}")

        return [{
            "date": r["earnings_date"],
            "eps_estimate": r["eps_estimate"],
            "eps_actual": r["eps_actual"],
            "surprise_pct": r["surprise_pct"],
            "time_of_day": r["time_of_day"]
        } for r in records_to_save]

    def get_stock_earnings(self, symbol: str, fetch_live: bool = False) -> List[Dict[str, Any]]:
        """Retrieves historical and upcoming earnings report dates, estimates, actuals, and surprise % for a symbol."""
        symbol = symbol.upper().strip()

        # 1. First read existing records from earnings_calendar
        existing_rows = []
        with self.get_read_only_conn() as conn:
            try:
                existing_rows = conn.execute("""
                    SELECT earnings_date, eps_estimate, eps_actual, surprise_pct, time_of_day
                    FROM earnings_calendar
                    WHERE symbol = ?
                    ORDER BY earnings_date ASC
                """, [symbol]).fetchall()
            except Exception:
                pass

        records = []
        for r in existing_rows:
            records.append({
                "date": r[0].strftime("%Y-%m-%d") if hasattr(r[0], "strftime") else str(r[0])[:10],
                "eps_estimate": float(r[1]) if r[1] is not None else None,
                "eps_actual": float(r[2]) if r[2] is not None else None,
                "surprise_pct": float(r[3]) if r[3] is not None else None,
                "time_of_day": r[4]
            })

        # 2. Determine if we should fetch deeper history from yfinance:
        # - Explicit fetch_live=True
        # - Empty database records
        # - Truncated history (e.g. <= 28 legacy records starting in 2019+ for a company with older IPO)
        should_fetch = fetch_live or (len(records) == 0)
        if not should_fetch and len(records) <= 28:
            earliest_d = records[0]["date"] if records else None
            if earliest_d and earliest_d >= "2019-01-01":
                with self.get_read_only_conn() as conn:
                    try:
                        row = conn.execute("SELECT ipo_date FROM symbols WHERE symbol = ?", [symbol]).fetchone()
                        if row and row[0] and str(row[0]) < "2019-01-01":
                            should_fetch = True
                    except Exception:
                        pass

        if should_fetch:
            try:
                fetched = self.fetch_earnings_history(symbol, limit=100)
                if fetched:
                    records = fetched
            except Exception as e:
                logger.warning(f"Could not fetch live earnings dates for {symbol}: {e}")

        # 3. Ensure symbols.next_earnings_date is represented if available
        with self.get_read_only_conn() as conn:
            try:
                sym_row = conn.execute("SELECT next_earnings_date FROM symbols WHERE symbol = ?", [symbol]).fetchone()
                if sym_row and sym_row[0]:
                    next_ed = str(sym_row[0])[:10]
                    if not any(r["date"] == next_ed for r in records):
                        records.append({
                            "date": next_ed,
                            "eps_estimate": None,
                            "eps_actual": None,
                            "surprise_pct": None,
                            "time_of_day": None
                        })
            except Exception:
                pass

        records = sorted(records, key=lambda x: x["date"])
        return records

    def get_stock_financials(self, symbol: str) -> Dict[str, Any]:
        symbol = symbol.upper()
        # Verify symbol exists
        with self.get_read_only_conn() as conn:
            meta = conn.execute("SELECT name FROM symbols WHERE symbol = ?", [symbol]).fetchone()
            if not meta:
                return {}
        
        import yfinance as yf
        import pandas as pd

        try:
            ticker = yf.Ticker(symbol)
            # Fetch annual financials (fall back to financials if income_stmt is empty)
            ann_stmt = ticker.income_stmt
            if ann_stmt is None or ann_stmt.empty:
                ann_stmt = ticker.financials
            # Fetch quarterly financials (fall back to quarterly_financials)
            qtr_stmt = ticker.quarterly_income_stmt
            if qtr_stmt is None or qtr_stmt.empty:
                qtr_stmt = ticker.quarterly_financials
        except Exception:
            ann_stmt = None
            qtr_stmt = None

        # Row extraction helper
        def get_row(df, keys):
            if df is None or df.empty:
                return pd.Series(dtype=float)
            for k in keys:
                if k in df.index:
                    return df.loc[k]
            return pd.Series(index=df.columns, dtype=float)

        # 1. Process annual financials
        yearly_data = []
        if ann_stmt is not None and not ann_stmt.empty:
            eps_ann = get_row(ann_stmt, ['Diluted EPS', 'Basic EPS'])
            rev_ann = get_row(ann_stmt, ['Total Revenue', 'Operating Revenue'])
            years = sorted(list(ann_stmt.columns))
            
            for y in years:
                val_eps = eps_ann.get(y)
                val_rev = rev_ann.get(y)
                
                # Check for nan/pandas Series structures
                val_eps = float(val_eps) if val_eps is not None and not pd.isna(val_eps) else None
                val_rev = float(val_rev) if val_rev is not None and not pd.isna(val_rev) else None
                
                # YoY Change
                prev_y = next((x for x in years if x.year == y.year - 1), None)
                eps_chg = None
                if prev_y is not None:
                    val_eps_prev = eps_ann.get(prev_y)
                    if val_eps_prev is not None and not pd.isna(val_eps_prev) and val_eps_prev != 0 and val_eps is not None:
                        eps_chg = float(((val_eps - val_eps_prev) / abs(val_eps_prev)) * 100)
                        
                rev_chg = None
                if prev_y is not None:
                    val_rev_prev = rev_ann.get(prev_y)
                    if val_rev_prev is not None and not pd.isna(val_rev_prev) and val_rev_prev != 0 and val_rev is not None:
                        rev_chg = float(((val_rev - val_rev_prev) / val_rev_prev) * 100)
                        
                yearly_data.append({
                    "year": y.year,
                    "eps": val_eps,
                    "eps_pct_change": eps_chg,
                    "sales": val_rev / 1e6 if val_rev else None,  # in millions
                    "sales_pct_change": rev_chg
                })

        # 2. Process quarterly financials
        quarterly_data = []
        if qtr_stmt is not None and not qtr_stmt.empty:
            eps_qtr = get_row(qtr_stmt, ['Diluted EPS', 'Basic EPS'])
            rev_qtr = get_row(qtr_stmt, ['Total Revenue', 'Operating Revenue'])
            net_qtr = get_row(qtr_stmt, ['Net Income', 'Net Income Common Stockholders'])
            dates = sorted(list(qtr_stmt.columns))
            
            for d in dates:
                val_eps = eps_qtr.get(d)
                val_rev = rev_qtr.get(d)
                val_net = net_qtr.get(d)
                
                val_eps = float(val_eps) if val_eps is not None and not pd.isna(val_eps) else None
                val_rev = float(val_rev) if val_rev is not None and not pd.isna(val_rev) else None
                val_net = float(val_net) if val_net is not None and not pd.isna(val_net) else None
                
                # YoY Change (Prior year same quarter)
                prior_d = next((x for x in dates if x.year == d.year - 1 and abs(x.month - d.month) <= 1), None)
                eps_chg = None
                if prior_d is not None:
                    val_eps_prev = eps_qtr.get(prior_d)
                    if val_eps_prev is not None and not pd.isna(val_eps_prev) and val_eps_prev != 0 and val_eps is not None:
                        eps_chg = float(((val_eps - val_eps_prev) / abs(val_eps_prev)) * 100)
                        
                rev_chg = None
                if prior_d is not None:
                    val_rev_prev = rev_qtr.get(prior_d)
                    if val_rev_prev is not None and not pd.isna(val_rev_prev) and val_rev_prev != 0 and val_rev is not None:
                        rev_chg = float(((val_rev - val_rev_prev) / val_rev_prev) * 100)
                        
                net_margin = None
                if val_rev and val_net:
                    net_margin = float((val_net / val_rev) * 100)
                    
                q_num = ((d.month - 1) // 3) + 1
                quarterly_data.append({
                    "date": d.strftime("%Y-%m-%d"),
                    "quarter_str": f"Q{q_num} {d.year}",
                    "eps": val_eps,
                    "eps_pct_change": eps_chg,
                    "sales": val_rev / 1e6 if val_rev else None,
                    "sales_pct_change": rev_chg,
                    "net_margin": net_margin
                })
                
        # If yfinance quarterly is empty/partial, merge with database historical records
        with self.get_read_only_conn() as conn:
            db_funds = conn.execute("""
                SELECT fiscal_quarter, eps_diluted, eps_qoq_growth, total_revenue, sales_yoy_growth
                FROM quarterly_fundamentals
                WHERE symbol = ?
                ORDER BY fiscal_quarter DESC
            """, [symbol]).fetchall()
            
        existing_quarters = {q["quarter_str"]: q for q in quarterly_data}
        
        for row in db_funds:
            fq = row[0]
            parts = fq.split("-Q")
            if len(parts) != 2:
                continue
            yr, q_num = parts[0], parts[1]
            q_str = f"Q{q_num} {yr}"
            
            if q_str not in existing_quarters:
                eps_val = float(row[1]) if row[1] is not None else None
                eps_chg = float(row[2]) if row[2] is not None else None
                rev_val = float(row[3]) / 1e6 if row[3] is not None else None
                sales_chg = float(row[4]) if len(row) > 4 and row[4] is not None else None
                
                quarterly_data.append({
                    "date": f"{yr}-{(int(q_num)-1)*3+1:02d}-01",
                    "quarter_str": q_str,
                    "eps": eps_val,
                    "eps_pct_change": eps_chg,
                    "sales": rev_val,
                    "sales_pct_change": sales_chg,
                    "net_margin": None
                })
            else:
                q_item = existing_quarters[q_str]
                if q_item.get("sales_pct_change") is None and len(row) > 4 and row[4] is not None:
                    q_item["sales_pct_change"] = float(row[4])
                if q_item.get("eps_pct_change") is None and row[2] is not None:
                    q_item["eps_pct_change"] = float(row[2])
                
        quarterly_data = sorted(quarterly_data, key=lambda x: x["date"], reverse=True)
        quarterly_data = quarterly_data[:8]
        quarterly_data = list(reversed(quarterly_data))
        
        # 3. Extract next upcoming earnings date
        next_earnings_date = None
        if ticker is not None:
            try:
                cal = ticker.calendar
                if cal is not None:
                    if isinstance(cal, dict):
                        ed = cal.get("Earnings Date") or cal.get("Earnings High") or cal.get("Earnings Average")
                        if ed is not None:
                            if isinstance(ed, (list, tuple)) and len(ed) > 0:
                                first_d = ed[0]
                                if hasattr(first_d, "strftime"):
                                    next_earnings_date = first_d.strftime("%Y-%m-%d")
                                elif isinstance(first_d, str):
                                    next_earnings_date = first_d[:10]
                            elif hasattr(ed, "strftime"):
                                next_earnings_date = ed.strftime("%Y-%m-%d")
                    elif hasattr(cal, "index") and hasattr(cal, "loc"):
                        if "Earnings Date" in cal.index:
                            val = cal.loc["Earnings Date"]
                            if hasattr(val, "iloc") and len(val) > 0:
                                first_d = val.iloc[0]
                                if hasattr(first_d, "strftime"):
                                    next_earnings_date = first_d.strftime("%Y-%m-%d")
                                elif isinstance(first_d, str):
                                    next_earnings_date = first_d[:10]
            except Exception:
                pass

            if not next_earnings_date:
                try:
                    ed_df = ticker.earnings_dates
                    if ed_df is not None and not ed_df.empty:
                        now = pd.Timestamp.now(tz=ed_df.index.tz) if ed_df.index.tz is not None else pd.Timestamp.now()
                        future = ed_df[ed_df.index >= now].sort_index()
                        if not future.empty:
                            next_dt = future.index[0]
                            if hasattr(next_dt, "strftime"):
                                next_earnings_date = next_dt.strftime("%Y-%m-%d")
                            else:
                                next_earnings_date = str(next_dt)[:10]
                except Exception:
                    pass

        # If not fetched live or yfinance unavailable, fallback to cached next_earnings_date from symbols table
        if not next_earnings_date:
            with self.get_read_only_conn() as conn:
                cached_res = conn.execute("SELECT next_earnings_date FROM symbols WHERE symbol = ?", [symbol]).fetchone()
                if cached_res and cached_res[0]:
                    next_earnings_date = str(cached_res[0])
        else:
            # Persist newly retrieved next_earnings_date to DuckDB symbols table
            try:
                with self.get_write_conn() as write_conn:
                    write_conn.execute("UPDATE symbols SET next_earnings_date = ?, last_updated = CURRENT_TIMESTAMP WHERE symbol = ?", [next_earnings_date, symbol])
            except Exception:
                pass

        return {
            "symbol": symbol,
            "name": meta[0],
            "next_earnings_date": next_earnings_date,
            "yearly_financials": sorted(yearly_data, key=lambda x: x["year"]),
            "quarterly_financials": quarterly_data
        }

    def execute_sql_query(self, query: str) -> Dict[str, Any]:
        query = query.strip()
        try:
            with self.get_read_only_conn() as conn:
                cursor = conn.execute(query)
                
                # Fetch headers
                if cursor.description:
                    columns = [col[0] for col in cursor.description]
                else:
                    columns = ["Status"]
                    
                rows = cursor.fetchall()
                
                # Format row values to be JSON-serializable
                formatted_rows = []
                for row in rows:
                    formatted_row = []
                    for val in row:
                        if val is None:
                            formatted_row.append(None)
                        elif isinstance(val, (int, float, str, bool)):
                            formatted_row.append(val)
                        else:
                            # Convert date, datetime, bytearrays, etc. to strings
                            formatted_row.append(str(val))
                    formatted_rows.append(formatted_row)
                    
                return {
                    "columns": columns,
                    "rows": formatted_rows,
                    "count": len(formatted_rows)
                }
        except Exception as e:
            return {
                "error": str(e),
                "columns": ["Error"],
                "rows": [[str(e)]],
                "count": 0
            }

    def get_market_monitor(self, limit: int = 252, force_refresh: bool = False, as_of_date: Optional[str] = None) -> Dict[str, Any]:
        """Calculates Stockbee Market Monitor metrics across recent trading days with in-memory caching."""
        cache_key = (limit if limit and limit > 0 else 252, as_of_date)
        now = time.time()
        # Serve from memory cache if available and fresh (10-minute TTL)
        if not force_refresh and cache_key in self._market_monitor_cache and (now - self._cache_timestamp < 600):
            cached = self._market_monitor_cache[cache_key]
            if not as_of_date and isinstance(cached, dict) and isinstance(cached.get("summary"), dict):
                try:
                    from application.services.cross_asset_service import cross_asset_service
                    latest_cross = cross_asset_service.get_cached_data()
                    if latest_cross is not None:
                        cached["summary"]["cross_asset"] = latest_cross
                except Exception:
                    pass
            return cached

        lookback_needed = (limit if limit and limit > 0 else 252) + 120
        date_filter_qqq = f"AND date <= '{as_of_date}'" if as_of_date else "AND date <= CURRENT_DATE"
        date_filter_bars = f"AND db.date <= '{as_of_date}'" if as_of_date else "AND db.date <= CURRENT_DATE"
        date_filter_bm = f"AND date <= '{as_of_date}'" if as_of_date else "AND date <= CURRENT_DATE"

        query = f"""
            WITH cutoff AS (
                SELECT MIN(date) as min_date FROM (
                    SELECT date FROM daily_bars WHERE symbol = 'QQQ' {date_filter_qqq} ORDER BY date DESC LIMIT {lookback_needed}
                )
            ),
            filtered_bars AS (
                SELECT 
                    db.symbol, 
                    db.date, 
                    db.close, 
                    db.high,
                    db.low,
                    db.high_52w,
                    db.low_52w,
                    db.is_52w_high,
                    db.volume, 
                    s.market_cap,
                    db.weinstein_stage,
                    db.sma_50,
                    db.sma_150,
                    db.sma_200,
                    db.dist_from_52w_high,
                    db.dist_from_52w_low,
                    db.ret_6m
                FROM daily_bars db
                JOIN cutoff c ON db.date >= c.min_date
                LEFT JOIN symbols s ON db.symbol = s.symbol
                WHERE 1=1 {date_filter_bars}
            ),
            daily_gains AS (
                SELECT 
                    symbol,
                    date,
                    close,
                    high,
                    low,
                    high_52w,
                    low_52w,
                    is_52w_high,
                    volume,
                    market_cap,
                    LAG(close, 1) OVER (PARTITION BY symbol ORDER BY date) as prev_close,
                    LAG(close, 20) OVER (PARTITION BY symbol ORDER BY date) as close_20d_ago,
                    LAG(close, 65) OVER (PARTITION BY symbol ORDER BY date) as close_65d_ago,
                    LAG(sma_150, 20) OVER (PARTITION BY symbol ORDER BY date) as sma_150_20d_ago,
                    LAG(sma_200, 20) OVER (PARTITION BY symbol ORDER BY date) as sma_200_20d_ago,
                    weinstein_stage,
                    sma_50,
                    sma_150,
                    sma_200,
                    dist_from_52w_high,
                    dist_from_52w_low,
                    ret_6m
                FROM filtered_bars
            ),
            daily_counts AS (
                SELECT 
                    date,
                    COUNT(CASE WHEN prev_close > 0 AND close > prev_close THEN 1 END) as advancers,
                    COUNT(CASE WHEN prev_close > 0 AND close < prev_close THEN 1 END) as decliners,
                    COUNT(CASE WHEN prev_close > 0 AND close = prev_close THEN 1 END) as unchanged,
                    COUNT(CASE WHEN prev_close > 0 THEN 1 END) as total_active,
                    COUNT(CASE WHEN prev_close > 0 AND (is_52w_high = true OR high >= high_52w) THEN 1 END) as new_highs,
                    COUNT(CASE WHEN prev_close > 0 AND low <= low_52w THEN 1 END) as new_lows,
                    COUNT(CASE WHEN prev_close > 0 AND ((close - prev_close)/prev_close)*100 >= 4.0 THEN 1 END) as gainers_4pct,
                    COUNT(CASE WHEN prev_close > 0 AND ((close - prev_close)/prev_close)*100 <= -4.0 THEN 1 END) as losers_4pct,
                    SUM(CASE WHEN prev_close > 0 AND close > prev_close AND market_cap IS NOT NULL 
                             THEN market_cap * ((close - prev_close) / prev_close) ELSE 0 END) as cap_increased,
                    SUM(CASE WHEN prev_close > 0 AND close < prev_close AND market_cap IS NOT NULL 
                             THEN market_cap * ((prev_close - close) / prev_close) ELSE 0 END) as cap_decreased,
                    SUM(CASE WHEN prev_close > 0 AND close > prev_close 
                             THEN close * COALESCE(volume, 0) ELSE 0 END) as up_dollar_vol,
                    SUM(CASE WHEN prev_close > 0 AND close < prev_close 
                             THEN close * COALESCE(volume, 0) ELSE 0 END) as down_dollar_vol,
                    COUNT(CASE WHEN close_20d_ago > 0 AND ((close - close_20d_ago)/close_20d_ago)*100 >= 25.0 THEN 1 END) as up_25pct_1m,
                    COUNT(CASE WHEN close_20d_ago > 0 AND ((close - close_20d_ago)/close_20d_ago)*100 <= -25.0 THEN 1 END) as down_25pct_1m,
                    COUNT(CASE WHEN close_65d_ago > 0 AND ((close - close_65d_ago)/close_65d_ago)*100 >= 25.0 THEN 1 END) as up_25pct_3m,
                    COUNT(CASE WHEN close_65d_ago > 0 AND ((close - close_65d_ago)/close_65d_ago)*100 <= -25.0 THEN 1 END) as down_25pct_3m,
                    COUNT(CASE WHEN close_20d_ago > 0 AND ((close - close_20d_ago)/close_20d_ago)*100 >= 50.0 THEN 1 END) as up_50pct_1m,
                    COUNT(CASE WHEN close_65d_ago > 0 AND ((close - close_65d_ago)/close_65d_ago)*100 >= 50.0 THEN 1 END) as up_50pct_3m,
                    COUNT(CASE WHEN close_65d_ago > 0 AND ((close - close_65d_ago)/close_65d_ago)*100 <= -50.0 THEN 1 END) as down_50pct_3m,
                    COUNT(CASE WHEN (weinstein_stage = 1 OR (weinstein_stage IS NULL AND COALESCE(sma_200, sma_150) IS NOT NULL AND (COALESCE(dist_from_52w_high, 0) > 20.0 OR COALESCE(dist_from_52w_low, 100.0) <= 35.0) AND (sma_200_20d_ago IS NOT NULL AND ABS((sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0) <= 1.5) AND close >= COALESCE(sma_200, sma_150) * 0.85)) THEN 1 END) as stage1_count,
                    COUNT(CASE WHEN (weinstein_stage = 2 OR (weinstein_stage IS NULL AND COALESCE(sma_200, sma_150) IS NOT NULL AND close > COALESCE(sma_200, sma_150) AND (sma_150 IS NULL OR close >= sma_150) AND (sma_50 IS NULL OR close >= sma_50) AND (sma_50 IS NULL OR sma_150 IS NULL OR sma_50 >= sma_150) AND (sma_200_20d_ago IS NULL OR (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 > 0.0) AND COALESCE(dist_from_52w_high, 0) <= 25.0)) THEN 1 END) as stage2_count,
                    COUNT(CASE WHEN (weinstein_stage = 3 OR (weinstein_stage IS NULL AND (COALESCE(dist_from_52w_high, 50.0) <= 20.0 OR COALESCE(ret_6m, 0) > 30.0) AND (close < sma_50 OR (sma_200_20d_ago IS NOT NULL AND (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 <= 0.5)) AND close >= COALESCE(sma_200, sma_150) * 0.90)) THEN 1 END) as stage3_count,
                    COUNT(CASE WHEN (weinstein_stage = 4 OR (weinstein_stage IS NULL AND COALESCE(sma_200, sma_150) IS NOT NULL AND close < COALESCE(sma_200, sma_150) AND (sma_150 IS NULL OR close < sma_150) AND (sma_50 IS NULL OR close < sma_50) AND (sma_50 IS NULL OR sma_150 IS NULL OR sma_50 < sma_150) AND (sma_200_20d_ago IS NULL OR (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 < -0.2))) THEN 1 END) as stage4_count,
                    COUNT(CASE WHEN weinstein_stage IS NOT NULL OR sma_200 IS NOT NULL OR sma_150 IS NOT NULL THEN 1 END) as stage_total_count
                FROM daily_gains
                GROUP BY date
                HAVING COUNT(*) >= CASE WHEN (SELECT COUNT(*) FROM symbols WHERE active = true) > 500 THEN 500 ELSE 1 END
                ORDER BY date ASC
            )
            SELECT 
                dc.*,
                spy.spy_close,
                spy.spy_sma_50,
                spy.spy_sma_200
            FROM daily_counts dc
            LEFT JOIN (
                SELECT date, close as spy_close, sma_50 as spy_sma_50, sma_200 as spy_sma_200
                FROM daily_bars
                WHERE symbol = 'SPY'
            ) spy ON dc.date = spy.date
            ORDER BY dc.date ASC;
        """
        bm_query = f"""
            WITH bm_bars AS (
                SELECT 
                    symbol,
                    date,
                    close,
                    LAG(close, 1) OVER (PARTITION BY symbol ORDER BY date) as prev_close,
                    ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                FROM daily_bars
                WHERE symbol IN ('SPY', 'QQQ', 'IWM') {date_filter_bm}
            )
            SELECT symbol, close, prev_close
            FROM bm_bars
            WHERE rn = 1
        """
        try:
            with self.get_read_only_conn() as conn:
                df = conn.execute(query).df()
                bm_rows = conn.execute(bm_query).fetchall()
                kq_summary = get_qullamaggie_market_summary(conn, symbol="QQQ", as_of_date=as_of_date)
                kq_lookup = get_qullamaggie_daily_lookup(conn, symbol="QQQ")
                cross_asset = self.get_cross_asset_data(
                    conn, as_of_date=as_of_date, force_refresh=force_refresh, non_blocking=True
                )
                pulse_data = get_market_pulse(conn, as_of_date=as_of_date, force_refresh=force_refresh)
                
            if df.empty:
                return {"summary": {}, "daily_data": []}

            # Convert date column to string YYYY-MM-DD
            df['date_str'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')

            # Stan Weinstein: Cumulative Advance-Decline Line (chronological order)
            df['net_adv_calc'] = df['advancers'] - df['decliners']
            df['cum_ad'] = df['net_adv_calc'].cumsum()

            # Stan Weinstein: Momentum Index (200-day SMA of daily Net Advance-Decline)
            # Weinstein specifies a 200-day moving average of (Advances - Declines).
            # Zero-line crossover indicates transition between Stage 2 Expansion and Stage 4 Contraction.
            df['momentum_index'] = df['net_adv_calc'].rolling(window=200, min_periods=1).mean().round(1)

            # Stan Weinstein: Net New 52-Week Highs vs Lows
            df['new_highs'] = df['new_highs'].fillna(0).astype(int)
            df['new_lows'] = df['new_lows'].fillna(0).astype(int)
            df['net_new_highs'] = df['new_highs'] - df['new_lows']
            df['net_new_highs_10d'] = df['net_new_highs'].rolling(window=10, min_periods=1).mean().round(1)

            # SPY benchmark price fill & rounding
            df['spy_close'] = df['spy_close'].ffill().bfill().round(2)
            df['spy_sma_50'] = df['spy_sma_50'].ffill().bfill().round(2)
            df['spy_sma_200'] = df['spy_sma_200'].ffill().bfill().round(2)

            # Calculate 13-day EMA of 4% UP and 4% DOWN
            df['ema_13_up'] = df['gainers_4pct'].ewm(span=13, adjust=False).mean().round(1)
            df['ema_13_down'] = df['losers_4pct'].ewm(span=13, adjust=False).mean().round(1)
            df['net_4pct'] = df['gainers_4pct'] - df['losers_4pct']
            df['ratio_4pct'] = (df['gainers_4pct'] / df['losers_4pct'].replace(0, 1)).round(2)

            # Rolling 5-day and 10-day sum ratio of 4% UP vs 4% DOWN
            sum_5d_up = df['gainers_4pct'].rolling(window=5, min_periods=1).sum()
            sum_5d_down = df['losers_4pct'].rolling(window=5, min_periods=1).sum()
            df['ratio_5d'] = (sum_5d_up / sum_5d_down.replace(0, 1)).round(2)
            df['sum_5d_net'] = df['net_4pct'].rolling(window=5, min_periods=1).sum().astype(int)

            sum_10d_up = df['gainers_4pct'].rolling(window=10, min_periods=1).sum()
            sum_10d_down = df['losers_4pct'].rolling(window=10, min_periods=1).sum()
            df['ratio_10d'] = (sum_10d_up / sum_10d_down.replace(0, 1)).round(2)

            # Stan Weinstein: 5-Pillar Stage Indicators across all dates
            spy_sma200_shift20 = df['spy_sma_200'].shift(20).bfill()
            spy_above_200 = df['spy_close'] >= df['spy_sma_200']
            spy_sma200_rising = df['spy_sma_200'] >= spy_sma200_shift20
            w_trend = spy_above_200 & spy_sma200_rising

            cum_ad_shift20 = df['cum_ad'].shift(20).bfill()
            w_ad_rising = df['cum_ad'] >= cum_ad_shift20

            w_nh_expanding = df['net_new_highs_10d'] > 0
            w_ma_bullish = df['up_25pct_3m'] >= df['down_25pct_3m']
            w_mi_bullish = df['momentum_index'] > 0

            # If pulse_data provides actual pct_above_200 for latest date, use it
            pct_above_200 = 50.0
            if pulse_data and "metrics" in pulse_data:
                for m in pulse_data["metrics"]:
                    if m.get("key") == "pct_above_200":
                        pct_above_200 = float(m.get("current_pct", 50.0))
            if not df.empty:
                w_ma_bullish.iloc[-1] = (pct_above_200 >= 50.0)

            df['w_score'] = (
                w_trend.astype(int) +
                w_ad_rising.astype(int) +
                w_nh_expanding.astype(int) +
                w_ma_bullish.astype(int) +
                w_mi_bullish.astype(int)
            )

            # Stan Weinstein 4-Stage Breakdown percentiles & net expansion
            df['stage1_count'] = df['stage1_count'].fillna(0).astype(int)
            df['stage2_count'] = df['stage2_count'].fillna(0).astype(int)
            df['stage3_count'] = df['stage3_count'].fillna(0).astype(int)
            df['stage4_count'] = df['stage4_count'].fillna(0).astype(int)
            df['stage_total_count'] = df['stage_total_count'].replace(0, 1).astype(int)

            df['stage1_pct'] = (df['stage1_count'] / df['stage_total_count'] * 100.0).round(1)
            df['stage2_pct'] = (df['stage2_count'] / df['stage_total_count'] * 100.0).round(1)
            df['stage3_pct'] = (df['stage3_count'] / df['stage_total_count'] * 100.0).round(1)
            df['stage4_pct'] = (df['stage4_count'] / df['stage_total_count'] * 100.0).round(1)
            df['stage_net_pct'] = (df['stage2_pct'] - df['stage4_pct']).round(1)

            dist_pressure = pulse_data.get("distribution_pressure", 0) if pulse_data else 0
            latest_date_str = str(df['date_str'].iloc[-1]) if not df.empty else ""

            # Sort descending for response (latest date first)
            df_desc = df.sort_values(by='date', ascending=False)
            
            # Filter limit
            if limit and limit > 0:
                df_desc = df_desc.head(limit)

            daily_list = []
            for row in df_desc.itertuples(index=False):
                d_str = str(row.date_str)
                kq_info = kq_lookup.get(d_str, {})
                adv = int(getattr(row, "advancers", 0) or 0)
                dec = int(getattr(row, "decliners", 0) or 0)
                unc = int(getattr(row, "unchanged", 0) or 0)
                tot = int(getattr(row, "total_active", 0) or 0) or (adv + dec + unc) or 1
                cap_inc = float(getattr(row, "cap_increased", 0.0) or 0.0)
                cap_dec = float(getattr(row, "cap_decreased", 0.0) or 0.0)
                up_vol = float(getattr(row, "up_dollar_vol", 0.0) or 0.0)
                down_vol = float(getattr(row, "down_dollar_vol", 0.0) or 0.0)
                tot_vol = up_vol + down_vol
                tot_cap_flow = cap_inc + cap_dec

                up_3m = int(row.up_25pct_3m)
                down_3m = int(row.down_25pct_3m)
                if up_3m > down_3m:
                    sb_regime = "BULLISH"
                elif up_3m < down_3m:
                    sb_regime = "BEARISH"
                else:
                    sb_regime = "NEUTRAL"

                # Calculate Composite Market Light for this session
                w_score_row = int(getattr(row, "w_score", 3) or 3)
                row_w_verdict = {
                    "score": w_score_row,
                    "stage": "Stage 2 (Bull Market)" if w_score_row >= 4 else ("Stage 4 (Bear Market)" if w_score_row <= 2 else "Stage 1 / 3 (Transition / Divergence)")
                }
                row_sb_metrics = {
                    "latest_ratio_4pct": float(row.ratio_4pct),
                    "latest_ratio_5d": float(row.ratio_5d),
                    "latest_gainers_4pct": int(row.gainers_4pct),
                    "latest_losers_4pct": int(row.losers_4pct),
                    "sum_5d_net_4pct": int(getattr(row, "sum_5d_net", 0) or 0)
                }
                row_dist_pressure = dist_pressure if d_str == latest_date_str else 0
                row_cl = calculate_composite_market_light(
                    kq_eval=kq_info,
                    weinstein_verdict=row_w_verdict,
                    stockbee_metrics=row_sb_metrics,
                    dist_pressure=row_dist_pressure
                )

                daily_list.append({
                    "date": d_str,
                    "advancers": adv,
                    "decliners": dec,
                    "unchanged": unc,
                    "total_active": tot,
                    "advance_ratio": round(adv / max(dec, 1), 2),
                    "net_advancers": adv - dec,
                    "advance_pct": round(adv / max(tot, 1) * 100.0, 1),
                    "decline_pct": round(dec / max(tot, 1) * 100.0, 1),
                    "cap_increased": cap_inc,
                    "cap_decreased": cap_dec,
                    "net_cap_flow": cap_inc - cap_dec,
                    "cap_advance_pct": round(cap_inc / max(tot_cap_flow, 1.0) * 100.0, 1) if tot_cap_flow > 0 else 50.0,
                    "up_dollar_vol": up_vol,
                    "down_dollar_vol": down_vol,
                    "up_vol_pct": round(up_vol / max(tot_vol, 1.0) * 100.0, 1) if tot_vol > 0 else 50.0,
                    "new_highs": int(getattr(row, "new_highs", 0) or 0),
                    "new_lows": int(getattr(row, "new_lows", 0) or 0),
                    "net_new_highs": int(getattr(row, "net_new_highs", 0) or 0),
                    "net_new_highs_10d": float(getattr(row, "net_new_highs_10d", 0.0) or 0.0),
                    "cum_ad": int(getattr(row, "cum_ad", 0) or 0),
                    "momentum_index": float(getattr(row, "momentum_index", 0.0) or 0.0),
                    "spy_close": float(getattr(row, "spy_close", 0.0) or 0.0),
                    "spy_sma_50": float(getattr(row, "spy_sma_50", 0.0) or 0.0),
                    "spy_sma_200": float(getattr(row, "spy_sma_200", 0.0) or 0.0),
                    "gainers_4pct": int(row.gainers_4pct),
                    "losers_4pct": int(row.losers_4pct),
                    "net_4pct": int(row.net_4pct),
                    "ratio_4pct": float(row.ratio_4pct),
                    "ratio_5d": float(row.ratio_5d),
                    "ratio_10d": float(row.ratio_10d),
                    "up_25pct_1m": int(row.up_25pct_1m),
                    "down_25pct_1m": int(row.down_25pct_1m),
                    "up_25pct_3m": up_3m,
                    "down_25pct_3m": down_3m,
                    "up_50pct_1m": int(row.up_50pct_1m),
                    "up_50pct_3m": int(row.up_50pct_3m),
                    "down_50pct_3m": int(row.down_50pct_3m),
                    "ema_13_up": float(row.ema_13_up),
                    "ema_13_down": float(row.ema_13_down),
                    "regime": row_cl["light"],
                    "market_light": row_cl["light"],
                    "market_light_code": row_cl["light_code"],
                    "market_light_color": row_cl["color"],
                    "composite_score": row_cl["composite_score"],
                    "score_label": row_cl["score_label"],
                    "composite_light": row_cl,
                    "sb_regime": sb_regime,
                    "kq_regime": kq_info.get("regime", "UNKNOWN"),
                    "kq_label": kq_info.get("label", "-"),
                    "kq_badge": kq_info.get("badge", "-"),
                    "kq_stack": kq_info.get("stack", "-"),
                    "qqq_close": kq_info.get("close"),
                    "qqq_ema_10": kq_info.get("ema_10"),
                    "qqq_ema_20": kq_info.get("ema_20"),
                    "qqq_sma_50": kq_info.get("sma_50"),
                    "qqq_dist_ema10_pct": kq_info.get("dist_ema10_pct"),
                    "qqq_dist_ema20_pct": kq_info.get("dist_ema20_pct"),
                    "qqq_dist_sma50_pct": kq_info.get("dist_sma50_pct"),
                    "stage1_count": int(getattr(row, "stage1_count", 0) or 0),
                    "stage2_count": int(getattr(row, "stage2_count", 0) or 0),
                    "stage3_count": int(getattr(row, "stage3_count", 0) or 0),
                    "stage4_count": int(getattr(row, "stage4_count", 0) or 0),
                    "stage_total_count": int(getattr(row, "stage_total_count", 0) or 0),
                    "stage1_pct": float(getattr(row, "stage1_pct", 0.0) or 0.0),
                    "stage2_pct": float(getattr(row, "stage2_pct", 0.0) or 0.0),
                    "stage3_pct": float(getattr(row, "stage3_pct", 0.0) or 0.0),
                    "stage4_pct": float(getattr(row, "stage4_pct", 0.0) or 0.0),
                    "stage_net_pct": float(getattr(row, "stage_net_pct", 0.0) or 0.0)
                })

            # Calculate overall Regime Status & Metrics
            latest = daily_list[0] if daily_list else {}
            last_5 = daily_list[:5]
            sum_5d_net = sum(r["net_4pct"] for r in last_5) if last_5 else 0

            regime = "Neutral / Transition"
            if latest.get("gainers_4pct", 0) >= 2 * max(latest.get("losers_4pct", 1), 1) and latest.get("gainers_4pct", 0) > 300:
                regime = "Bullish Thrust / Expansion"
            elif latest.get("losers_4pct", 0) >= 2 * max(latest.get("gainers_4pct", 1), 1) and latest.get("losers_4pct", 0) > 300:
                regime = "Bearish Distribution / Contraction"
            elif latest.get("up_25pct_1m", 0) > latest.get("down_25pct_1m", 0) * 1.5:
                regime = "Bullish Expansion"
            elif latest.get("down_25pct_1m", 0) > latest.get("up_25pct_1m", 0) * 1.5:
                regime = "Bearish Contraction"

            # Stan Weinstein: 5-Pillar "Weight of the Evidence" Verdict
            ago20 = daily_list[min(20, len(daily_list) - 1)] if daily_list else {}
            latest_spy_close = float(latest.get("spy_close", 0.0) or 0.0)
            latest_spy_sma200 = float(latest.get("spy_sma_200", 0.0) or 0.0)
            ago20_spy_sma200 = float(ago20.get("spy_sma_200", 0.0) or 0.0)
            spy_above_200 = latest_spy_close >= latest_spy_sma200 if latest_spy_sma200 > 0 else True
            spy_sma200_rising = latest_spy_sma200 >= ago20_spy_sma200 if ago20_spy_sma200 > 0 else True

            latest_cum_ad = int(latest.get("cum_ad", 0) or 0)
            ago20_cum_ad = int(ago20.get("cum_ad", 0) or 0)
            ad_rising = latest_cum_ad >= ago20_cum_ad

            latest_mi = float(latest.get("momentum_index", 0.0) or 0.0)
            mi_bullish = latest_mi > 0

            latest_nh_10d = float(latest.get("net_new_highs_10d", 0.0) or 0.0)
            nh_expanding = latest_nh_10d > 0

            pct_above_200 = 50.0
            if pulse_data and "metrics" in pulse_data:
                for m in pulse_data["metrics"]:
                    if m.get("key") == "pct_above_200":
                        pct_above_200 = float(m.get("current_pct", 50.0))
            ma_breadth_bullish = pct_above_200 >= 50.0

            weinstein_score = sum([
                bool(spy_above_200 and spy_sma200_rising),
                bool(ma_breadth_bullish),
                bool(ad_rising),
                bool(nh_expanding),
                bool(mi_bullish)
            ])

            if weinstein_score >= 4:
                weinstein_stage = "Stage 2 (Bull Market)"
                weinstein_badge = "#10b981"
                weinstein_tone = "BULLISH"
            elif weinstein_score == 3:
                weinstein_stage = "Stage 1 / 3 (Transition / Divergence)"
                weinstein_badge = "#f59e0b"
                weinstein_tone = "NEUTRAL"
            else:
                weinstein_stage = "Stage 4 (Bear Market)"
                weinstein_badge = "#ef4444"
                weinstein_tone = "BEARISH"

            weinstein_verdict = {
                "score": weinstein_score,
                "score_label": f"{weinstein_score}/5 Bullish",
                "stage": weinstein_stage,
                "stage_tone": weinstein_tone,
                "badge_color": weinstein_badge,
                "index_status": f"SPY {'Above' if spy_above_200 else 'Below'} 200 SMA ({'Rising' if spy_sma200_rising else 'Declining'})",
                "index_is_bullish": bool(spy_above_200 and spy_sma200_rising),
                "ad_status": f"A/D Line {'Rising' if ad_rising else 'Declining'} (20d)",
                "ad_is_bullish": bool(ad_rising),
                "mi_status": f"Momentum Index {latest_mi:+.1f} ({'Positive / Bullish' if mi_bullish else 'Negative / Bearish'})",
                "mi_is_bullish": bool(mi_bullish),
                "momentum_index": latest_mi,
                "nh_status": f"Net Highs {'Expanding' if nh_expanding else 'Contracting'} ({latest_nh_10d:+.1f} 10d MA)",
                "nh_is_bullish": bool(nh_expanding),
                "ma_status": f"{pct_above_200:.1f}% > 200 SMA ({'Healthy' if ma_breadth_bullish else 'Deteriorating'})",
                "ma_is_bullish": bool(ma_breadth_bullish)
            }

            # Parse benchmark prices for SPY, QQQ, and IWM from open conn
            benchmarks = {
                "SPY": {"close": 0, "change_pct": 0},
                "QQQ": {"close": 0, "change_pct": 0},
                "IWM": {"close": 0, "change_pct": 0}
            }
            for b_sym, b_close, b_prev in bm_rows:
                pct = 0.0
                if b_prev and b_prev > 0:
                    pct = round(((b_close - b_prev) / b_prev) * 100, 2)
                benchmarks[b_sym] = {
                    "close": round(b_close, 2),
                    "change_pct": pct
                }

            # Calculate 3-pillar consensus composite market light
            dist_pressure = pulse_data.get("distribution_pressure", 0) if pulse_data else 0
            sb_metrics = {
                "latest_ratio_4pct": latest.get("ratio_4pct"),
                "latest_ratio_5d": latest.get("ratio_5d"),
                "latest_gainers_4pct": latest.get("gainers_4pct"),
                "latest_losers_4pct": latest.get("losers_4pct"),
                "sum_5d_net_4pct": sum_5d_net
            }
            composite_light = calculate_composite_market_light(
                kq_eval=kq_summary,
                weinstein_verdict=weinstein_verdict,
                stockbee_metrics=sb_metrics,
                dist_pressure=dist_pressure
            )

            # Ensure latest daily_list[0] matches final summary composite_light
            if daily_list:
                daily_list[0]["composite_light"] = composite_light
                daily_list[0]["regime"] = composite_light["light"]
                daily_list[0]["market_light"] = composite_light["light"]
                daily_list[0]["market_light_code"] = composite_light["light_code"]
                daily_list[0]["market_light_color"] = composite_light["color"]
                daily_list[0]["composite_score"] = composite_light["composite_score"]
                daily_list[0]["score_label"] = composite_light["score_label"]

            summary = {
                "latest_date": latest.get("date"),
                "latest_advancers": latest.get("advancers", 0),
                "latest_decliners": latest.get("decliners", 0),
                "latest_unchanged": latest.get("unchanged", 0),
                "latest_total_active": latest.get("total_active", 0),
                "latest_advance_ratio": latest.get("advance_ratio", 1.0),
                "latest_net_advancers": latest.get("net_advancers", 0),
                "latest_advance_pct": latest.get("advance_pct", 50.0),
                "latest_decline_pct": latest.get("decline_pct", 50.0),
                "latest_cap_increased": latest.get("cap_increased", 0.0),
                "latest_cap_decreased": latest.get("cap_decreased", 0.0),
                "latest_net_cap_flow": latest.get("net_cap_flow", 0.0),
                "latest_cap_advance_pct": latest.get("cap_advance_pct", 50.0),
                "latest_up_dollar_vol": latest.get("up_dollar_vol", 0.0),
                "latest_down_dollar_vol": latest.get("down_dollar_vol", 0.0),
                "latest_up_vol_pct": latest.get("up_vol_pct", 50.0),
                "latest_new_highs": latest.get("new_highs", 0),
                "latest_new_lows": latest.get("new_lows", 0),
                "latest_net_new_highs": latest.get("net_new_highs", 0),
                "latest_net_new_highs_10d": latest.get("net_new_highs_10d", 0.0),
                "latest_cum_ad": latest.get("cum_ad", 0),
                "latest_momentum_index": latest.get("momentum_index", 0.0),
                "weinstein_verdict": weinstein_verdict,
                "latest_gainers_4pct": latest.get("gainers_4pct"),
                "latest_losers_4pct": latest.get("losers_4pct"),
                "latest_ratio_4pct": latest.get("ratio_4pct"),
                "latest_ratio_5d": latest.get("ratio_5d"),
                "latest_ratio_10d": latest.get("ratio_10d"),
                "sum_5d_net_4pct": sum_5d_net,
                "latest_up_25pct_1m": latest.get("up_25pct_1m"),
                "latest_down_25pct_1m": latest.get("down_25pct_1m"),
                "latest_up_25pct_3m": latest.get("up_25pct_3m"),
                "latest_down_25pct_3m": latest.get("down_25pct_3m"),
                "latest_regime": latest.get("regime", "NEUTRAL"),
                "regime": latest.get("regime", regime),
                "benchmarks": benchmarks,
                "cross_asset": cross_asset,
                "kq_evaluation": kq_summary,
                "market_pulse": pulse_data,
                "composite_light": composite_light,
                "market_light": composite_light,
                "stage_distribution": {
                    "as_of_date": latest.get("date"),
                    "total_stocks": int(latest.get("stage_total_count", 1) or 1),
                    "stage1": {
                        "stage": 1,
                        "name": "Stage 1: Basing",
                        "short": "Stage 1",
                        "count": int(latest.get("stage1_count", 0)),
                        "pct": float(latest.get("stage1_pct", 0.0)),
                        "color": "#38bdf8",
                        "bias": "Neutral • Base Accumulation",
                        "desc": "Flat 200D MA. Basing & accumulation with 50D/150D convergence"
                    },
                    "stage2": {
                        "stage": 2,
                        "name": "Stage 2: Advancing",
                        "short": "Stage 2",
                        "count": int(latest.get("stage2_count", 0)),
                        "pct": float(latest.get("stage2_pct", 0.0)),
                        "color": "#10b981",
                        "bias": "Bullish • Markup & Expansion",
                        "desc": "Price > rising 200D MA (confirmed by 50D & 150D). Markup trend, clean breakout setups"
                    },
                    "stage3": {
                        "stage": 3,
                        "name": "Stage 3: Topping",
                        "short": "Stage 3",
                        "count": int(latest.get("stage3_count", 0)),
                        "pct": float(latest.get("stage3_pct", 0.0)),
                        "color": "#f59e0b",
                        "bias": "Caution • Top Distribution",
                        "desc": "Flattening 200D MA. Volatile churning near highs, take profits"
                    },
                    "stage4": {
                        "stage": 4,
                        "name": "Stage 4: Declining",
                        "short": "Stage 4",
                        "count": int(latest.get("stage4_count", 0)),
                        "pct": float(latest.get("stage4_pct", 0.0)),
                        "color": "#f43f5e",
                        "bias": "Bearish • Markdown & Defense",
                        "desc": "Price < declining 200D MA. Markdown downtrend, avoid longs / preserve cash"
                    },
                    "net_expansion": round(float(latest.get("stage2_pct", 0.0)) - float(latest.get("stage4_pct", 0.0)), 1),
                    "delta_5d_stage2_pct": round(float(latest.get("stage2_pct", 0.0)) - float(daily_list[4].get("stage2_pct", latest.get("stage2_pct", 0.0)) if len(daily_list) > 4 else latest.get("stage2_pct", 0.0)), 1),
                    "delta_5d_stage4_pct": round(float(latest.get("stage4_pct", 0.0)) - float(daily_list[4].get("stage4_pct", latest.get("stage4_pct", 0.0)) if len(daily_list) > 4 else latest.get("stage4_pct", 0.0)), 1),
                    "dominant_stage": 2 if float(latest.get("stage2_pct", 0.0)) >= max(float(latest.get("stage1_pct", 0.0)), float(latest.get("stage3_pct", 0.0)), float(latest.get("stage4_pct", 0.0))) else (4 if float(latest.get("stage4_pct", 0.0)) >= max(float(latest.get("stage1_pct", 0.0)), float(latest.get("stage2_pct", 0.0)), float(latest.get("stage3_pct", 0.0))) else (3 if float(latest.get("stage3_pct", 0.0)) >= float(latest.get("stage1_pct", 0.0)) else 1))
                }
            }

            result = {"summary": summary, "daily_data": daily_list}
            self._market_monitor_cache[cache_key] = result
            self._cache_timestamp = now
            return result

        except Exception as e:
            return {"error": str(e), "summary": {}, "daily_data": []}

    def get_stage_distribution(self, as_of_date: Optional[str] = None, limit: int = 252) -> Dict[str, Any]:
        """Returns Stan Weinstein 4-Stage summary and historical daily breakdown."""
        monitor_data = self.get_market_monitor(limit=limit, as_of_date=as_of_date)
        if not monitor_data or "summary" not in monitor_data:
            return {"summary": {}, "history": []}
        summary = monitor_data.get("summary", {})
        daily = monitor_data.get("daily_data", [])
        history = [
            {
                "date": d.get("date"),
                "stage1_count": d.get("stage1_count", 0),
                "stage2_count": d.get("stage2_count", 0),
                "stage3_count": d.get("stage3_count", 0),
                "stage4_count": d.get("stage4_count", 0),
                "stage1_pct": d.get("stage1_pct", 0.0),
                "stage2_pct": d.get("stage2_pct", 0.0),
                "stage3_pct": d.get("stage3_pct", 0.0),
                "stage4_pct": d.get("stage4_pct", 0.0),
                "stage_net_pct": d.get("stage_net_pct", 0.0),
                "stage_total_count": d.get("stage_total_count", 0),
                "spy_close": d.get("spy_close", 0.0)
            }
            for d in reversed(daily)
        ]
        return {
            "summary": summary.get("stage_distribution", {}),
            "history": history
        }

    def get_market_pulse_data(self, as_of_date: Optional[str] = None, force_refresh: bool = False) -> Dict[str, Any]:
        """Returns the CANSLIM / Deepvue style Market Pulse data."""
        with self.get_read_only_conn() as conn:
            return get_market_pulse(conn, as_of_date=as_of_date, force_refresh=force_refresh)

    def get_market_pulse_history(self, as_of_date: Optional[str] = None, limit: int = 252) -> List[Dict[str, Any]]:
        """Returns historical Market Pulse breadth and distribution dynamics."""
        with self.get_read_only_conn() as conn:
            return calculate_market_pulse_history(conn, as_of_date=as_of_date, lookback_sessions=limit)

    def get_cross_asset_data(
        self,
        conn=None,
        as_of_date: Optional[str] = None,
        force_refresh: bool = False,
        non_blocking: bool = False
    ) -> List[Dict[str, Any]]:
        """Returns dynamic cross-asset macro market instruments across Equities, Rates, Credit, FX/Comm, Volatility, and Crypto."""
        try:
            from application.services.cross_asset_service import cross_asset_service
            return cross_asset_service.get_cross_asset_data(
                conn=conn, as_of_date=as_of_date, force_refresh=force_refresh, non_blocking=non_blocking
            )
        except Exception as e:
            logger.warning(f"Error in cross_asset_service: {e}")
            from application.services.cross_asset_service import DEFAULT_BASE_ASSETS
            import copy
            return copy.deepcopy(DEFAULT_BASE_ASSETS)


    def get_sector_etf_performance(self) -> List[Dict[str, Any]]:
        """Calculates performance, RS Score, RS Rank, and RS Rank Changes for primary Sector ETFs."""
        etf_symbols = ['XLK', 'XLF', 'XLV', 'XLY', 'XLP', 'XLE', 'XLI', 'XLB', 'XLU', 'XLRE', 'XLC', 'SPY', 'QQQ']
        symbols_str = ', '.join(f"'{s}'" for s in etf_symbols)

        query = f"""
            WITH etf_bars AS (
                SELECT 
                    d.symbol,
                    d.date,
                    d.close,
                    d.rs_score,
                    d.rs_rank,
                    s.name,
                    s.sector,
                    s.industry,
                    ROW_NUMBER() OVER (PARTITION BY d.symbol ORDER BY d.date DESC) as rn_desc
                FROM daily_bars d
                JOIN symbols s ON d.symbol = s.symbol
                WHERE d.symbol IN ({symbols_str})
            ),
            latest_etfs AS (
                SELECT * FROM etf_bars WHERE rn_desc = 1
            ),
            bars_5d_ago AS (
                SELECT symbol, close as close_5d, rs_rank as rs_rank_5d FROM etf_bars WHERE rn_desc = 6
            ),
            bars_20d_ago AS (
                SELECT symbol, close as close_20d, rs_rank as rs_rank_20d FROM etf_bars WHERE rn_desc = 21
            ),
            bars_65d_ago AS (
                SELECT symbol, close as close_65d, rs_rank as rs_rank_65d FROM etf_bars WHERE rn_desc = 66
            )
            SELECT 
                l.symbol,
                l.name,
                l.sector,
                l.industry,
                l.close,
                l.rs_score,
                l.rs_rank,
                ROUND(((l.close - b5.close_5d) / NULLIF(b5.close_5d, 0)) * 100.0, 2) as ret_1w_pct,
                COALESCE((l.rs_rank - b5.rs_rank_5d), 0) as delta_rs_1w,
                ROUND(((l.close - b20.close_20d) / NULLIF(b20.close_20d, 0)) * 100.0, 2) as ret_1m_pct,
                COALESCE((l.rs_rank - b20.rs_rank_20d), 0) as delta_rs_1m,
                ROUND(((l.close - b65.close_65d) / NULLIF(b65.close_65d, 0)) * 100.0, 2) as ret_3m_pct,
                COALESCE((l.rs_rank - b65.rs_rank_65d), 0) as delta_rs_3m
            FROM latest_etfs l
            LEFT JOIN bars_5d_ago b5 ON l.symbol = b5.symbol
            LEFT JOIN bars_20d_ago b20 ON l.symbol = b20.symbol
            LEFT JOIN bars_65d_ago b65 ON l.symbol = b65.symbol
            ORDER BY delta_rs_1w DESC;
        """
        try:
            with self.get_read_only_conn() as conn:
                res = conn.execute(query).fetchall()
                cols = [c[0] for c in conn.description]

            etf_list = []
            for row in res:
                r_dict = dict(zip(cols, row))
                etf_list.append(r_dict)

            return etf_list
        except Exception as e:
            print(f"Error getting sector ETF performance: {e}")
            return []

    def get_sector_stocks(self, sector_name: str) -> List[Dict[str, Any]]:
        """Retrieves candidate stocks belonging to a specific sector or industry."""
        all_cands = self.get_candidates()
        if not sector_name or sector_name.upper() == 'ALL':
            return all_cands

        etf_matchers = {
            'XLK': ('Technology', None),
            'SMH': ('Technology', 'Semiconductors'),
            'IGV': ('Technology', 'Software'),
            'XLF': ('Finance', None),
            'KRE': ('Finance', 'Banks'),
            'XLV': ('Health Care', None),
            'XBI': ('Health Care', 'Biotechnology'),
            'XLY': ('Consumer Discretionary', None),
            'XRT': ('Consumer Discretionary', 'Retail'),
            'ITB': ('Consumer Discretionary', 'Building'),
            'XLE': ('Energy', None),
            'XOP': ('Energy', 'Oil'),
            'XLI': ('Industrials', None),
            'ITA': ('Industrials', 'Military'),
            'XLB': ('Basic Materials', None),
            'XLU': ('Utilities', None),
            'XLRE': ('Real Estate', None),
            'XLC': ('Telecommunications', None),
        }

        sec_upper = sector_name.strip().upper()
        target_sec, target_ind = etf_matchers.get(sec_upper, (sec_upper, None))

        filtered = []
        for c in all_cands:
            c_sec = (c.get("sector") or "").strip().upper()
            c_ind = (c.get("industry") or "").strip().upper()
            
            if target_ind:
                if target_ind.upper() in c_ind:
                    filtered.append(c)
            else:
                if target_sec in c_sec or c_sec in target_sec or target_sec in c_ind:
                    filtered.append(c)

        return filtered

    def get_watchlists(self) -> List[Dict[str, Any]]:
        with self.get_read_only_conn() as conn:
            tables = [t[0] for t in conn.execute("SHOW TABLES").fetchall()]
            if "watchlists" not in tables:
                return [{"id": 1, "name": "Default", "created_at": None, "item_count": 0}]

            query = """
                SELECT w.id, w.name, w.created_at, COUNT(wi.symbol) as item_count
                FROM watchlists w
                LEFT JOIN watchlist_items wi ON w.id = wi.watchlist_id
                GROUP BY w.id, w.name, w.created_at
                ORDER BY w.id ASC
            """
            rows = conn.execute(query).fetchall()
            return [
                {
                    "id": row[0],
                    "name": row[1],
                    "created_at": str(row[2]) if row[2] else None,
                    "item_count": row[3]
                }
                for row in rows
            ]

    def get_all_watchlist_symbols(self) -> List[str]:
        """Returns all distinct uppercase symbols present in any user watchlist."""
        with self.get_read_only_conn() as conn:
            tables = [t[0] for t in conn.execute("SHOW TABLES").fetchall()]
            if "watchlist_items" not in tables:
                return []
            rows = conn.execute("SELECT DISTINCT UPPER(symbol) FROM watchlist_items WHERE symbol IS NOT NULL").fetchall()
            return [r[0] for r in rows if r[0]]

    def refresh_watchlist_intraday_profiles(
        self,
        symbols: Optional[List[str]] = None,
        force: bool = False
    ) -> Dict[str, Any]:
        """
        Ensures 20-day 5-minute cumulative volume curves (`intraday_volume_profiles`)
        are cached in DuckDB for Watchlist symbols once per trading day (Hybrid ZVR).
        Checks staleness via read-only connection first so repeat calls during the session
        take <1ms with zero network I/O and zero write locks.
        """
        from application.providers.yfinance_prov import YFinanceProvider
        from application.engine.expression import get_current_et_date_str

        target_syms = list(dict.fromkeys([
            s.strip().upper()
            for s in (symbols if symbols is not None else self.get_all_watchlist_symbols())
            if s and s.strip() and not s.strip().startswith("^")
        ]))
        if not target_syms:
            return {"requested": 0, "stale_count": 0, "cached_count": 0}

        today_et = get_current_et_date_str()
        stale_syms = list(target_syms)

        if not force:
            try:
                with self.get_read_only_conn() as conn:
                    tables = {t[0] for t in conn.execute("SHOW TABLES").fetchall()}
                    if "intraday_volume_profiles" in tables:
                        placeholders = ", ".join(["?"] * len(target_syms))
                        fresh_rows = conn.execute(
                            f"""
                            SELECT symbol FROM intraday_volume_profiles
                            WHERE symbol IN ({placeholders})
                              AND as_of_date >= CAST(? AS DATE)
                              AND curve_5m IS NOT NULL
                              AND len(curve_5m) = 78
                            """,
                            [*target_syms, today_et],
                        ).fetchall()
                        fresh_set = {r[0] for r in fresh_rows if r and r[0]}
                        stale_syms = [s for s in target_syms if s not in fresh_set]
            except Exception as e:
                logger.debug(f"Could not check intraday_volume_profiles freshness: {e}")

        if not stale_syms:
            return {
                "requested": len(target_syms),
                "stale_count": 0,
                "cached_count": 0,
                "already_fresh": len(target_syms),
            }

        provider = YFinanceProvider()
        profiles = provider.fetch_intraday_5m_volume_profiles(stale_syms, cutoff_date=today_et, lookback_days=20)
        cached_count = 0
        if profiles:
            self._rwlock.acquire_write()
            try:
                self.close_connection()
                from application.database import DatabaseManager
                db_mgr = DatabaseManager(self.get_db_path(), init_schema=False)
                cached_count = db_mgr.upsert_intraday_volume_profiles(profiles)
            finally:
                self._rwlock.release_write()

        return {
            "requested": len(target_syms),
            "stale_count": len(stale_syms),
            "cached_count": cached_count,
        }

    def sync_watchlist_live_quotes(self) -> Dict[str, Any]:
        """
        Ultra-fast (<0.5s) in-process live quote synchronization scoped strictly to
        symbols in user watchlists (plus SPY/QQQ benchmarks).
        Fetches real-time quotes in a single batch HTTP request, ensures per-ticker
        5-minute ZVR volume curves are cached once per day, upserts bars, and
        updates intraday momentum & RVOL/ZVR metrics without spawning a background subprocess.
        """
        from application.providers.yfinance_prov import YFinanceProvider
        from application.engine.expression import get_intraday_volume_fraction

        watchlist_syms = self.get_all_watchlist_symbols()
        if not watchlist_syms:
            return {
                "status": "completed",
                "state": "EMPTY",
                "reason": "No symbols found in watchlists.",
                "target_date": None,
                "updated_count": 0,
                "intraday_vol_fraction": 1.0,
            }

        symbols_to_fetch = list(dict.fromkeys(watchlist_syms + ["SPY", "QQQ"]))
        profile_stats = {"cached_count": 0}
        try:
            profile_stats = self.refresh_watchlist_intraday_profiles(symbols=symbols_to_fetch)
        except Exception as e:
            logger.warning(f"Warning refreshing watchlist 5m ZVR profiles: {e}")

        provider = YFinanceProvider()
        session_info = provider.get_market_session_status()
        state = session_info.get("state")
        reason = session_info.get("reason")
        target_date = session_info.get("target_date")
        base_date = session_info.get("base_date")

        ext_bars = provider.fetch_premarket_or_intraday_bars(
            symbols_to_fetch,
            session_state=state,
            target_date=target_date,
            base_date=base_date
        )

        updated_count = 0
        if not ext_bars.empty:
            self._rwlock.acquire_write()
            try:
                self.close_connection()
                from application.database import DatabaseManager
                from application.engine.momentum import MomentumEngine
                db_path = self.get_db_path()
                db_mgr = DatabaseManager(db_path, init_schema=False)
                db_mgr.upsert_daily_bars(ext_bars)
                mom_engine = MomentumEngine(db_path)
                mom_engine.update_intraday_metrics(target_date=target_date, symbols=symbols_to_fetch)
                updated_count = len(ext_bars)
            finally:
                self._rwlock.release_write()
            self.clear_caches()

        return {
            "status": "completed",
            "state": state,
            "reason": reason,
            "target_date": target_date,
            "updated_count": updated_count,
            "watchlist_count": len(watchlist_syms),
            "intraday_vol_fraction": get_intraday_volume_fraction(target_date=target_date),
        }

    def create_watchlist(self, name: str) -> Dict[str, Any]:
        with self.get_write_conn() as conn:
            conn.execute("""
                CREATE SEQUENCE IF NOT EXISTS seq_watchlist_id START 1;
                CREATE TABLE IF NOT EXISTS watchlists (
                    id INTEGER PRIMARY KEY DEFAULT nextval('seq_watchlist_id'),
                    name VARCHAR NOT NULL UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.execute("INSERT INTO watchlists (name) VALUES (?)", [name])
            row = conn.execute("SELECT id, name, created_at FROM watchlists WHERE name = ?", [name]).fetchone()
            return {"id": row[0], "name": row[1], "created_at": str(row[2]), "item_count": 0}

    def update_watchlist(self, watchlist_id: int, name: str) -> Dict[str, Any]:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Watchlist name cannot be empty")
        with self.get_write_conn() as conn:
            existing = conn.execute(
                "SELECT id FROM watchlists WHERE name = ? AND id != ?",
                [cleaned, watchlist_id]
            ).fetchone()
            if existing:
                raise ValueError(f"Watchlist with name '{cleaned}' already exists")
            conn.execute("UPDATE watchlists SET name = ? WHERE id = ?", [cleaned, watchlist_id])
            row = conn.execute("SELECT id, name, created_at FROM watchlists WHERE id = ?", [watchlist_id]).fetchone()
            if not row:
                raise ValueError(f"Watchlist with id {watchlist_id} not found")
            count_row = conn.execute("SELECT COUNT(*) FROM watchlist_items WHERE watchlist_id = ?", [watchlist_id]).fetchone()
            item_count = count_row[0] if count_row else 0
            return {
                "id": row[0],
                "name": row[1],
                "created_at": str(row[2]) if row[2] else None,
                "item_count": item_count
            }

    def delete_watchlist(self, watchlist_id: int) -> bool:
        with self.get_write_conn() as conn:
            conn.execute("DELETE FROM watchlist_items WHERE watchlist_id = ?", [watchlist_id])
            conn.execute("DELETE FROM watchlists WHERE id = ?", [watchlist_id])
            return True

    def get_watchlist_items(self, watchlist_id: int, enrich_groups: bool = True) -> List[Dict[str, Any]]:
        with self.get_read_only_conn() as conn:
            tables = [t[0] for t in conn.execute("SHOW TABLES").fetchall()]
            if "watchlist_items" not in tables:
                return []

            cols = [c[1] for c in conn.execute("PRAGMA table_info('watchlist_items')").fetchall()]
            tags_select = "COALESCE(tags, '') as tags" if "tags" in cols else "'' as tags"
            flag_select = "flag_color" if "flag_color" in cols else "CAST(NULL AS VARCHAR) as flag_color"

            query = f"""
                WITH target_symbols AS (
                    SELECT symbol, added_at, {tags_select}, {flag_select} FROM watchlist_items WHERE watchlist_id = ?
                ),
                recent_bars AS (
                    SELECT 
                        db.symbol,
                        db.close,
                        db.rs_rank,
                        db.vol_50d_ma,
                        db.volume,
                        COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) as dollar_vol_50d_ma,
                        db.date as last_trade_date,
                        db.adr_20d,
                        db.dist_from_52w_high,
                        db.high_52w,
                        db.low_52w,
                        db.ema_10,
                        db.ema_20,
                        db.ema_50,
                        db.sma_50,
                        db.sma_200,
                        db.pivot_spread_pct,
                        db.vcp_is_setup,
                        db.low_cheat_is_setup,
                        db.ti_65,
                        db.ret_1m,
                        db.ret_3m,
                        db.ret_6m,
                        db.ret_1y,
                        db.atr_20d,
                        COALESCE(db.is_52w_high, false) as is_rs_blue_dot,
                        LEAD(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date DESC) as prev_close,
                        ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date DESC) as rn
                    FROM daily_bars db
                    WHERE db.symbol IN (SELECT symbol FROM target_symbols)
                      AND db.date >= CURRENT_DATE - INTERVAL 120 DAY
                ),
                latest_bars AS (
                    SELECT * FROM recent_bars WHERE rn = 1
                ),
                fallback_bars AS (
                    SELECT 
                        db.symbol,
                        db.close,
                        db.rs_rank,
                        db.vol_50d_ma,
                        db.volume,
                        COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) as dollar_vol_50d_ma,
                        db.date as last_trade_date,
                        db.adr_20d,
                        db.dist_from_52w_high,
                        db.high_52w,
                        db.low_52w,
                        db.ema_10,
                        db.ema_20,
                        db.ema_50,
                        db.sma_50,
                        db.sma_200,
                        db.pivot_spread_pct,
                        db.vcp_is_setup,
                        db.low_cheat_is_setup,
                        db.ti_65,
                        db.ret_1m,
                        db.ret_3m,
                        db.ret_6m,
                        db.ret_1y,
                        db.atr_20d,
                        COALESCE(db.is_52w_high, false) as is_rs_blue_dot,
                        LEAD(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date DESC) as prev_close,
                        ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date DESC) as rn
                    FROM daily_bars db
                    WHERE db.symbol IN (SELECT symbol FROM target_symbols WHERE symbol NOT IN (SELECT symbol FROM latest_bars))
                ),
                all_latest_bars AS (
                    SELECT * FROM latest_bars
                    UNION ALL
                    SELECT * FROM fallback_bars WHERE rn = 1
                ),
                latest_fundamentals AS (
                    SELECT 
                        symbol,
                        inst_holders_count,
                        inst_holders_qoq_change,
                        inst_ownership_pct,
                        sponsorship_streak
                    FROM quarterly_fundamentals
                    WHERE symbol IN (SELECT symbol FROM target_symbols)
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY fiscal_quarter DESC) = 1
                ),
                latest_sponsorship AS (
                    SELECT 
                        symbol,
                        holders_count,
                        holders_qoq_change
                    FROM institutional_sponsorship
                    WHERE symbol IN (SELECT symbol FROM target_symbols)
                    QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY fiscal_quarter DESC) = 1
                ),
                latest_spy AS (
                    SELECT date, close as spy_close
                    FROM daily_bars
                    WHERE symbol = 'SPY'
                ),
                default_spy AS (
                    SELECT close as default_spy_close
                    FROM daily_bars
                    WHERE symbol = 'SPY'
                    ORDER BY date DESC
                    LIMIT 1
                ),
                target_stock_bars AS (
                    SELECT d.symbol, d.date, d.close, s.spy_close,
                           (d.close / NULLIF(s.spy_close, 0)) * 100.0 as rs_line,
                           ROW_NUMBER() OVER (PARTITION BY d.symbol ORDER BY d.date DESC) as rn
                    FROM daily_bars d
                    JOIN latest_spy s ON d.date = s.date
                    WHERE d.symbol IN (SELECT symbol FROM target_symbols)
                ),
                target_rs_window AS (
                    SELECT symbol, date, close, rs_line, rn,
                           MIN(rs_line) OVER (PARTITION BY symbol) as min_rs,
                           MAX(rs_line) OVER (PARTITION BY symbol) as max_rs,
                           MAX(rs_line) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) as prev_max_rs_252,
                           MAX(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING) as prev_max_close_252
                    FROM target_stock_bars
                    WHERE rn <= 252
                ),
                target_rs_latest AS (
                    SELECT symbol,
                           ROUND(
                               GREATEST(-1.0, LEAST(1.0, 
                                   ((rs_line - min_rs) / NULLIF(max_rs - min_rs, 0)) * 2.0 - 1.0
                               )), 
                               2
                           ) as normalized_rs,
                           (rs_line >= prev_max_rs_252 AND close < prev_max_close_252) as is_rs_blue_dot
                    FROM target_rs_window
                    WHERE rn = 1
                )
                SELECT 
                    s.symbol,
                    s.name,
                    s.exchange,
                    s.sector,
                    s.industry,
                    lb.close,
                    lb.rs_rank,
                    lb.vol_50d_ma,
                    lb.volume,
                    ts.added_at,
                    lb.dollar_vol_50d_ma,
                    s.active,
                    lb.last_trade_date,
                    ROUND((lb.close - lb.prev_close) / NULLIF(lb.prev_close, 0) * 100.0, 2) as chg_pct,
                    ROUND(lb.volume / NULLIF(lb.vol_50d_ma, 0) * 100.0, 0) as rvol_pct,
                    lb.adr_20d,
                    lb.dist_from_52w_high,
                    lb.high_52w,
                    lb.low_52w,
                    lb.ema_10,
                    lb.ema_20,
                    lb.ema_50,
                    lb.sma_200,
                    lb.vcp_is_setup,
                    lb.low_cheat_is_setup,
                    lb.ti_65,
                    lb.ret_1m,
                    lb.ret_3m,
                    lb.ret_6m,
                    lb.atr_20d,
                    s.asset_type,
                    s.next_earnings_date,
                    COALESCE(isp.holders_count, f.inst_holders_count) as inst_holders_count,
                    COALESCE(isp.holders_qoq_change, f.inst_holders_qoq_change) as inst_holders_qoq_change,
                    f.sponsorship_streak,
                    COALESCE(trs.is_rs_blue_dot, lb.is_rs_blue_dot, false) as is_rs_blue_dot,
                    ROUND((lb.close / NULLIF(COALESCE(spy.spy_close, (SELECT default_spy_close FROM default_spy)), 0)) * 100.0, 2) as rs_line,
                    trs.normalized_rs,
                    lb.sma_50,
                    lb.pivot_spread_pct,
                    ROUND(((lb.close - lb.sma_50) / NULLIF(lb.sma_50, 0)) / NULLIF(lb.atr_20d / 100.0, 0), 2) as ext_atr_50,
                    ts.tags,
                    ts.flag_color,
                    lb.ret_1y
                FROM target_symbols ts
                JOIN symbols s ON ts.symbol = s.symbol
                LEFT JOIN all_latest_bars lb ON s.symbol = lb.symbol
                LEFT JOIN latest_fundamentals f ON s.symbol = f.symbol
                LEFT JOIN latest_sponsorship isp ON s.symbol = isp.symbol
                LEFT JOIN latest_spy spy ON lb.last_trade_date = spy.date
                LEFT JOIN target_rs_latest trs ON s.symbol = trs.symbol
                ORDER BY 
                    CASE 
                        WHEN ts.flag_color = 'green' THEN 1
                        WHEN ts.flag_color = 'orange' THEN 2
                        WHEN ts.flag_color = 'blue' THEN 3
                        WHEN ts.flag_color = 'purple' THEN 4
                        WHEN ts.flag_color = 'red' THEN 5
                        ELSE 99
                    END ASC,
                    ts.added_at DESC
            """
            rows = conn.execute(query, [watchlist_id]).fetchall()
            items = [
                {
                    "symbol": row[0],
                    "name": row[1],
                    "exchange": row[2],
                    "sector": row[3],
                    "industry": row[4],
                    "close": row[5],
                    "rs_rank": row[6],
                    "vol_50d_ma": row[7],
                    "volume": row[8],
                    "added_at": str(row[9]) if row[9] else None,
                    "dollar_vol_50d_ma": row[10],
                    "active": bool(row[11]) if len(row) > 11 and row[11] is not None else True,
                    "last_trade_date": str(row[12]) if len(row) > 12 and row[12] else None,
                    "chg_pct": row[13],
                    "rvol_pct": row[14],
                    "adr_20d": row[15],
                    "dist_from_52w_high": row[16],
                    "high_52w": row[17],
                    "low_52w": row[18],
                    "ema_10": row[19],
                    "ema_20": row[20],
                    "ema_50": row[21],
                    "sma_200": row[22],
                    "vcp_is_setup": row[23],
                    "low_cheat_is_setup": row[24],
                    "ti_65": row[25] if len(row) > 25 else None,
                    "ret_1m": row[26] if len(row) > 26 else None,
                    "ret_3m": row[27] if len(row) > 27 else None,
                    "ret_6m": row[28] if len(row) > 28 else None,
                    "atr_20d": row[29] if len(row) > 29 else None,
                    "asset_type": row[30] if len(row) > 30 else None,
                    "next_earnings_date": row[31] if len(row) > 31 else None,
                    "inst_holders_count": row[32] if len(row) > 32 else None,
                    "inst_holders_qoq_change": row[33] if len(row) > 33 else None,
                    "sponsorship_streak": row[34] if len(row) > 34 else 0,
                    "is_rs_blue_dot": bool(row[35]) if len(row) > 35 and row[35] is not None else False,
                    "rs_line": float(row[36]) if len(row) > 36 and row[36] is not None else None,
                    "normalized_rs": float(row[37]) if len(row) > 37 and row[37] is not None else None,
                    "sma_50": row[38] if len(row) > 38 else None,
                    "pivot_spread_pct": row[39] if len(row) > 39 else None,
                    "ext_atr_50": row[40] if len(row) > 40 else None,
                    "tags": [t.strip() for t in (row[41] or "").split(",") if t.strip()] if len(row) > 41 and row[41] else [],
                    "flag_color": str(row[42]).strip().lower() if len(row) > 42 and row[42] else None,
                    "ret_1y": row[43] if len(row) > 43 else None
                }
                for row in rows
            ]
            if enrich_groups and items:
                try:
                    from application.services.group_radar_service import GroupRadarService
                    gr_service = GroupRadarService(self.get_db_path())
                    items = gr_service.enrich_stocks_with_groups(items)
                except Exception as e:
                    logger.error(f"Error enriching watchlist items with groups: {e}")
            return items

    def get_industry_peers(self, symbol: str, limit: int = 6) -> Dict[str, Any]:
        """Retrieve peer stocks in the same industry ranked by RS."""
        symbol = symbol.strip().upper()
        with self.get_read_only_conn() as conn:
            meta = conn.execute(
                "SELECT industry, sector FROM symbols WHERE symbol = ?", [symbol]
            ).fetchone()
            if not meta or not meta[0]:
                return {"symbol": symbol, "industry": None, "sector": None, "peers": []}
            industry = meta[0]
            sector = meta[1]

            query = """
                WITH ranked_bars AS (
                    SELECT 
                        db.symbol, db.close, db.rs_rank, db.volume,
                        ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date DESC) as rn
                    FROM daily_bars db
                    JOIN symbols s ON db.symbol = s.symbol
                    WHERE s.industry = ? AND s.active = true AND db.close >= 1.0
                ),
                latest_bars AS (
                    SELECT * FROM ranked_bars WHERE rn = 1
                ),
                prev_bars AS (
                    SELECT symbol, close as prev_close FROM ranked_bars WHERE rn = 2
                )
                SELECT 
                    s.symbol,
                    s.name,
                    lb.close,
                    lb.rs_rank,
                    ROUND((lb.close - pb.prev_close) / NULLIF(pb.prev_close, 0) * 100.0, 2) as chg_pct
                FROM latest_bars lb
                JOIN symbols s ON lb.symbol = s.symbol
                LEFT JOIN prev_bars pb ON lb.symbol = pb.symbol
                ORDER BY lb.rs_rank DESC NULLS LAST, lb.close DESC
                LIMIT ?
            """
            rows = conn.execute(query, [industry, limit]).fetchall()
            peers = [
                {
                    "symbol": r[0],
                    "name": r[1],
                    "close": r[2],
                    "rs_rank": r[3],
                    "chg_pct": r[4]
                }
                for r in rows
            ]
            return {
                "symbol": symbol,
                "industry": industry,
                "sector": sector,
                "peers": peers
            }

    def _normalize_watchlist_tags(self, tag: Optional[str] = None, tags: Optional[List[str]] = None) -> str:
        all_tags = []
        if tag and isinstance(tag, str):
            all_tags.extend([t.strip().upper() for t in tag.split(",") if t.strip()])
        if tags and isinstance(tags, list):
            for t in tags:
                if isinstance(t, str):
                    all_tags.extend([sub.strip().upper() for sub in t.split(",") if sub.strip()])
        seen = set()
        deduped = []
        for t in all_tags:
            if t not in seen:
                seen.add(t)
                deduped.append(t)
        return ",".join(deduped)

    def _clean_flag_color(self, flag_color: Optional[str]) -> Optional[str]:
        if not flag_color or not isinstance(flag_color, str):
            return None
        cleaned = flag_color.strip().lower()
        if cleaned in ("", "null", "none", "clear", "unflag", "0"):
            return None
        valid_colors = {"green", "orange", "blue", "purple", "red"}
        return cleaned if cleaned in valid_colors else None

    def add_watchlist_item(
        self,
        watchlist_id: int = 1,
        symbol: str = "",
        tag: Optional[str] = None,
        tags: Optional[List[str]] = None,
        flag_color: Optional[str] = None
    ) -> bool:
        with self.get_write_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS watchlist_items (
                    watchlist_id INTEGER NOT NULL DEFAULT 1,
                    symbol VARCHAR NOT NULL,
                    flag_color VARCHAR DEFAULT NULL,
                    tags VARCHAR DEFAULT '',
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (watchlist_id, symbol)
                );
            """)
            try:
                conn.execute("ALTER TABLE watchlist_items ADD COLUMN flag_color VARCHAR DEFAULT NULL;")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE watchlist_items ADD COLUMN tags VARCHAR DEFAULT '';")
            except Exception:
                pass
            symbol_upper = symbol.strip().upper()
            tag_str = self._normalize_watchlist_tags(tag=tag, tags=tags)
            cleaned_color = self._clean_flag_color(flag_color)
            conn.execute("""
                INSERT INTO watchlist_items (watchlist_id, symbol, flag_color, tags)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (watchlist_id, symbol) DO UPDATE SET
                    flag_color = COALESCE(EXCLUDED.flag_color, watchlist_items.flag_color),
                    tags = array_to_string(
                        list_distinct(
                            list_filter(
                                list_concat(
                                    string_split(COALESCE(watchlist_items.tags, ''), ','),
                                    string_split(COALESCE(EXCLUDED.tags, ''), ',')
                                ),
                                x -> x != ''
                            )
                        ),
                        ','
                    );
            """, [watchlist_id, symbol_upper, cleaned_color, tag_str])
            return True

    def add_watchlist_items_batch(
        self,
        watchlist_id: int = 1,
        symbols: Optional[List[str]] = None,
        tag: Optional[str] = None,
        tags: Optional[List[str]] = None,
        flag_color: Optional[str] = None,
        items: Optional[List[Dict[str, Any]]] = None
    ) -> int:
        with self.get_write_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS watchlist_items (
                    watchlist_id INTEGER NOT NULL DEFAULT 1,
                    symbol VARCHAR NOT NULL,
                    flag_color VARCHAR DEFAULT NULL,
                    tags VARCHAR DEFAULT '',
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (watchlist_id, symbol)
                );
            """)
            try:
                conn.execute("ALTER TABLE watchlist_items ADD COLUMN flag_color VARCHAR DEFAULT NULL;")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE watchlist_items ADD COLUMN tags VARCHAR DEFAULT '';")
            except Exception:
                pass
            
            rows = []
            default_color = self._clean_flag_color(flag_color)
            if items:
                for it in items:
                    sym = it.get("symbol", "").strip().upper()
                    if not sym:
                        continue
                    t_str = self._normalize_watchlist_tags(tag=it.get("tag"), tags=it.get("tags"))
                    it_color = self._clean_flag_color(it.get("flag_color")) or default_color
                    rows.append((watchlist_id, sym, it_color, t_str))
            elif symbols:
                cleaned = list(set(s.strip().upper() for s in symbols if s and s.strip()))
                tag_str = self._normalize_watchlist_tags(tag=tag, tags=tags)
                rows = [(watchlist_id, s, default_color, tag_str) for s in cleaned]

            if not rows:
                return 0

            conn.executemany("""
                INSERT INTO watchlist_items (watchlist_id, symbol, flag_color, tags)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (watchlist_id, symbol) DO UPDATE SET
                    flag_color = COALESCE(EXCLUDED.flag_color, watchlist_items.flag_color),
                    tags = array_to_string(
                        list_distinct(
                            list_filter(
                                list_concat(
                                    string_split(COALESCE(watchlist_items.tags, ''), ','),
                                    string_split(COALESCE(EXCLUDED.tags, ''), ',')
                                ),
                                x -> x != ''
                            )
                        ),
                        ','
                    );
            """, rows)
            return len(rows)

    def update_watchlist_item_flag(self, symbol: str, flag_color: Optional[str] = None, watchlist_id: int = 1) -> bool:
        with self.get_write_conn() as conn:
            symbol_upper = symbol.strip().upper()
            cleaned_color = self._clean_flag_color(flag_color)
            conn.execute("UPDATE watchlist_items SET flag_color = ? WHERE watchlist_id = ? AND symbol = ?", [cleaned_color, watchlist_id, symbol_upper])
            return True

    def update_watchlist_item_tags(self, watchlist_id: int, symbol: str, tags: List[str]) -> bool:
        with self.get_write_conn() as conn:
            symbol_upper = symbol.strip().upper()
            tag_str = self._normalize_watchlist_tags(tags=tags)
            conn.execute("UPDATE watchlist_items SET tags = ? WHERE watchlist_id = ? AND symbol = ?", [tag_str, watchlist_id, symbol_upper])
            return True

    def remove_watchlist_item(self, watchlist_id: int, symbol: str) -> bool:
        with self.get_write_conn() as conn:
            symbol_upper = symbol.strip().upper()
            conn.execute("DELETE FROM watchlist_items WHERE watchlist_id = ? AND symbol = ?", [watchlist_id, symbol_upper])
            return True

    def remove_watchlist_items_batch(self, watchlist_id: int, symbols: List[str]) -> int:
        with self.get_write_conn() as conn:
            cleaned = list(set(s.strip().upper() for s in symbols if s and s.strip()))
            if not cleaned:
                return 0
            rows = [(watchlist_id, s) for s in cleaned]
            conn.executemany("DELETE FROM watchlist_items WHERE watchlist_id = ? AND symbol = ?", rows)
            return len(cleaned)

    def clear_watchlist_items(self, watchlist_id: int) -> bool:
        with self.get_write_conn() as conn:
            conn.execute("DELETE FROM watchlist_items WHERE watchlist_id = ?", [watchlist_id])
            return True

db_service = DatabaseService(config_service)

