import logging
from typing import List, Dict, Any, Optional
from collections import defaultdict
import duckdb
import pandas as pd

logger = logging.getLogger(__name__)


class LeaderboardService:
    def __init__(self, db_path: Optional[str] = None, theme_service=None):
        if db_path is None:
            from application.services.database import db_service
            self.db_path = db_service.get_db_path()
        else:
            self.db_path = db_path
        from application.database import check_database_safety
        check_database_safety(self.db_path)
        if theme_service is None:
            from application.services.theme_service import ThemeService
            self.theme_service = ThemeService()
        else:
            self.theme_service = theme_service

    def _get_connection(self):
        from application.database import check_database_safety
        check_database_safety(self.db_path)
        import time
        max_retries = 35
        for attempt in range(max_retries):
            try:
                return duckdb.connect(self.db_path, read_only=True)
            except Exception as e:
                err_msg = str(e).lower()
                is_lock = any(k in err_msg for k in ["lock", "different configuration", "conflict", "held in", "temporarily unavailable", "resource temporarily unavailable"])
                if is_lock and attempt < max_retries - 1:
                    time.sleep(0.05 + attempt * 0.02)
                else:
                    raise

    def _resolve_target_date(self, conn, target_date: Optional[str]) -> str:
        """
        Safely resolves target_date to a valid YYYY-MM-DD string.
        Falls back to MAX(date) in daily_bars if target_date is missing, 'latest',
        'Latest Available', invalid format, or future/unrecognized.
        """
        if target_date:
            cleaned = str(target_date).strip()
            if cleaned.lower() not in ("latest", "latest available", "undefined", "null", "none", ""):
                row = conn.execute(
                    "SELECT MAX(date) FROM daily_bars WHERE date <= TRY_CAST(? AS DATE)",
                    [cleaned]
                ).fetchone()
                if row and row[0]:
                    d = row[0]
                    return d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)

        # Fall back to latest available trading date
        row = conn.execute("SELECT MAX(date) FROM daily_bars WHERE date <= CURRENT_DATE").fetchone()
        if row and row[0]:
            d = row[0]
            return d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)

        max_any = conn.execute("SELECT MAX(date) FROM daily_bars").fetchone()
        if max_any and max_any[0]:
            d = max_any[0]
            return d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)

        return ""

    def get_leaderboard(
        self,
        target_date: Optional[str] = None,
        board: str = "near_52w_high",
        min_rs: Optional[int] = None,
        max_dist_high: float = 10.0,
        sector: Optional[str] = None,
        industry: Optional[str] = None,
        theme: Optional[str] = None,
        include_all_group_stocks: bool = False
    ) -> Dict[str, Any]:
        """
        Executes Boards Playbook query:
        Boards supported:
        - near_52w_high: Stocks within max_dist_high% (default 10%) of 52-week high with bullish MAs: Close > 10 EMA > 20 EMA > 50 EMA
        - new_highs: Stocks reaching new 52-week highs on the date (is_52w_high=True or high >= high_52w or dist_from_52w_high <= 0.2)
        - gainers: Top % gainers for the session (change_pct > 0, price >= $5, volume >= 50k)
        - strongest: Highest relative strength leaders (RS >= 90, price > 50 EMA, 10 > 20 EMA)
        - pre_market: Opening gap and pre-market momentum leaders (Gap >= 1.0%)

        Includes:
        - Exact metrics: Today (% change), RVOL, 1W (% return over 5 trading days), 1M, 3M, YTD, Pivot RS, Off 52w, Days at Highs, ATR extension
        - Sector & Industry concentration (Left/Right two-level hierarchy)
        - Top 20 RS institutional clustering
        """
        try:
            with self._get_connection() as conn:
                # 1. Resolve actual target date safely
                actual_date_str = self._resolve_target_date(conn, target_date)
                if not actual_date_str:
                    return {"summary": {}, "sector_distribution": [], "industry_distribution": [], "theme_distribution": [], "stocks": []}

                # Previous date for day change calculation
                prev_row = conn.execute(
                    "SELECT MAX(date) FROM daily_bars WHERE date < CAST(? AS DATE)",
                    [actual_date_str]
                ).fetchone()
                prev_date_str = (
                    prev_row[0].strftime("%Y-%m-%d") if (prev_row and prev_row[0] and hasattr(prev_row[0], "strftime"))
                    else str(prev_row[0]) if (prev_row and prev_row[0]) else actual_date_str
                )

                # 5 trading days ago for 1-Week (1W) return calculation (exact 1W metric)
                w1_row = conn.execute("""
                    SELECT date FROM (
                        SELECT DISTINCT date FROM daily_bars WHERE date < CAST(? AS DATE) ORDER BY date DESC LIMIT 5
                    ) ORDER BY date ASC LIMIT 1
                """, [actual_date_str]).fetchone()
                w1_date_str = (
                    w1_row[0].strftime("%Y-%m-%d") if (w1_row and w1_row[0] and hasattr(w1_row[0], "strftime"))
                    else str(w1_row[0]) if (w1_row and w1_row[0]) else prev_date_str
                )

                # Normalize board key
                board_key = (board or "near_52w_high").strip().lower()
                if board_key in ("near_highs", "near_52w", "near_52w_highs"):
                    board_key = "near_52w_high"
                elif board_key in ("liquid_momentum", "momentum", "martin_leaders", "leaders"):
                    board_key = "liquid_momentum"
                elif board_key in ("daily_movers", "movers", "fresh_rotation"):
                    board_key = "daily_movers"
                elif board_key in ("new_highs", "new_high", "new_52w_highs", "new_52w_high"):
                    board_key = "new_highs"
                elif board_key in ("new_rs_highs", "rs_highs", "rs_high", "new_rs_high"):
                    board_key = "new_rs_highs"
                elif board_key in ("gainer", "top_gainers"):
                    board_key = "gainers"
                elif board_key in ("strong", "rs_leaders"):
                    board_key = "strongest"
                elif board_key in ("premarket", "pre_market_gainers"):
                    board_key = "pre_market"

                # Default min_rs based on board
                if min_rs is None:
                    if board_key in ("gainers", "daily_movers", "new_highs", "pre_market", "new_rs_highs"):
                        min_rs = 0
                    else:
                        min_rs = 80
                else:
                    try:
                        min_rs = int(min_rs)
                    except (ValueError, TypeError):
                        min_rs = 0

                # Ensure temp_emas exists
                conn.execute("CREATE OR REPLACE TEMP TABLE temp_emas (symbol VARCHAR, ema_10 DOUBLE, ema_20 DOUBLE, ema_50 DOUBLE)")

                # Check if EMA 10 is populated in daily_bars for this date
                has_ema_count = conn.execute(
                    "SELECT count(ema_10) FROM daily_bars WHERE date = CAST(? AS DATE) AND ema_10 IS NOT NULL",
                    [actual_date_str]
                ).fetchone()[0]

                if has_ema_count < 50:
                    # Dynamically compute EMAs for candidate stocks on older dates
                    hist_rows = conn.execute("""
                        WITH candidates AS (
                            SELECT symbol FROM daily_bars WHERE date = CAST(? AS DATE)
                        ),
                        ranked_bars AS (
                            SELECT b.symbol, b.date, b.close,
                                   ROW_NUMBER() OVER (PARTITION BY b.symbol ORDER BY b.date DESC) as rn
                            FROM daily_bars b
                            JOIN candidates c ON b.symbol = c.symbol
                            WHERE b.date <= CAST(? AS DATE)
                        )
                        SELECT symbol, date, close
                        FROM ranked_bars
                        WHERE rn <= 60
                        ORDER BY symbol, date ASC
                    """, [actual_date_str, actual_date_str]).fetchall()

                    sym_history = defaultdict(list)
                    for s, dt, c in hist_rows:
                        if c is not None:
                            sym_history[s].append(float(c))

                    from application.engine.indicators import calculate_ema as _calc_ema

                    records = [
                        (s, _calc_ema(p, 10), _calc_ema(p, 20), _calc_ema(p, 50))
                        for s, p in sym_history.items()
                    ]
                    if records:
                        df_temp = pd.DataFrame(records, columns=['symbol', 'ema_10', 'ema_20', 'ema_50'])
                        conn.register('df_reg', df_temp)
                        conn.execute("INSERT INTO temp_emas SELECT * FROM df_reg")
                        conn.unregister('df_reg')

                # Configure board query parameters and clauses
                join_gainers = ""
                join_rs = ""
                rs_ctes = ""
                extra_target_select = "CAST(NULL AS DOUBLE) as rs_line, false as is_rs_52w_high, false as is_rs_blue_dot, false as is_rs_ath,"
                if board_key == "near_52w_high":
                    board_where = """
                        AND d.dist_from_52w_high IS NOT NULL
                        AND d.dist_from_52w_high <= ?
                        AND d.close > COALESCE(d.ema_10, te.ema_10) 
                        AND COALESCE(d.ema_10, te.ema_10) > COALESCE(d.ema_20, te.ema_20) 
                        AND COALESCE(d.ema_20, te.ema_20) > COALESCE(d.ema_50, te.ema_50, d.sma_50)
                    """
                    board_params = [float(max_dist_high)]
                    order_by = "t.rs_rank DESC, t.rvol DESC"
                elif board_key == "liquid_momentum":
                    board_where = """
                        AND d.close >= 5.0
                        AND COALESCE(d.dollar_vol_50d_ma, d.close * d.vol_50d_ma, 0) >= 30000000
                        AND COALESCE(d.adr_20d, 0) >= 3.5
                        AND d.close > COALESCE(d.ema_20, te.ema_20)
                        AND COALESCE(d.ema_10, te.ema_10) > COALESCE(d.ema_50, te.ema_50, d.sma_50)
                        AND (
                            COALESCE(d.ret_1m, 0) >= 20.0
                            OR COALESCE(d.ret_3m, 0) >= 40.0
                            OR COALESCE(d.ret_6m, 0) >= 70.0
                        )
                    """
                    board_params = []
                    order_by = "COALESCE(t.ret_1m, -999) DESC, t.rs_rank DESC"
                elif board_key == "daily_movers":
                    join_gainers = "JOIN daily_bars p_gain ON d.symbol = p_gain.symbol"
                    board_where = """
                        AND p_gain.date = CAST(? AS DATE)
                        AND p_gain.close > 0
                        AND ((d.close - p_gain.close) / p_gain.close * 100.0) >= 4.0
                        AND d.close >= 5.0
                        AND COALESCE(d.dollar_vol_50d_ma, d.close * d.vol_50d_ma, 0) >= 20000000
                        AND COALESCE(d.rel_vol_50d, 0) >= 1.3
                        AND (d.high > d.low AND ((d.close - d.low) / (d.high - d.low)) >= 0.55)
                    """
                    board_params = [prev_date_str]
                    order_by = "change_pct DESC, t.rvol DESC"
                elif board_key == "new_highs":
                    board_where = """
                        AND (d.is_52w_high = true OR d.high >= d.high_52w OR d.dist_from_52w_high <= 0.2)
                        AND d.close >= 5.0
                    """
                    board_params = []
                    order_by = "t.rs_rank DESC, t.rvol DESC"
                elif board_key == "new_rs_highs":
                    rs_ctes = f"""
                    calendar_dates AS (
                        SELECT DISTINCT date 
                        FROM daily_bars 
                        WHERE date <= CAST('{actual_date_str}' AS DATE) 
                        ORDER BY date DESC
                    ),
                    d0_date AS (SELECT date FROM calendar_dates LIMIT 1),
                    min_260_date AS (
                        SELECT MIN(date) as date FROM (SELECT date FROM calendar_dates LIMIT 260)
                    ),
                    d0_candidates AS (
                        SELECT d.symbol, d.date, d.close
                        FROM daily_bars d
                        JOIN symbols s ON d.symbol = s.symbol
                        WHERE d.date = (SELECT date FROM d0_date)
                          AND d.close >= 5.0
                          AND (s.asset_type IS NULL OR UPPER(s.asset_type) NOT LIKE '%ETF%')
                          AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
                    ),
                    rs_history AS (
                        SELECT d.symbol, d.date, d.close, b.close as spy_close,
                               ROUND((d.close / NULLIF(b.close, 0)) * 100.0, 4) as rs_line
                        FROM daily_bars d
                        JOIN daily_bars b ON d.date = b.date AND b.symbol = 'SPY'
                        WHERE d.symbol IN (SELECT symbol FROM d0_candidates)
                          AND d.date <= (SELECT date FROM d0_date)
                          AND d.date >= (SELECT date FROM min_260_date)
                    ),
                    rs_rolling AS (
                        SELECT symbol, date, close, rs_line,
                               COUNT(rs_line) OVER (
                                   PARTITION BY symbol 
                                   ORDER BY date 
                                   ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING
                               ) as rs_cnt,
                               MAX(rs_line) OVER (
                                   PARTITION BY symbol 
                                   ORDER BY date 
                                   ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING
                               ) as prev_rs_52w_high,
                               MAX(close) OVER (
                                   PARTITION BY symbol 
                                   ORDER BY date 
                                   ROWS BETWEEN 252 PRECEDING AND 1 PRECEDING
                               ) as prev_close_52w_high
                        FROM rs_history
                    ),
                    rs_52w_targets AS (
                        SELECT symbol, date, close, rs_line, prev_rs_52w_high, prev_close_52w_high,
                               (rs_line >= prev_rs_52w_high) as is_rs_52w_high,
                               (rs_line >= prev_rs_52w_high AND close < COALESCE(prev_close_52w_high, close)) as is_rs_blue_dot
                        FROM rs_rolling
                        WHERE date = (SELECT date FROM d0_date)
                          AND prev_rs_52w_high IS NOT NULL
                          AND rs_cnt >= 50
                          AND rs_line >= prev_rs_52w_high
                    ),
                    ath_history AS (
                        SELECT d.symbol, d.date, (d.close / NULLIF(b.close, 0)) * 100.0 as full_rs
                        FROM daily_bars d
                        JOIN daily_bars b ON d.date = b.date AND b.symbol = 'SPY'
                        WHERE d.symbol IN (SELECT symbol FROM rs_52w_targets)
                          AND d.date <= (SELECT date FROM d0_date)
                    ),
                    ath_calc AS (
                        SELECT symbol,
                               MAX(CASE WHEN date < (SELECT date FROM d0_date) THEN full_rs ELSE NULL END) as prev_ath_rs
                        FROM ath_history
                        GROUP BY symbol
                    ),
                    rs_final_targets AS (
                        SELECT t.symbol, ROUND(t.rs_line, 2) as rs_line, t.is_rs_52w_high, t.is_rs_blue_dot,
                               (t.rs_line >= COALESCE(a.prev_ath_rs, t.rs_line)) as is_rs_ath
                        FROM rs_52w_targets t
                        LEFT JOIN ath_calc a ON t.symbol = a.symbol
                    ),
                    """
                    join_rs = "JOIN rs_final_targets rst ON d.symbol = rst.symbol"
                    extra_target_select = "rst.rs_line, rst.is_rs_52w_high, rst.is_rs_blue_dot, rst.is_rs_ath,"
                    board_where = "AND d.close >= 5.0"
                    board_params = []
                    order_by = "t.rs_rank DESC, t.rvol DESC"
                elif board_key == "gainers":
                    join_gainers = "JOIN daily_bars p_gain ON d.symbol = p_gain.symbol"
                    board_where = """
                        AND p_gain.date = CAST(? AS DATE)
                        AND d.close > p_gain.close
                        AND d.close >= 5.0
                        AND d.volume >= 50000
                    """
                    board_params = [prev_date_str]
                    order_by = "change_pct DESC, t.rvol DESC"
                elif board_key == "strongest":
                    board_where = """
                        AND d.rs_rank >= 90
                        AND d.close >= 5.0
                        AND d.close > COALESCE(d.ema_50, te.ema_50, d.sma_50)
                        AND COALESCE(d.ema_10, te.ema_10) > COALESCE(d.ema_20, te.ema_20)
                    """
                    board_params = []
                    order_by = "t.rs_rank DESC, t.rvol DESC"
                elif board_key == "pre_market":
                    board_where = """
                        AND COALESCE(d.gap_pct, 0.0) >= 1.0
                        AND d.close >= 5.0
                    """
                    board_params = []
                    order_by = "t.gap_pct DESC, t.rvol DESC"
                else:
                    board_where = """
                        AND d.dist_from_52w_high IS NOT NULL
                        AND d.dist_from_52w_high <= ?
                    """
                    board_params = [float(max_dist_high)]
                    order_by = "t.rs_rank DESC, t.rvol DESC"

                # 2. Main query for all qualified stocks
                query = f"""
                WITH {rs_ctes}
                target_universe AS (
                    SELECT 
                        d.symbol,
                        s.name,
                        COALESCE(s.sector, 'Unassigned') as sector,
                        COALESCE(s.industry, 'Unassigned') as industry,
                        s.exchange,
                        d.close,
                        d.volume,
                        d.vol_50d_ma,
                        COALESCE(d.rel_vol_50d, 0.0) as rvol,
                        d.rs_rank,
                        d.rs_score,
                        d.dist_from_52w_high,
                        d.high_52w,
                        COALESCE(d.ema_10, te.ema_10) as ema_10,
                        COALESCE(d.ema_20, te.ema_20) as ema_20,
                        COALESCE(d.ema_50, te.ema_50, d.sma_50) as ema_50,
                        COALESCE(d.atr_20d, 3.0) as atr_20d,
                        COALESCE(d.adr_20d, 0.0) as adr_20d,
                        COALESCE(d.dollar_vol_50d_ma, d.close * d.vol_50d_ma, 0.0) as dollar_vol_50d_ma,
                        ROUND((d.close - COALESCE(d.ema_10, te.ema_10)) / NULLIF(d.close * (COALESCE(d.atr_20d, 3.0) / 100.0), 0), 2) as ext_atr_10ema,
                        ROUND((d.close - COALESCE(d.ema_20, te.ema_20)) / NULLIF(d.close * (COALESCE(d.atr_20d, 3.0) / 100.0), 0), 2) as ext_atr_20ema,
                        ROUND(d.ret_1m, 2) as ret_1m,
                        ROUND(d.ret_3m, 2) as ret_3m,
                        ROUND(d.ret_6m, 2) as ret_6m,
                        ROUND(d.ret_1y, 2) as ret_1y,
                        COALESCE(d.gap_pct, 0.0) as gap_pct,
                        {extra_target_select}
                    FROM daily_bars d
                    JOIN symbols s ON d.symbol = s.symbol
                    LEFT JOIN temp_emas te ON d.symbol = te.symbol
                    {join_gainers}
                    {join_rs}
                    WHERE d.date = CAST(? AS DATE)
                      AND (s.asset_type IS NULL OR UPPER(s.asset_type) NOT LIKE '%ETF%')
                      AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
                      {board_where}
                ),
                prev_closes AS (
                    SELECT 
                        b.symbol,
                        b.close as prev_close
                    FROM daily_bars b
                    JOIN target_universe t ON b.symbol = t.symbol
                    WHERE b.date = CAST(? AS DATE)
                ),
                w1_closes AS (
                    SELECT 
                        b.symbol,
                        b.close as w1_close
                    FROM daily_bars b
                    JOIN target_universe t ON b.symbol = t.symbol
                    WHERE b.date = CAST(? AS DATE)
                ),
                ytd_closes AS (
                    SELECT 
                        b.symbol,
                        b.close as ytd_base_close
                    FROM daily_bars b
                    JOIN target_universe t ON b.symbol = t.symbol
                    WHERE b.date = (SELECT MAX(date) FROM daily_bars WHERE date < date_trunc('year', CAST(? AS DATE)))
                ),
                ranked_history AS (
                    SELECT 
                        b.symbol,
                        b.date,
                        b.dist_from_52w_high <= 10.0 as is_near_high,
                        ROW_NUMBER() OVER (PARTITION BY b.symbol ORDER BY b.date DESC) as rn
                    FROM daily_bars b
                    JOIN target_universe t ON b.symbol = t.symbol
                    WHERE b.date <= CAST(? AS DATE)
                ),
                first_break AS (
                    SELECT 
                        symbol,
                        MIN(rn) - 1 as days_at_highs
                    FROM ranked_history
                    WHERE NOT is_near_high
                    GROUP BY symbol
                )
                SELECT 
                    t.symbol,
                    t.name,
                    t.sector,
                    t.industry,
                    t.exchange,
                    t.close,
                    p.prev_close,
                    ROUND((t.close - p.prev_close) / NULLIF(p.prev_close, 0) * 100, 2) as change_pct,
                    t.volume,
                    t.vol_50d_ma,
                    t.rvol,
                    t.rs_rank,
                    t.rs_score,
                    t.dist_from_52w_high,
                    t.high_52w,
                    t.ema_10,
                    t.ema_20,
                    t.ema_50,
                    t.atr_20d,
                    t.ext_atr_10ema,
                    t.ext_atr_20ema,
                    COALESCE(fb.days_at_highs, 252) as days_at_highs,
                    t.ret_1m,
                    t.ret_3m,
                    t.ret_6m,
                    ROUND((t.close - y.ytd_base_close) / NULLIF(y.ytd_base_close, 0) * 100, 2) as ret_ytd,
                    ROUND((t.close - w1.w1_close) / NULLIF(w1.w1_close, 0) * 100, 2) as ret_1w,
                    t.gap_pct,
                    t.rs_line,
                    t.is_rs_52w_high,
                    t.is_rs_blue_dot,
                    t.is_rs_ath,
                    t.ret_1y,
                    t.adr_20d,
                    t.dollar_vol_50d_ma
                FROM target_universe t
                LEFT JOIN prev_closes p ON t.symbol = p.symbol
                LEFT JOIN w1_closes w1 ON t.symbol = w1.symbol
                LEFT JOIN ytd_closes y ON t.symbol = y.symbol
                LEFT JOIN first_break fb ON t.symbol = fb.symbol
                ORDER BY {order_by}
                """

                params = (
                    [actual_date_str]
                    + board_params
                    + [prev_date_str, w1_date_str, actual_date_str, actual_date_str]
                )

                rows = conn.execute(query, params).fetchall()

                board_meta = {
                    "liquid_momentum": {
                        "title": "Liquid Momentum",
                        "desc_template": "{count} liquid momentum leaders ($Vol ≥ $30M, ADR ≥ 3.5%, 1M≥20% / 3M≥40% / 6M≥70%, above 20 EMA) as of {date}"
                    },
                    "daily_movers": {
                        "title": "Daily Movers",
                        "desc_template": "{count} fresh liquid movers (+4%+, RVol ≥ 1.3x, $Vol ≥ $20M, strong close) as of {date}"
                    },
                    "near_52w_high": {
                        "title": "Near 52w high",
                        "desc_template": "{count} stocks within 10% of their 52-week high, price > 10 > 20 > 50 EMA as of {date}"
                    },
                    "new_highs": {
                        "title": "New highs",
                        "desc_template": "{count} stocks reaching new 52-week highs as of {date}"
                    },
                    "new_rs_highs": {
                        "title": "New RS highs",
                        "desc_template": "{count} stocks reaching new 52-week Relative Strength highs (vs SPY) as of {date}"
                    },
                    "gainers": {
                        "title": "Gainers",
                        "desc_template": "{count} top daily percentage gainers (price ≥ $5, vol ≥ 50k) as of {date}"
                    },
                    "strongest": {
                        "title": "Strongest",
                        "desc_template": "{count} relative strength leaders (RS ≥ 90, price > 50 EMA) as of {date}"
                    },
                    "pre_market": {
                        "title": "Pre-market",
                        "desc_template": "{count} opening gap and pre-market leaders (Gap ≥ +1.0%) as of {date}"
                    }
                }
                meta = board_meta.get(board_key, board_meta["near_52w_high"])
                board_title = meta["title"]

                # Process raw rows into structured stock dicts
                all_stocks = []
                for r in rows:
                    sym = r[0]
                    name = r[1] or sym
                    sec = r[2] or "Unassigned"
                    ind = r[3] or "Unassigned"
                    exch = r[4] or ""
                    close_price = round(float(r[5]), 2) if r[5] is not None else 0.0
                    prev_close = round(float(r[6]), 2) if r[6] is not None else None
                    chg_pct = round(float(r[7]), 2) if r[7] is not None else 0.0
                    vol = int(r[8]) if r[8] is not None else 0
                    vol_ma = round(float(r[9]), 0) if r[9] is not None else 0
                    rvol = round(float(r[10]), 2) if r[10] is not None else 0.0
                    rs_rank = int(r[11]) if r[11] is not None else 0
                    rs_score = round(float(r[12]), 1) if r[12] is not None else 0.0
                    dist_52w = round(float(r[13]), 2) if r[13] is not None else 0.0
                    high_52w = round(float(r[14]), 2) if r[14] is not None else 0.0
                    ema10 = round(float(r[15]), 2) if r[15] is not None else None
                    ema20 = round(float(r[16]), 2) if r[16] is not None else None
                    ema50 = round(float(r[17]), 2) if r[17] is not None else None
                    atr20d = round(float(r[18]), 2) if r[18] is not None else 0.0
                    ext_10ema = round(float(r[19]), 2) if r[19] is not None else 0.0
                    ext_20ema = round(float(r[20]), 2) if r[20] is not None else 0.0
                    days_at_highs = int(r[21]) if r[21] is not None else 0
                    ret_1m = round(float(r[22]), 2) if r[22] is not None else None
                    ret_3m = round(float(r[23]), 2) if r[23] is not None else None
                    ret_6m = round(float(r[24]), 2) if r[24] is not None else None
                    ret_ytd = round(float(r[25]), 2) if r[25] is not None else None
                    ret_1w = round(float(r[26]), 2) if r[26] is not None else None
                    gap_pct = round(float(r[27]), 2) if r[27] is not None else 0.0
                    rs_line = round(float(r[28]), 2) if len(r) > 28 and r[28] is not None else None
                    is_rs_52w = bool(r[29]) if len(r) > 29 and r[29] is not None else False
                    is_blue_dot = bool(r[30]) if len(r) > 30 and r[30] is not None else False
                    is_ath = bool(r[31]) if len(r) > 31 and r[31] is not None else False
                    ret_1y = round(float(r[32]), 2) if len(r) > 32 and r[32] is not None else None
                    adr_20d = round(float(r[33]), 2) if len(r) > 33 and r[33] is not None else None
                    dollar_vol_50d = round(float(r[34]), 0) if len(r) > 34 and r[34] is not None else None

                    # Status categorizations based on playbook
                    # Days at Highs: 30-120 sweet spot, <30 fresh breakout, >120 extended/mature
                    if 30 <= days_at_highs <= 120:
                        status_days = "sweet_spot"
                    elif days_at_highs < 30:
                        status_days = "fresh"
                    else:
                        status_days = "extended"

                    # Extension in ATRs from 10 EMA: <= 2.0 healthy, 2.0-3.0 normal, >3.0 overextended
                    if ext_10ema <= 2.0:
                        status_atr = "healthy"
                    elif ext_10ema <= 3.0:
                        status_atr = "normal"
                    else:
                        status_atr = "overextended"

                    # RVOL expansion: >= 1.2x (120%)
                    status_rvol = "expanding" if rvol >= 1.2 else "normal"

                    all_stocks.append({
                        "symbol": sym,
                        "name": name,
                        "sector": sec,
                        "industry": ind,
                        "exchange": exch,
                        "close": close_price,
                        "prev_close": prev_close,
                        "change_pct": chg_pct,
                        "volume": vol,
                        "vol_50d_ma": vol_ma,
                        "rvol": rvol,
                        "rs_rank": rs_rank,
                        "rs_score": rs_score,
                        "dist_from_52w_high": dist_52w,
                        "high_52w": high_52w,
                        "ema_10": ema10,
                        "ema_20": ema20,
                        "ema_50": ema50,
                        "atr_20d": atr20d,
                        "adr_20d": adr_20d,
                        "dollar_vol_50d_ma": dollar_vol_50d,
                        "ext_atr_10ema": ext_10ema,
                        "ext_atr_20ema": ext_20ema,
                        "days_at_highs": days_at_highs,
                        "ret_1w": ret_1w,
                        "ret_1m": ret_1m,
                        "ret_3m": ret_3m,
                        "ret_6m": ret_6m,
                        "ret_1y": ret_1y,
                        "ret_ytd": ret_ytd,
                        "gap_pct": gap_pct,
                        "rs_line": rs_line,
                        "is_rs_52w_high": is_rs_52w,
                        "is_rs_blue_dot": is_blue_dot,
                        "is_rs_ath": is_ath,
                        "status_days": status_days,
                        "status_atr": status_atr,
                        "status_rvol": status_rvol
                    })

                total_all = len(all_stocks)
                if total_all == 0:
                    empty_desc = f"0 stocks found for {board_title} as of {actual_date_str}"
                    return {
                        "date": actual_date_str,
                        "board": board_key,
                        "board_title": board_title,
                        "board_description": empty_desc,
                        "summary": {
                            "board": board_key,
                            "board_title": board_title,
                            "board_description": empty_desc,
                            "total_candidates": 0,
                            "total_universe_qualified": 0,
                            "total_sectors": 0,
                            "total_industries": 0,
                            "top_cluster_industry": "None",
                            "top_cluster_count": 0,
                            "top_cluster_stocks": [],
                            "date": actual_date_str,
                            "top_sector": "None",
                            "top_sector_pct": 0,
                            "top_3_sectors_pct": 0,
                            "median_days_at_highs": 0,
                            "sweet_spot_count": 0,
                            "healthy_atr_count": 0,
                            "expanding_vol_count": 0,
                            "rs_90_count": 0,
                            "blue_dot_count": 0,
                            "ath_rs_count": 0
                        },
                        "sector_distribution": [],
                        "industry_distribution": [],
                        "theme_distribution": [],
                        "stocks": []
                    }

                # 3. Calculate Sector, Industry & Theme Concentration
                sym_to_themes: Dict[str, List[str]] = {}
                theme_desc_map: Dict[str, str] = {}
                try:
                    all_themes = self.theme_service.load_themes()
                    for th in all_themes:
                        th_name = (th.get("name") or "").strip()
                        if not th_name:
                            continue
                        theme_desc_map[th_name] = (th.get("description") or "").strip()
                        for sym in (th.get("symbols") or []):
                            if isinstance(sym, str):
                                su = sym.strip().upper()
                                if su:
                                    if su not in sym_to_themes:
                                        sym_to_themes[su] = []
                                    if th_name not in sym_to_themes[su]:
                                        sym_to_themes[su].append(th_name)
                except Exception as th_err:
                    logger.error(f"Error loading themes in LeaderboardService: {th_err}")

                sec_map = {}
                ind_map = {}
                theme_map = {}
                unmapped_count = 0

                # Active universe member counts per sector / industry / theme on actual_date_str (zero lookahead)
                sec_total_members: Dict[str, int] = defaultdict(int)
                ind_total_members: Dict[tuple, int] = defaultdict(int)
                theme_total_members: Dict[str, int] = defaultdict(int)
                universe_member_rows = conn.execute("""
                    SELECT d.symbol,
                           COALESCE(s.sector, 'Unassigned') as sector,
                           COALESCE(s.industry, 'Unassigned') as industry
                    FROM daily_bars d
                    JOIN symbols s ON d.symbol = s.symbol
                    WHERE d.date = CAST(? AS DATE)
                      AND (s.asset_type IS NULL OR UPPER(s.asset_type) NOT LIKE '%ETF%')
                      AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
                """, [actual_date_str]).fetchall()
                for u_sym, u_sec, u_ind in universe_member_rows:
                    u_sec_c = u_sec or "Unassigned"
                    u_ind_c = u_ind or "Unassigned"
                    sec_total_members[u_sec_c] += 1
                    ind_total_members[(u_ind_c, u_sec_c)] += 1
                    for th_name in sym_to_themes.get((u_sym or "").strip().upper(), []):
                        theme_total_members[th_name] += 1

                def _calc_strength_score(count: int, total_members: int, avg_rs: float, avg_ret_1m: Optional[float]):
                    denom = max(total_members, count, 1)
                    breadth_pct = round(count * 100.0 / denom, 1)
                    # Bayesian-damped breadth penalizes tiny 1-stock noise and huge low-breadth groups
                    damped_breadth = min(100.0, (count / (denom + 3.0)) * 100.0 * 2.5)
                    rs_comp = max(0.0, min(100.0, float(avg_rs or 0.0)))
                    mom_comp = max(0.0, min(100.0, float(avg_ret_1m or 0.0) * 2.0))
                    strength_score = round(0.45 * damped_breadth + 0.30 * rs_comp + 0.25 * mom_comp, 1)
                    return denom, breadth_pct, strength_score

                for s in all_stocks:
                    sym_upper = (s.get("symbol") or "").strip().upper()
                    stock_themes = sym_to_themes.get(sym_upper, [])
                    s["themes"] = stock_themes
                    s["theme"] = stock_themes[0] if stock_themes else None
                    s["is_board_qualified"] = True

                    if s["rs_rank"] < min_rs:
                        continue
                    if not stock_themes:
                        unmapped_count += 1
                    sec_name = s["sector"]
                    ind_name = s["industry"]
                    dist = float(s["dist_from_52w_high"]) if s["dist_from_52w_high"] is not None else 0.0
                    days = int(s["days_at_highs"]) if s["days_at_highs"] is not None else 0
                    rs_val = float(s["rs_rank"]) if s["rs_rank"] is not None else 0.0
                    r1m_val = float(s["ret_1m"]) if s.get("ret_1m") is not None else None

                    stock_item = {
                        "symbol": s["symbol"],
                        "name": s["name"],
                        "rs_rank": s["rs_rank"],
                        "change_pct": s["change_pct"],
                        "close": s["close"],
                        "days_at_highs": s["days_at_highs"],
                        "ext_atr_10ema": s["ext_atr_10ema"],
                        "ret_1w": s.get("ret_1w")
                    }

                    # Sector aggregation
                    if sec_name not in sec_map:
                        sec_map[sec_name] = {
                            "sector": sec_name,
                            "count": 0,
                            "total_dist": 0.0,
                            "total_days": 0,
                            "total_rs": 0.0,
                            "ret_1m_sum": 0.0,
                            "ret_1m_cnt": 0,
                            "industries": {},
                            "top_stocks": []
                        }
                    sec_map[sec_name]["count"] += 1
                    sec_map[sec_name]["total_dist"] += dist
                    sec_map[sec_name]["total_days"] += days
                    sec_map[sec_name]["total_rs"] += rs_val
                    if r1m_val is not None:
                        sec_map[sec_name]["ret_1m_sum"] += r1m_val
                        sec_map[sec_name]["ret_1m_cnt"] += 1

                    if ind_name not in sec_map[sec_name]["industries"]:
                        sec_map[sec_name]["industries"][ind_name] = {
                            "count": 0,
                            "total_dist": 0.0,
                            "total_days": 0
                        }
                    sec_map[sec_name]["industries"][ind_name]["count"] += 1
                    sec_map[sec_name]["industries"][ind_name]["total_dist"] += dist
                    sec_map[sec_name]["industries"][ind_name]["total_days"] += days

                    if len(sec_map[sec_name]["top_stocks"]) < 5:
                        sec_map[sec_name]["top_stocks"].append(stock_item)

                    # Market-wide Industry aggregation
                    ind_key = (ind_name, sec_name)
                    if ind_key not in ind_map:
                        ind_map[ind_key] = {
                            "industry": ind_name,
                            "sector": sec_name,
                            "count": 0,
                            "total_dist": 0.0,
                            "total_days": 0,
                            "total_rs": 0.0,
                            "ret_1m_sum": 0.0,
                            "ret_1m_cnt": 0,
                            "top_stocks": []
                        }
                    ind_map[ind_key]["count"] += 1
                    ind_map[ind_key]["total_dist"] += dist
                    ind_map[ind_key]["total_days"] += days
                    ind_map[ind_key]["total_rs"] += rs_val
                    if r1m_val is not None:
                        ind_map[ind_key]["ret_1m_sum"] += r1m_val
                        ind_map[ind_key]["ret_1m_cnt"] += 1
                    if len(ind_map[ind_key]["top_stocks"]) < 5:
                        ind_map[ind_key]["top_stocks"].append(stock_item)

                    # Theme aggregation (many-to-many)
                    for th_name in stock_themes:
                        if th_name not in theme_map:
                            theme_map[th_name] = {
                                "theme": th_name,
                                "description": theme_desc_map.get(th_name, ""),
                                "count": 0,
                                "total_dist": 0.0,
                                "total_days": 0,
                                "total_rs": 0.0,
                                "ret_1m_sum": 0.0,
                                "ret_1m_cnt": 0,
                                "top_stocks": []
                            }
                        theme_map[th_name]["count"] += 1
                        theme_map[th_name]["total_dist"] += dist
                        theme_map[th_name]["total_days"] += days
                        theme_map[th_name]["total_rs"] += rs_val
                        if r1m_val is not None:
                            theme_map[th_name]["ret_1m_sum"] += r1m_val
                            theme_map[th_name]["ret_1m_cnt"] += 1
                        if len(theme_map[th_name]["top_stocks"]) < 5:
                            theme_map[th_name]["top_stocks"].append(stock_item)

                rs_qualified_count = sum(item["count"] for item in sec_map.values()) or 1

                # 3b. 5-Day Leader-Count Velocity (zero lookahead: strictly evaluated on w1_date_str)
                w1_sec_counts: Dict[str, int] = defaultdict(int)
                w1_ind_counts: Dict[tuple, int] = defaultdict(int)
                w1_theme_counts: Dict[str, int] = defaultdict(int)
                has_w1_velocity = False
                if w1_date_str and w1_date_str != actual_date_str and board_key != "new_rs_highs":
                    try:
                        w1_where = (
                            board_where
                            .replace("COALESCE(d.ema_10, te.ema_10)", "d.ema_10")
                            .replace("COALESCE(d.ema_20, te.ema_20)", "d.ema_20")
                            .replace("COALESCE(d.ema_50, te.ema_50, d.sma_50)", "COALESCE(d.ema_50, d.sma_50)")
                        )
                        w1_params = [w1_date_str]
                        if join_gainers:
                            w1_prev_row = conn.execute(
                                "SELECT MAX(date) FROM daily_bars WHERE date < CAST(? AS DATE)",
                                [w1_date_str]
                            ).fetchone()
                            w1_prev_str = (
                                w1_prev_row[0].strftime("%Y-%m-%d") if (w1_prev_row and w1_prev_row[0] and hasattr(w1_prev_row[0], "strftime"))
                                else str(w1_prev_row[0]) if (w1_prev_row and w1_prev_row[0]) else None
                            )
                            if w1_prev_str:
                                w1_params.append(w1_prev_str)
                            else:
                                w1_params = []
                        else:
                            w1_params.extend(board_params)

                        if w1_params:
                            w1_query = f"""
                                SELECT d.symbol,
                                       COALESCE(s.sector, 'Unassigned') as sector,
                                       COALESCE(s.industry, 'Unassigned') as industry
                                FROM daily_bars d
                                JOIN symbols s ON d.symbol = s.symbol
                                {join_gainers}
                                WHERE d.date = CAST(? AS DATE)
                                  AND (s.asset_type IS NULL OR UPPER(s.asset_type) NOT LIKE '%ETF%')
                                  AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
                                  AND COALESCE(d.rs_rank, 0) >= {int(min_rs)}
                                  {w1_where}
                            """
                            w1_rows = conn.execute(w1_query, w1_params).fetchall()
                            has_w1_velocity = True
                            for w_sym, w_sec, w_ind in w1_rows:
                                w_sec_c = w_sec or "Unassigned"
                                w_ind_c = w_ind or "Unassigned"
                                w1_sec_counts[w_sec_c] += 1
                                w1_ind_counts[(w_ind_c, w_sec_c)] += 1
                                for th_name in sym_to_themes.get((w_sym or "").strip().upper(), []):
                                    w1_theme_counts[th_name] += 1
                    except Exception as vel_err:
                        logger.warning(f"Skipping 5D velocity calculation for board={board_key}: {vel_err}")

                # Build sector_distribution list
                sector_distribution = []
                for sec_name, data in sec_map.items():
                    cnt = data["count"]
                    pct = round(cnt * 100.0 / rs_qualified_count, 1)
                    avg_dist = round(-abs(data["total_dist"] / cnt), 2)
                    avg_days = int(round(data["total_days"] / cnt))
                    avg_rs = round(data["total_rs"] / cnt, 1)
                    avg_ret_1m = round(data["ret_1m_sum"] / data["ret_1m_cnt"], 1) if data["ret_1m_cnt"] > 0 else None
                    total_members, breadth_pct, strength_score = _calc_strength_score(
                        cnt, sec_total_members.get(sec_name, cnt), avg_rs, avg_ret_1m
                    )
                    prev_5d = w1_sec_counts.get(sec_name, 0) if has_w1_velocity else None
                    delta_5d = (cnt - prev_5d) if prev_5d is not None else None

                    # Industries inside sector
                    sub_ind_list = []
                    for ind_name, ind_data in data["industries"].items():
                        icnt = ind_data["count"]
                        sub_ind_list.append({
                            "industry": ind_name,
                            "count": icnt,
                            "pct": round(icnt * 100.0 / cnt, 1),
                            "avg_dist_52w": round(-abs(ind_data["total_dist"] / icnt), 2),
                            "avg_days_at_highs": int(round(ind_data["total_days"] / icnt))
                        })
                    sub_ind_list.sort(key=lambda x: x["count"], reverse=True)

                    sector_distribution.append({
                        "sector": sec_name,
                        "count": cnt,
                        "total_members": total_members,
                        "breadth_pct": breadth_pct,
                        "strength_score": strength_score,
                        "avg_rs": avg_rs,
                        "avg_ret_1m": avg_ret_1m,
                        "pct": pct,
                        "prev_5d_count": prev_5d,
                        "delta_5d": delta_5d,
                        "avg_dist_52w": avg_dist,
                        "avg_days_at_highs": avg_days,
                        "top_industries": sub_ind_list,
                        "top_stocks": data["top_stocks"]
                    })

                sector_distribution.sort(key=lambda x: (-x["strength_score"], -x["count"], x["sector"]))

                # Calculate Top 20 RS Leader Clusters ("Drill Deeper" institutional clustering)
                qualified_rs_stocks = [s for s in all_stocks if s["rs_rank"] >= min_rs]
                top_20_stocks = qualified_rs_stocks[:20]
                top_20_ind_counts = {}
                top_20_theme_counts = {}
                for s in top_20_stocks:
                    ind = s["industry"]
                    top_20_ind_counts[ind] = top_20_ind_counts.get(ind, 0) + 1
                    for th_name in s.get("themes", []):
                        top_20_theme_counts[th_name] = top_20_theme_counts.get(th_name, 0) + 1

                top_cluster_industry = "None"
                top_cluster_count = 0
                top_cluster_stocks = []
                if top_20_ind_counts:
                    sorted_clusters = sorted(top_20_ind_counts.items(), key=lambda x: x[1], reverse=True)
                    if sorted_clusters:
                        top_cluster_industry = sorted_clusters[0][0]
                        top_cluster_count = sorted_clusters[0][1]
                        top_cluster_stocks = [s["symbol"] for s in top_20_stocks if s["industry"] == top_cluster_industry]

                # Build market-wide industry_distribution list
                industry_distribution = []
                for (ind_name, sec_name), data in ind_map.items():
                    cnt = data["count"]
                    pct = round(cnt * 100.0 / rs_qualified_count, 1)
                    avg_dist = round(-abs(data["total_dist"] / cnt), 2)
                    avg_days = int(round(data["total_days"] / cnt))
                    avg_rs = round(data["total_rs"] / cnt, 1)
                    avg_ret_1m = round(data["ret_1m_sum"] / data["ret_1m_cnt"], 1) if data["ret_1m_cnt"] > 0 else None
                    total_members, breadth_pct, strength_score = _calc_strength_score(
                        cnt, ind_total_members.get((ind_name, sec_name), cnt), avg_rs, avg_ret_1m
                    )
                    top_20_cnt = top_20_ind_counts.get(ind_name, 0)
                    prev_5d = w1_ind_counts.get((ind_name, sec_name), 0) if has_w1_velocity else None
                    delta_5d = (cnt - prev_5d) if prev_5d is not None else None

                    industry_distribution.append({
                        "industry": ind_name,
                        "sector": sec_name,
                        "count": cnt,
                        "total_members": total_members,
                        "breadth_pct": breadth_pct,
                        "strength_score": strength_score,
                        "avg_rs": avg_rs,
                        "avg_ret_1m": avg_ret_1m,
                        "pct": pct,
                        "prev_5d_count": prev_5d,
                        "delta_5d": delta_5d,
                        "avg_dist_52w": avg_dist,
                        "avg_days_at_highs": avg_days,
                        "top_20_count": top_20_cnt,
                        "top_stocks": data["top_stocks"]
                    })

                industry_distribution.sort(key=lambda x: (-x["strength_score"], -x["count"], -(x["delta_5d"] or 0), x["industry"]))

                # Build theme_distribution list
                theme_distribution = []
                for th_name, data in theme_map.items():
                    cnt = data["count"]
                    pct = round(cnt * 100.0 / rs_qualified_count, 1)
                    avg_dist = round(-abs(data["total_dist"] / cnt), 2)
                    avg_days = int(round(data["total_days"] / cnt))
                    avg_rs = round(data["total_rs"] / cnt, 1)
                    avg_ret_1m = round(data["ret_1m_sum"] / data["ret_1m_cnt"], 1) if data["ret_1m_cnt"] > 0 else None
                    total_members, breadth_pct, strength_score = _calc_strength_score(
                        cnt, theme_total_members.get(th_name, cnt), avg_rs, avg_ret_1m
                    )
                    top_20_cnt = top_20_theme_counts.get(th_name, 0)
                    prev_5d = w1_theme_counts.get(th_name, 0) if has_w1_velocity else None
                    delta_5d = (cnt - prev_5d) if prev_5d is not None else None

                    theme_distribution.append({
                        "theme": th_name,
                        "description": data["description"],
                        "count": cnt,
                        "total_members": total_members,
                        "breadth_pct": breadth_pct,
                        "strength_score": strength_score,
                        "avg_rs": avg_rs,
                        "avg_ret_1m": avg_ret_1m,
                        "pct": pct,
                        "prev_5d_count": prev_5d,
                        "delta_5d": delta_5d,
                        "avg_dist_52w": avg_dist,
                        "avg_days_at_highs": avg_days,
                        "top_20_count": top_20_cnt,
                        "top_stocks": data["top_stocks"]
                    })

                theme_distribution.sort(key=lambda x: (-x["strength_score"], -x["count"], -(x["delta_5d"] or 0), x["theme"]))

                # Top sector concentration calculations
                top_sector = sector_distribution[0]["sector"] if sector_distribution else "None"
                top_sector_pct = sector_distribution[0]["pct"] if sector_distribution else 0.0
                top_3_pct = sum(s["pct"] for s in sector_distribution[:3]) if sector_distribution else 0.0

                # 4. Filter stocks by user criteria (min_rs, sector, industry, theme)
                # Filter on selected theme, industry, or sector
                target_sector = None
                target_industry = None
                target_theme = None
                filter_unmapped = False
                if theme and theme.strip():
                    t_clean = theme.strip().lower()
                    if t_clean in ("__unmapped__", "unmapped"):
                        filter_unmapped = True
                    else:
                        target_theme = t_clean
                elif industry and industry.strip():
                    target_industry = industry.strip().lower()
                elif sector and sector.strip():
                    target_sector = sector.strip().lower()

                filtered_stocks = [
                    s for s in all_stocks
                    if s["rs_rank"] >= min_rs
                    and (not target_sector or s["sector"].lower() == target_sector)
                    and (not target_industry or s["industry"].lower() == target_industry)
                    and (not filter_unmapped or len(s.get("themes", [])) == 0)
                    and (not target_theme or any(t.lower() == target_theme for t in s.get("themes", [])))
                ]

                # Enrich filtered stocks with cluster indicators
                for s in filtered_stocks:
                    s["top_20_group_count"] = top_20_ind_counts.get(s["industry"], 0)
                    s["is_top_cluster"] = bool(s["industry"] == top_cluster_industry and top_cluster_count >= 2)

                group_qualified_count = len(filtered_stocks)
                group_total_count = group_qualified_count
                if target_theme:
                    group_total_count = sum(
                        cnt for th_n, cnt in theme_total_members.items() if th_n.lower() == target_theme
                    ) or group_qualified_count
                elif target_industry:
                    group_total_count = sum(
                        cnt for (ind_n, _sec_n), cnt in ind_total_members.items() if ind_n.lower() == target_industry
                    ) or group_qualified_count
                elif target_sector:
                    group_total_count = sum(
                        cnt for sec_n, cnt in sec_total_members.items() if sec_n.lower() == target_sector
                    ) or group_qualified_count

                # 4b. When requested, expand a selected Sector/Industry/Theme to ALL active stocks in that group
                # sorted by strength (rs_rank desc, ret_1m desc, change_pct desc), preserving board-qualified flags.
                if include_all_group_stocks and not filter_unmapped and (target_theme or target_industry or target_sector):
                    qualified_by_sym = {s["symbol"]: s for s in filtered_stocks}
                    grp_where = ""
                    grp_params: List[Any] = [actual_date_str]
                    if target_theme:
                        theme_syms = [
                            sym for sym, ths in sym_to_themes.items()
                            if any(t.lower() == target_theme for t in ths)
                        ]
                        if theme_syms:
                            placeholders = ", ".join(["?"] * len(theme_syms))
                            grp_where = f"AND UPPER(d.symbol) IN ({placeholders})"
                            grp_params.extend(theme_syms)
                        else:
                            grp_where = "AND 1 = 0"
                    elif target_industry:
                        grp_where = "AND LOWER(COALESCE(s.industry, 'Unassigned')) = ?"
                        grp_params.append(target_industry)
                    elif target_sector:
                        grp_where = "AND LOWER(COALESCE(s.sector, 'Unassigned')) = ?"
                        grp_params.append(target_sector)

                    grp_query = f"""
                    WITH group_universe AS (
                        SELECT
                            d.symbol,
                            s.name,
                            COALESCE(s.sector, 'Unassigned') as sector,
                            COALESCE(s.industry, 'Unassigned') as industry,
                            s.exchange,
                            d.close,
                            d.volume,
                            d.vol_50d_ma,
                            COALESCE(d.rel_vol_50d, 0.0) as rvol,
                            d.rs_rank,
                            d.rs_score,
                            d.dist_from_52w_high,
                            d.high_52w,
                            COALESCE(d.ema_10, te.ema_10) as ema_10,
                            COALESCE(d.ema_20, te.ema_20) as ema_20,
                            COALESCE(d.ema_50, te.ema_50, d.sma_50) as ema_50,
                            COALESCE(d.atr_20d, 3.0) as atr_20d,
                            COALESCE(d.adr_20d, 0.0) as adr_20d,
                            COALESCE(d.dollar_vol_50d_ma, d.close * d.vol_50d_ma, 0.0) as dollar_vol_50d_ma,
                            ROUND((d.close - COALESCE(d.ema_10, te.ema_10)) / NULLIF(d.close * (COALESCE(d.atr_20d, 3.0) / 100.0), 0), 2) as ext_atr_10ema,
                            ROUND((d.close - COALESCE(d.ema_20, te.ema_20)) / NULLIF(d.close * (COALESCE(d.atr_20d, 3.0) / 100.0), 0), 2) as ext_atr_20ema,
                            ROUND(d.ret_1m, 2) as ret_1m,
                            ROUND(d.ret_3m, 2) as ret_3m,
                            ROUND(d.ret_6m, 2) as ret_6m,
                            ROUND(d.ret_1y, 2) as ret_1y,
                            COALESCE(d.gap_pct, 0.0) as gap_pct
                        FROM daily_bars d
                        JOIN symbols s ON d.symbol = s.symbol
                        LEFT JOIN temp_emas te ON d.symbol = te.symbol
                        WHERE d.date = CAST(? AS DATE)
                          AND (s.asset_type IS NULL OR UPPER(s.asset_type) NOT LIKE '%ETF%')
                          AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
                          {grp_where}
                    ),
                    prev_closes AS (
                        SELECT b.symbol, b.close as prev_close
                        FROM daily_bars b
                        JOIN group_universe g ON b.symbol = g.symbol
                        WHERE b.date = CAST(? AS DATE)
                    ),
                    w1_closes AS (
                        SELECT b.symbol, b.close as w1_close
                        FROM daily_bars b
                        JOIN group_universe g ON b.symbol = g.symbol
                        WHERE b.date = CAST(? AS DATE)
                    ),
                    ytd_closes AS (
                        SELECT b.symbol, b.close as ytd_base_close
                        FROM daily_bars b
                        JOIN group_universe g ON b.symbol = g.symbol
                        WHERE b.date = (SELECT MAX(date) FROM daily_bars WHERE date < date_trunc('year', CAST(? AS DATE)))
                    ),
                    ranked_history AS (
                        SELECT
                            b.symbol,
                            b.dist_from_52w_high <= 10.0 as is_near_high,
                            ROW_NUMBER() OVER (PARTITION BY b.symbol ORDER BY b.date DESC) as rn
                        FROM daily_bars b
                        JOIN group_universe g ON b.symbol = g.symbol
                        WHERE b.date <= CAST(? AS DATE)
                    ),
                    first_break AS (
                        SELECT symbol, MIN(rn) - 1 as days_at_highs
                        FROM ranked_history
                        WHERE NOT is_near_high
                        GROUP BY symbol
                    )
                    SELECT
                        g.symbol,
                        g.name,
                        g.sector,
                        g.industry,
                        g.exchange,
                        g.close,
                        p.prev_close,
                        ROUND((g.close - p.prev_close) / NULLIF(p.prev_close, 0) * 100, 2) as change_pct,
                        g.volume,
                        g.vol_50d_ma,
                        g.rvol,
                        g.rs_rank,
                        g.rs_score,
                        g.dist_from_52w_high,
                        g.high_52w,
                        g.ema_10,
                        g.ema_20,
                        g.ema_50,
                        g.atr_20d,
                        g.ext_atr_10ema,
                        g.ext_atr_20ema,
                        COALESCE(fb.days_at_highs, 252) as days_at_highs,
                        g.ret_1m,
                        g.ret_3m,
                        g.ret_6m,
                        ROUND((g.close - y.ytd_base_close) / NULLIF(y.ytd_base_close, 0) * 100, 2) as ret_ytd,
                        ROUND((g.close - w1.w1_close) / NULLIF(w1.w1_close, 0) * 100, 2) as ret_1w,
                        g.gap_pct,
                        g.ret_1y,
                        g.adr_20d,
                        g.dollar_vol_50d_ma
                    FROM group_universe g
                    LEFT JOIN prev_closes p ON g.symbol = p.symbol
                    LEFT JOIN w1_closes w1 ON g.symbol = w1.symbol
                    LEFT JOIN ytd_closes y ON g.symbol = y.symbol
                    LEFT JOIN first_break fb ON g.symbol = fb.symbol
                    ORDER BY COALESCE(g.rs_rank, -1) DESC, COALESCE(g.ret_1m, -9999) DESC, COALESCE(change_pct, -9999) DESC
                    """
                    grp_params.extend([prev_date_str, w1_date_str, actual_date_str, actual_date_str])
                    grp_rows = conn.execute(grp_query, grp_params).fetchall()

                    expanded_stocks = []
                    for gr in grp_rows:
                        gsym = gr[0]
                        if gsym in qualified_by_sym:
                            expanded_stocks.append(qualified_by_sym[gsym])
                            continue
                        g_close = round(float(gr[5]), 2) if gr[5] is not None else 0.0
                        g_prev = round(float(gr[6]), 2) if gr[6] is not None else None
                        g_chg = round(float(gr[7]), 2) if gr[7] is not None else 0.0
                        g_rvol = round(float(gr[10]), 2) if gr[10] is not None else 0.0
                        g_rs = int(gr[11]) if gr[11] is not None else 0
                        g_ext10 = round(float(gr[19]), 2) if gr[19] is not None else 0.0
                        g_days = int(gr[21]) if gr[21] is not None else 0
                        g_ind = gr[3] or "Unassigned"
                        g_themes = sym_to_themes.get((gsym or "").strip().upper(), [])

                        if 30 <= g_days <= 120:
                            g_status_days = "sweet_spot"
                        elif g_days < 30:
                            g_status_days = "fresh"
                        else:
                            g_status_days = "extended"

                        if g_ext10 <= 2.0:
                            g_status_atr = "healthy"
                        elif g_ext10 <= 3.0:
                            g_status_atr = "normal"
                        else:
                            g_status_atr = "overextended"

                        g_status_rvol = "expanding" if g_rvol >= 1.2 else "normal"

                        expanded_stocks.append({
                            "symbol": gsym,
                            "name": gr[1] or gsym,
                            "sector": gr[2] or "Unassigned",
                            "industry": g_ind,
                            "exchange": gr[4] or "",
                            "close": g_close,
                            "prev_close": g_prev,
                            "change_pct": g_chg,
                            "volume": int(gr[8]) if gr[8] is not None else 0,
                            "vol_50d_ma": round(float(gr[9]), 0) if gr[9] is not None else 0,
                            "rvol": g_rvol,
                            "rs_rank": g_rs,
                            "rs_score": round(float(gr[12]), 1) if gr[12] is not None else 0.0,
                            "dist_from_52w_high": round(float(gr[13]), 2) if gr[13] is not None else 0.0,
                            "high_52w": round(float(gr[14]), 2) if gr[14] is not None else 0.0,
                            "ema_10": round(float(gr[15]), 2) if gr[15] is not None else None,
                            "ema_20": round(float(gr[16]), 2) if gr[16] is not None else None,
                            "ema_50": round(float(gr[17]), 2) if gr[17] is not None else None,
                            "atr_20d": round(float(gr[18]), 2) if gr[18] is not None else 0.0,
                            "adr_20d": round(float(gr[29]), 2) if gr[29] is not None else None,
                            "dollar_vol_50d_ma": round(float(gr[30]), 0) if gr[30] is not None else None,
                            "ext_atr_10ema": g_ext10,
                            "ext_atr_20ema": round(float(gr[20]), 2) if gr[20] is not None else 0.0,
                            "days_at_highs": g_days,
                            "ret_1w": round(float(gr[26]), 2) if gr[26] is not None else None,
                            "ret_1m": round(float(gr[22]), 2) if gr[22] is not None else None,
                            "ret_3m": round(float(gr[23]), 2) if gr[23] is not None else None,
                            "ret_6m": round(float(gr[24]), 2) if gr[24] is not None else None,
                            "ret_1y": round(float(gr[28]), 2) if gr[28] is not None else None,
                            "ret_ytd": round(float(gr[25]), 2) if gr[25] is not None else None,
                            "gap_pct": round(float(gr[27]), 2) if gr[27] is not None else 0.0,
                            "rs_line": None,
                            "is_rs_52w_high": False,
                            "is_rs_blue_dot": False,
                            "is_rs_ath": False,
                            "status_days": g_status_days,
                            "status_atr": g_status_atr,
                            "status_rvol": g_status_rvol,
                            "themes": g_themes,
                            "theme": g_themes[0] if g_themes else None,
                            "is_board_qualified": False,
                            "top_20_group_count": top_20_ind_counts.get(g_ind, 0),
                            "is_top_cluster": bool(g_ind == top_cluster_industry and top_cluster_count >= 2)
                        })

                    expanded_stocks.sort(
                        key=lambda s: (
                            s.get("rs_rank") if s.get("rs_rank") is not None else -1,
                            s.get("ret_1m") if s.get("ret_1m") is not None else -9999.0,
                            s.get("change_pct") if s.get("change_pct") is not None else -9999.0,
                        ),
                        reverse=True,
                    )
                    filtered_stocks = expanded_stocks
                    group_total_count = len(expanded_stocks)

                # 5. Summary metrics on filtered stocks
                days_list = [s["days_at_highs"] for s in filtered_stocks]
                median_days = int(sorted(days_list)[len(days_list) // 2]) if days_list else 0
                sweet_spot_count = sum(1 for s in filtered_stocks if s["status_days"] == "sweet_spot")
                healthy_atr_count = sum(1 for s in filtered_stocks if s["status_atr"] == "healthy")
                expanding_vol_count = sum(1 for s in filtered_stocks if s["status_rvol"] == "expanding")
                rs_90_count = sum(1 for s in filtered_stocks if s.get("rs_rank", 0) >= 90)
                blue_dot_count = sum(1 for s in filtered_stocks if s.get("is_rs_blue_dot"))
                ath_rs_count = sum(1 for s in filtered_stocks if s.get("is_rs_ath"))

                board_description = meta["desc_template"].format(count=len(filtered_stocks), date=actual_date_str)

                summary = {
                    "board": board_key,
                    "board_title": board_title,
                    "board_description": board_description,
                    "total_candidates": len(filtered_stocks),
                    "total_universe_qualified": rs_qualified_count,
                    "group_qualified_count": group_qualified_count,
                    "group_total_count": group_total_count,
                    "include_all_group_stocks": bool(include_all_group_stocks),
                    "total_sectors": len(sector_distribution),
                    "total_industries": len(industry_distribution),
                    "total_themes": len(theme_distribution),
                    "unmapped_count": unmapped_count,
                    "top_cluster_industry": top_cluster_industry,
                    "top_cluster_count": top_cluster_count,
                    "top_cluster_stocks": top_cluster_stocks,
                    "date": actual_date_str,
                    "top_sector": top_sector,
                    "top_sector_pct": top_sector_pct,
                    "top_3_sectors_pct": round(top_3_pct, 1),
                    "median_days_at_highs": median_days,
                    "sweet_spot_count": sweet_spot_count,
                    "healthy_atr_count": healthy_atr_count,
                    "expanding_vol_count": expanding_vol_count,
                    "rs_90_count": rs_90_count,
                    "blue_dot_count": blue_dot_count,
                    "ath_rs_count": ath_rs_count
                }

                return {
                    "date": actual_date_str,
                    "board": board_key,
                    "board_title": board_title,
                    "board_description": board_description,
                    "summary": summary,
                    "sector_distribution": sector_distribution,
                    "industry_distribution": industry_distribution,
                    "theme_distribution": theme_distribution,
                    "stocks": filtered_stocks
                }

        except Exception as e:
            logger.error(f"Error in LeaderboardService.get_leaderboard: {e}", exc_info=True)
            raise e
