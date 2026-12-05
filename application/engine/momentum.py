import duckdb
from typing import List, Dict, Any, Optional
from application.engine.setups import (
    detect_vcp,
    detect_episodic_pivot,
    detect_power_play,
    detect_breakout,
    detect_low_cheat,
)

class MomentumEngine:
    def __init__(self, db_path: str):
        from application.database import check_database_safety
        check_database_safety(db_path)
        self.db_path = db_path

    def get_connection(self):
        from application.database import check_database_safety
        check_database_safety(self.db_path)
        import time
        max_retries = 35
        for attempt in range(max_retries):
            try:
                return duckdb.connect(self.db_path)
            except Exception as e:
                err_msg = str(e).lower()
                is_lock = any(k in err_msg for k in ["lock", "different configuration", "conflict", "held in", "temporarily unavailable", "resource temporarily unavailable"])
                if is_lock and attempt < max_retries - 1:
                    time.sleep(0.1 + attempt * 0.05)
                else:
                    raise

    def detect_vcp(self, highs: List[float], lows: List[float], dates: List[Any], closes: List[float] = None, window: int = 3) -> dict:
        return detect_vcp(highs, lows, dates, closes=closes, window=window)

    def detect_episodic_pivot(self, opens: List[float], highs: List[float], lows: List[float], closes: List[float], volumes: List[float], dates: List[Any]) -> dict:
        return detect_episodic_pivot(opens, highs, lows, closes, volumes, dates)

    def detect_power_play(self, highs: List[float], lows: List[float], closes: List[float], dates: List[Any], min_runup_pct: float = 100.0, max_drawdown_pct: float = 25.0) -> dict:
        return detect_power_play(highs, lows, closes, dates, min_runup_pct=min_runup_pct, max_drawdown_pct=max_drawdown_pct)

    def detect_breakout(
        self,
        highs: List[float],
        lows: List[float],
        closes: List[float],
        dates: List[Any],
        ema_10_val: float = None,
        ema_20_val: float = None,
        enable_runup: bool = True,
        min_runup_pct: float = 30.0,
        enable_days: bool = True,
        min_consolidation_days: int = 8,
        max_consolidation_days: int = 45,
        enable_ema_surfing: bool = False,
        **kwargs
    ) -> dict:
        return detect_breakout(
            highs,
            lows,
            closes,
            dates,
            ema_10_val=ema_10_val,
            ema_20_val=ema_20_val,
            enable_runup=enable_runup,
            min_runup_pct=min_runup_pct,
            enable_days=enable_days,
            min_consolidation_days=min_consolidation_days,
            max_consolidation_days=max_consolidation_days,
            enable_ema_surfing=enable_ema_surfing,
            **kwargs
        )

    def detect_low_cheat(
        self,
        opens: List[float],
        highs: List[float],
        lows: List[float],
        closes: List[float],
        volumes: List[float],
        dates: List[Any],
        vol_50d_ma: float = None,
        sma_50: float = None,
        sma_150: float = None,
        sma_200: float = None,
        ipo_days: int = None,
        enforce_stage2: bool = True,
        **kwargs
    ) -> dict:
        return detect_low_cheat(
            opens,
            highs,
            lows,
            closes,
            volumes,
            dates,
            vol_50d_ma=vol_50d_ma,
            sma_50=sma_50,
            sma_150=sma_150,
            sma_200=sma_200,
            ipo_days=ipo_days,
            enforce_stage2=enforce_stage2,
            **kwargs
        )


    def calculate_and_store_momentum_metrics(self) -> None:
        """
        Executes vectorized SQL calculations in DuckDB to:
        1. Calculate 50-day average volume, SMAs (50, 150, 200) and ATR% historically for all dates.
        2. Calculate weighted Momentum Scores & Percentile RS Ranks historically (using PARTITION BY date).
        3. Store these historical metrics directly in daily_bars.
        4. For the latest date candidates, calculate VCP, EP, and Parabolic metrics in python, and store.
        """
        query_update_historical = """
            WITH price_lags_raw AS (
                SELECT
                    db.rowid as r_id,
                    db.symbol,
                    db.date,
                    db.open,
                    db.close,
                    db.high,
                    db.low,
                    db.volume,
                    LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as prev_close,
                    ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date) as row_idx
                FROM daily_bars db
            ),
            price_lags_base AS (
                SELECT 
                    r_id,
                    symbol,
                    date,
                    open,
                    close,
                    high,
                    low,
                    volume,
                    row_idx,
                    prev_close,
                    AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) as sma_7,
                    AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 64 PRECEDING AND CURRENT ROW) as sma_65,
                    AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) as sma_50,
                    AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 149 PRECEDING AND CURRENT ROW) as sma_150,
                    AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) as sma_200,
                    MAX(high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) as high_52w,
                    ARG_MAX(row_idx, {'high': high, 'idx': row_idx}) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) as peak_52w_row_idx,
                    MAX(volume) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) as vol_52w_high,
                    ARG_MAX(row_idx, {'volume': volume, 'idx': row_idx}) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) as peak_52w_vol_row_idx,
                    MIN(low) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 251 PRECEDING AND CURRENT ROW) as low_52w,
                    MAX(high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as peak_high_3d,
                    MIN(low) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as lowest_low_3d,
                    MAX(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as peak_close_3d,
                    MIN(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) as lowest_close_3d,
                    AVG(volume) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) as vol_20d_ma,
                    AVG(volume) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) as vol_50d_ma,
                    AVG(close * volume) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) as dollar_vol_50d_ma,
                    GREATEST(
                        high - low,
                        COALESCE(ABS(high - prev_close), 0),
                        COALESCE(ABS(low - prev_close), 0)
                    ) as tr,
                    LAG(close, 20) OVER (PARTITION BY symbol ORDER BY date) as close_20d,
                    LAG(close, 21) OVER (PARTITION BY symbol ORDER BY date) as close_1m,
                    LAG(close, 63) OVER (PARTITION BY symbol ORDER BY date) as close_3m,
                    LAG(close, 126) OVER (PARTITION BY symbol ORDER BY date) as close_6m,
                    LAG(close, 189) OVER (PARTITION BY symbol ORDER BY date) as close_9m,
                    LAG(close, 252) OVER (PARTITION BY symbol ORDER BY date) as close_12m,
                    FIRST_VALUE(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as first_close
                FROM price_lags_raw
            ),
            price_lags_derived AS (
                SELECT
                    r_id,
                    symbol,
                    date,
                    close,
                    vol_20d_ma,
                    vol_50d_ma,
                    dollar_vol_50d_ma,
                    AVG((high / NULLIF(low, 0) - 1.0) * 100.0) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) as adr_20d,
                    AVG(tr) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) / NULLIF(close, 0) * 100 as atr_20d,
                    ROUND((close - close_20d) / NULLIF(SUM(COALESCE(ABS(close - prev_close), 0)) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW), 0), 4) as er_20d,
                    sma_50,
                    sma_150,
                    sma_200,
                    LAG(sma_150, 20) OVER (PARTITION BY symbol ORDER BY date) as sma_150_20d_ago,
                    LAG(sma_200, 20) OVER (PARTITION BY symbol ORDER BY date) as sma_200_20d_ago,
                    LAG(sma_200, 80) OVER (PARTITION BY symbol ORDER BY date) as sma_200_80d_ago,
                    LAG(sma_200, 100) OVER (PARTITION BY symbol ORDER BY date) as sma_200_100d_ago,
                    ROUND(sma_7 / NULLIF(sma_65, 0), 4) as ti_65,
                    high_52w,
                    (row_idx - peak_52w_row_idx) as days_since_52w_high,
                    vol_52w_high,
                    (row_idx - peak_52w_vol_row_idx) as days_since_52w_high_vol,
                    low_52w,
                    (high_52w - close) / NULLIF(high_52w, 0) * 100 as dist_from_52w_high,
                    (close - low_52w) / NULLIF(low_52w, 0) * 100 as dist_from_52w_low,
                    ROUND((peak_high_3d - lowest_low_3d) / NULLIF(close, 0) * 100.0, 2) as pivot_spread_pct,
                    ROUND((peak_close_3d - lowest_close_3d) / NULLIF(close, 0) * 100.0, 2) as pivot_close_clustering_pct,
                    ROUND(volume / NULLIF(vol_50d_ma, 0), 2) as pivot_vol_ratio,
                    (close - COALESCE(close_1m, first_close, close)) / NULLIF(COALESCE(close_1m, first_close, close), 0) * 100.0 as ret_1m,
                    (close - COALESCE(close_3m, first_close, close)) / NULLIF(COALESCE(close_3m, first_close, close), 0) * 100.0 as ret_3m,
                    (close - COALESCE(close_6m, first_close, close)) / NULLIF(COALESCE(close_6m, first_close, close), 0) * 100.0 as ret_6m,
                    (close - COALESCE(close_9m, first_close, close)) / NULLIF(COALESCE(close_9m, first_close, close), 0) * 100.0 as ret_9m,
                    (close - COALESCE(close_12m, first_close, close)) / NULLIF(COALESCE(close_12m, first_close, close), 0) * 100.0 as ret_1y,
                    ROUND((open - prev_close) / NULLIF(prev_close, 0) * 100.0, 2) as gap_pct,
                    ROUND(volume / NULLIF(vol_50d_ma, 0), 2) as rel_vol_50d
                FROM price_lags_base
            ),
            stage2_islands AS (
                SELECT
                    *,
                    (sma_50 IS NOT NULL AND sma_150 IS NOT NULL AND sma_200 IS NOT NULL 
                     AND sma_50 > sma_150 AND sma_150 > sma_200) as is_stage2_stack,
                    SUM(CASE WHEN NOT (sma_50 IS NOT NULL AND sma_150 IS NOT NULL AND sma_200 IS NOT NULL 
                                        AND sma_50 > sma_150 AND sma_150 > sma_200) 
                             THEN 1 ELSE 0 END) 
                        OVER (PARTITION BY symbol ORDER BY date) as s2_grp
                FROM price_lags_derived
            ),
            stage2_streaks AS (
                SELECT
                    *,
                    CASE 
                        WHEN is_stage2_stack THEN 
                            ROW_NUMBER() OVER (PARTITION BY symbol, s2_grp ORDER BY date)
                        ELSE 0 
                    END as stage2_days,
                    CASE
                        WHEN COALESCE(sma_200, sma_150) IS NOT NULL 
                         AND close > COALESCE(sma_200, sma_150)
                         AND (sma_150 IS NULL OR close >= sma_150)
                         AND (sma_50 IS NULL OR close >= sma_50)
                         AND (sma_50 IS NULL OR sma_150 IS NULL OR sma_50 >= sma_150)
                         AND (sma_200_20d_ago IS NULL OR (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 > 0.0)
                         AND COALESCE(dist_from_52w_high, 0) <= 25.0
                        THEN 2

                        WHEN COALESCE(sma_200, sma_150) IS NOT NULL 
                         AND close < COALESCE(sma_200, sma_150)
                         AND (sma_150 IS NULL OR close < sma_150)
                         AND (sma_50 IS NULL OR close < sma_50)
                         AND (sma_50 IS NULL OR sma_150 IS NULL OR sma_50 < sma_150)
                         AND (sma_200_20d_ago IS NULL OR (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 < -0.2)
                        THEN 4

                        WHEN (COALESCE(dist_from_52w_high, 50.0) <= 20.0 OR COALESCE(ret_6m, 0) > 30.0)
                         AND (close < sma_50 OR (sma_200_20d_ago IS NOT NULL AND (sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0 <= 0.5))
                         AND close >= COALESCE(sma_200, sma_150) * 0.90
                        THEN 3

                        WHEN (COALESCE(dist_from_52w_high, 0) > 20.0 OR COALESCE(dist_from_52w_low, 100.0) <= 35.0)
                         AND (sma_200_20d_ago IS NOT NULL AND ABS((sma_200 - sma_200_20d_ago) / NULLIF(sma_200_20d_ago, 0) * 100.0) <= 1.5)
                         AND close >= COALESCE(sma_200, sma_150) * 0.85
                        THEN 1

                        WHEN close >= COALESCE(sma_200, sma_150) THEN 2
                        ELSE 4
                    END as weinstein_stage
                FROM stage2_islands
            ),
            weighted_scores AS (
                SELECT
                    r_id,
                    date,
                    vol_20d_ma,
                    vol_50d_ma,
                    dollar_vol_50d_ma,
                    adr_20d,
                    er_20d,
                    atr_20d,
                    sma_50,
                    sma_150,
                    sma_200,
                    sma_200_20d_ago,
                    sma_200_80d_ago,
                    sma_200_100d_ago,
                    stage2_days,
                    weinstein_stage,
                    ti_65,
                    high_52w,
                    days_since_52w_high,
                    vol_52w_high,
                    days_since_52w_high_vol,
                    low_52w,
                    dist_from_52w_high,
                    dist_from_52w_low,
                    pivot_spread_pct,
                    pivot_close_clustering_pct,
                    pivot_vol_ratio,
                    ret_1m,
                    ret_3m,
                    ret_6m,
                    ret_1y,
                    gap_pct,
                    rel_vol_50d,
                    (COALESCE(ret_3m, 0) * 0.4) + 
                    (COALESCE(ret_6m, 0) * 0.2) + 
                    (COALESCE(ret_9m, 0) * 0.2) + 
                    (COALESCE(ret_1y, 0) * 0.2) as rs_score
                FROM stage2_streaks
            ),
            percentile_ranks AS (
                SELECT
                    r_id,
                    vol_20d_ma,
                    vol_50d_ma,
                    dollar_vol_50d_ma,
                    adr_20d,
                    er_20d,
                    atr_20d,
                    sma_50,
                    sma_150,
                    sma_200,
                    sma_200_20d_ago,
                    sma_200_80d_ago,
                    sma_200_100d_ago,
                    stage2_days,
                    weinstein_stage,
                    ti_65,
                    high_52w,
                    days_since_52w_high,
                    vol_52w_high,
                    days_since_52w_high_vol,
                    low_52w,
                    dist_from_52w_high,
                    dist_from_52w_low,
                    pivot_spread_pct,
                    pivot_close_clustering_pct,
                    pivot_vol_ratio,
                    ret_1m,
                    ret_3m,
                    ret_6m,
                    ret_1y,
                    gap_pct,
                    rel_vol_50d,
                    rs_score,
                    CAST(PERCENT_RANK() OVER (PARTITION BY date ORDER BY rs_score) * 100 AS INTEGER) as rs_rank
                FROM weighted_scores
            )
            UPDATE daily_bars
            SET
                sma_50 = src.sma_50,
                sma_150 = src.sma_150,
                sma_200 = src.sma_200,
                sma_200_20d_ago = src.sma_200_20d_ago,
                sma_200_80d_ago = src.sma_200_80d_ago,
                sma_200_100d_ago = src.sma_200_100d_ago,
                stage2_days = src.stage2_days,
                weinstein_stage = src.weinstein_stage,
                ti_65 = src.ti_65,
                high_52w = src.high_52w,
                days_since_52w_high = src.days_since_52w_high,
                is_52w_high = (src.days_since_52w_high = 0),
                vol_52w_high = src.vol_52w_high,
                is_52w_high_vol = (src.days_since_52w_high_vol = 0),
                low_52w = src.low_52w,
                dist_from_52w_high = src.dist_from_52w_high,
                dist_from_52w_low = src.dist_from_52w_low,
                surge_off_low_pct = src.dist_from_52w_low,
                pivot_spread_pct = src.pivot_spread_pct,
                pivot_close_clustering_pct = src.pivot_close_clustering_pct,
                pivot_vol_ratio = src.pivot_vol_ratio,
                vol_20d_ma = src.vol_20d_ma,
                vol_50d_ma = src.vol_50d_ma,
                dollar_vol_50d_ma = src.dollar_vol_50d_ma,
                adr_20d = src.adr_20d,
                er_20d = src.er_20d,
                atr_20d = src.atr_20d,
                ret_1m = src.ret_1m,
                ret_3m = src.ret_3m,
                ret_6m = src.ret_6m,
                ret_1y = src.ret_1y,
                gap_pct = src.gap_pct,
                rel_vol_50d = src.rel_vol_50d,
                rs_score = src.rs_score,
                rs_rank = src.rs_rank
            FROM percentile_ranks src
            WHERE daily_bars.rowid = src.r_id;
        """

        query_latest_metrics = """
            WITH latest_date_const AS (
                SELECT MAX(date) as val FROM daily_bars
            ),
            price_lags_raw AS (
                SELECT
                    db.*,
                    s.ipo_date,
                    LAG(db.close, 1) OVER (PARTITION BY db.symbol ORDER BY db.date) as prev_close,
                    ROW_NUMBER() OVER (PARTITION BY db.symbol ORDER BY db.date) as row_idx
                FROM daily_bars db
                LEFT JOIN symbols s ON db.symbol = s.symbol
            ),
            price_lags_base AS (
                SELECT 
                    symbol,
                    date,
                    close,
                    high,
                    low,
                    volume,
                    row_idx,
                    vol_50d_ma,
                    dollar_vol_50d_ma,
                    sma_50,
                    sma_150,
                    sma_200,
                    rs_score,
                    rs_rank,
                    adr_20d,
                    er_20d,
                    atr_20d,
                    ret_1m,
                    ret_3m,
                    ret_6m,
                    ret_1y,
                    gap_pct,
                    rel_vol_50d,
                    -- Rolling 30-day peak high and its date and row index
                    MAX(high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as running_peak_30d,
                    ARG_MAX(date, high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as peak_date_30d,
                    ARG_MAX(row_idx, high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as peak_row_idx_30d,
                    -- Daily run-up % from lowest low in prior 40 days
                    (high - MIN(low) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 39 PRECEDING AND CURRENT ROW)) / 
                    NULLIF(MIN(low) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 39 PRECEDING AND CURRENT ROW), 0) * 100 as daily_runup_pct,
                    (row_idx - ARG_MIN(row_idx, low) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 39 PRECEDING AND CURRENT ROW)) as daily_runup_days,
                    -- IPO base metrics calculations
                    COALESCE(
                        DATEDIFF('day', CAST(ipo_date AS DATE), date),
                        DATEDIFF('day', MIN(date) OVER (PARTITION BY symbol), date)
                    ) as ipo_days_count,
                    -- Running peak high and its date for IPO base depth
                    MAX(high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as running_peak_all_time,
                    ARG_MAX(date, high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) as ath_date
                FROM price_lags_raw
            ),
            price_lags_with_pp_runup AS (
                SELECT *,
                    -- Power play run up %: the runup on the peak high day of the last 30 days
                    ARG_MAX(daily_runup_pct, high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as pp_runup_pct,
                    ARG_MAX(daily_runup_days, high) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 29 PRECEDING AND CURRENT ROW) as pp_runup_days
                FROM price_lags_base
            ),
            latest_candidates AS (
                SELECT * FROM price_lags_with_pp_runup
                WHERE date = (SELECT val FROM latest_date_const)
            ),
            price_lags_derived AS (
                SELECT
                    symbol,
                    date,
                    close,
                    volume,
                    vol_50d_ma,
                    dollar_vol_50d_ma,
                    adr_20d,
                    er_20d,
                    atr_20d,
                    ret_1m,
                    ret_3m,
                    ret_6m,
                    ret_1y,
                    gap_pct,
                    rel_vol_50d,
                    sma_50,
                    sma_150,
                    sma_200,
                    rs_score,
                    rs_rank,
                    pp_runup_pct,
                    pp_runup_days,
                    -- Power play drawdown %: correction from 30-day peak high to lowest close on or after peak date
                    (running_peak_30d - (SELECT MIN(d.close) FROM daily_bars d WHERE d.symbol = lc.symbol AND d.date >= lc.peak_date_30d AND d.date <= lc.date)) / NULLIF(running_peak_30d, 0) * 100 as pp_drawdown_pct,
                    -- Power play trading days since 30-day peak high
                    (row_idx - peak_row_idx_30d) as pp_days_since_peak,
                    -- IPO base fields
                    ipo_days_count,
                    running_peak_all_time as ipo_all_time_high,
                    (running_peak_all_time - close) / NULLIF(running_peak_all_time, 0) * 100 as ipo_drawdown_from_high,
                    -- IPO base depth: correction from all-time high to lowest low on or after ATH date
                    (running_peak_all_time - (SELECT MIN(d.low) FROM daily_bars d WHERE d.symbol = lc.symbol AND d.date >= lc.ath_date AND d.date <= lc.date)) / NULLIF(running_peak_all_time, 0) * 100 as ipo_base_depth
                FROM latest_candidates lc
            )
            SELECT symbol, date, close, vol_50d_ma, dollar_vol_50d_ma, rs_score, rs_rank, atr_20d, pp_runup_pct, pp_drawdown_pct, pp_days_since_peak, sma_50, sma_150, sma_200, ipo_days_count, ipo_all_time_high, ipo_drawdown_from_high, ipo_base_depth, ret_1m, gap_pct, rel_vol_50d, pp_runup_days
            FROM price_lags_derived;
        """
        
        with self.get_connection() as conn:
            conn.execute("ALTER TABLE daily_bars ADD COLUMN IF NOT EXISTS vol_20d_ma DOUBLE;")
            # 1. Run historical metric update for all dates
            print("Calculating and updating historical SMAs and RS metrics...")
            conn.execute(query_update_historical)
            
            # 2. Execute VCP and Power Play evaluations on latest date candidates
            print("Running VCP and drawdown updates on the latest date's candidates...")
            results = conn.execute(query_latest_metrics).fetchall()
            
            # 3. Update the daily_bars table with calculated VCP/PowerPlay/IPO/Qullamaggie values for matched date
            if results:
                # 3.1 Fetch historical bars for VCP, EP, EMA, and Parabolic analysis (last 260 bars per symbol)
                history_rows = conn.execute("""
                    WITH ranked_bars AS (
                        SELECT symbol, date, open, high, low, close, volume,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                        FROM daily_bars
                    )
                    SELECT symbol, date, open, high, low, close, volume 
                    FROM ranked_bars
                    WHERE rn <= 260
                    ORDER BY symbol, date ASC
                """).fetchall()
                
                from collections import defaultdict
                import pandas as pd

                symbol_history = defaultdict(list)
                for sym, dt, op, high, low, close, vol in history_rows:
                    symbol_history[sym].append((op, high, low, close, vol, dt))
                    
                # Evaluate setups for each candidate row in results
                results_with_setups = []
                for row in results:
                    symbol = row[0]
                    history = symbol_history.get(symbol, [])
                    v_res = {"vcp_is_setup": False, "vcp_troughs": None, "vcp_depths": None}
                    ep_res = {"ep_is_setup": False, "ep_gap_pct": None, "ep_rel_vol": None}
                    lc_res = {"low_cheat_is_setup": False, "low_cheat_pivot_price": None, "low_cheat_stop_loss": None, "low_cheat_risk_pct": None, "low_cheat_base_depth": None}
                    
                    ema_10_val = None
                    ema_20_val = None
                    ema_50_val = None
                    dist_ema10_pct = None
                    dist_ema20_pct = None
                    dist_ema50_pct = None

                    if len(history) >= 20:
                        opens = [h[0] for h in history]
                        highs = [h[1] for h in history]
                        lows = [h[2] for h in history]
                        closes = [h[3] for h in history]
                        volumes = [h[4] for h in history]
                        dates = [h[5] for h in history]

                        # Calculate EMA 10, EMA 20 & EMA 50
                        closes_series = pd.Series(closes)
                        ema_10_series = closes_series.ewm(span=10, adjust=False).mean()
                        ema_20_series = closes_series.ewm(span=20, adjust=False).mean()
                        ema_50_series = closes_series.ewm(span=50, adjust=False).mean()
                        
                        ema_10_val = round(float(ema_10_series.iloc[-1]), 2)
                        ema_20_val = round(float(ema_20_series.iloc[-1]), 2)
                        ema_50_val = round(float(ema_50_series.iloc[-1]), 2) if len(history) >= 50 else None
                        if ema_10_val > 0:
                            dist_ema10_pct = round(((closes[-1] - ema_10_val) / ema_10_val) * 100.0, 2)
                        if ema_20_val > 0:
                            dist_ema20_pct = round(((closes[-1] - ema_20_val) / ema_20_val) * 100.0, 2)
                        if ema_50_val and ema_50_val > 0:
                            dist_ema50_pct = round(((closes[-1] - ema_50_val) / ema_50_val) * 100.0, 2)

                        v_detected = self.detect_vcp(highs, lows, dates, closes=closes, window=3)
                        if v_detected:
                            v_res = v_detected
                        ep_detected = self.detect_episodic_pivot(opens, highs, lows, closes, volumes, dates)
                        if ep_detected:
                            ep_res = ep_detected
                        pp_detected = self.detect_power_play(highs, lows, closes, dates)
                        breakout_detected = self.detect_breakout(highs, lows, closes, dates, ema_10_val=ema_10_val, ema_20_val=ema_20_val)
                        lc_detected = self.detect_low_cheat(
                            opens, highs, lows, closes, volumes, dates,
                            vol_50d_ma=row[3],
                            sma_50=row[11],
                            sma_150=row[12],
                            sma_200=row[13],
                            ipo_days=row[14],
                            enforce_stage2=True
                        )
                        if lc_detected and lc_detected.get("low_cheat_is_setup"):
                            lc_res = {
                                "low_cheat_is_setup": True,
                                "low_cheat_pivot_price": lc_detected.get("low_cheat_pivot_price"),
                                "low_cheat_stop_loss": lc_detected.get("low_cheat_stop_loss"),
                                "low_cheat_risk_pct": lc_detected.get("low_cheat_risk_pct"),
                                "low_cheat_base_depth": lc_detected.get("base_depth_pct"),
                            }
                            
                    results_with_setups.append(list(row) + [
                        v_res["vcp_is_setup"], v_res["vcp_troughs"], v_res["vcp_depths"],
                        ema_10_val, ema_20_val, ema_50_val, dist_ema10_pct, dist_ema20_pct, dist_ema50_pct,
                        ep_res["ep_is_setup"], ep_res["ep_gap_pct"], ep_res["ep_rel_vol"],
                        lc_res["low_cheat_is_setup"], lc_res["low_cheat_pivot_price"], lc_res["low_cheat_stop_loss"], lc_res["low_cheat_risk_pct"], lc_res["low_cheat_base_depth"]
                    ])

                # Store in a temporary table to execute bulk update
                temp_df = pd.DataFrame(results_with_setups, columns=[
                    "symbol", "date", "close", "vol_50d_ma", "dollar_vol_50d_ma", "rs_score", "rs_rank", 
                    "atr_20d", "pp_runup_pct", "pp_drawdown_pct", "pp_days_since_peak", "sma_50", "sma_150", "sma_200",
                    "ipo_days_count", "ipo_all_time_high", "ipo_drawdown_from_high", "ipo_base_depth", "ret_1m", "gap_pct", "rel_vol_50d",
                    "pp_runup_days",
                    "vcp_is_setup", "vcp_troughs", "vcp_depths",
                    "ema_10", "ema_20", "ema_50", "dist_ema10_pct", "dist_ema20_pct", "dist_ema50_pct",
                    "ep_is_setup", "ep_gap_pct", "ep_rel_vol",
                    "low_cheat_is_setup", "low_cheat_pivot_price", "low_cheat_stop_loss", "low_cheat_risk_pct", "low_cheat_base_depth"
                ])
                conn.execute("CREATE OR REPLACE TEMP TABLE temp_updates AS SELECT * FROM temp_df")
                
                # Execute merge
                conn.execute("""
                    UPDATE daily_bars
                    SET 
                        pp_runup_pct = src.pp_runup_pct,
                        pp_drawdown_pct = src.pp_drawdown_pct,
                        pp_days_since_peak = src.pp_days_since_peak,
                        pp_runup_days = src.pp_runup_days,
                        vcp_is_setup = src.vcp_is_setup,
                        vcp_troughs = src.vcp_troughs,
                        vcp_depths = src.vcp_depths,
                        ipo_days_count = src.ipo_days_count,
                        ipo_all_time_high = src.ipo_all_time_high,
                        ipo_drawdown_from_high = src.ipo_drawdown_from_high,
                        ipo_base_depth = src.ipo_base_depth,
                        ema_10 = src.ema_10,
                        ema_20 = src.ema_20,
                        ema_50 = src.ema_50,
                        dist_ema10_pct = src.dist_ema10_pct,
                        dist_ema20_pct = src.dist_ema20_pct,
                        dist_ema50_pct = src.dist_ema50_pct,
                        ep_is_setup = src.ep_is_setup,
                        ep_gap_pct = src.ep_gap_pct,
                        ep_rel_vol = src.ep_rel_vol,
                        low_cheat_is_setup = src.low_cheat_is_setup,
                        low_cheat_pivot_price = src.low_cheat_pivot_price,
                        low_cheat_stop_loss = src.low_cheat_stop_loss,
                        low_cheat_risk_pct = src.low_cheat_risk_pct,
                        low_cheat_base_depth = src.low_cheat_base_depth
                    FROM temp_updates src
                    WHERE daily_bars.symbol = src.symbol AND daily_bars.date = src.date
                """)
                conn.execute("DROP TABLE temp_updates")

                # Update normalized_rs for latest date
                try:
                    conn.execute("""
                        WITH latest_date_const AS (
                            SELECT MAX(date) as val FROM daily_bars
                        ),
                        spy_bars AS (
                            SELECT date, close as spy_close 
                            FROM daily_bars 
                            WHERE symbol = 'SPY'
                        ),
                        stock_bars AS (
                            SELECT d.symbol, d.date, d.close, s.spy_close,
                                   (d.close / NULLIF(s.spy_close, 0)) * 100.0 as rs_line,
                                   ROW_NUMBER() OVER (PARTITION BY d.symbol ORDER BY d.date DESC) as rn
                            FROM daily_bars d
                            JOIN spy_bars s ON d.date = s.date
                        ),
                        rs_win AS (
                            SELECT symbol, rs_line, rn,
                                   MIN(rs_line) OVER (PARTITION BY symbol) as min_rs,
                                   MAX(rs_line) OVER (PARTITION BY symbol) as max_rs
                            FROM stock_bars
                            WHERE rn <= 252
                        ),
                        latest_rs AS (
                            SELECT symbol,
                                   ROUND(GREATEST(-1.0, LEAST(1.0, ((rs_line - min_rs) / NULLIF(max_rs - min_rs, 0)) * 2.0 - 1.0)), 2) as normalized_rs
                            FROM rs_win
                            WHERE rn = 1
                        )
                        UPDATE daily_bars
                        SET normalized_rs = src.normalized_rs
                        FROM latest_rs src
                        WHERE daily_bars.symbol = src.symbol
                          AND daily_bars.date = (SELECT val FROM latest_date_const);
                    """)
                except Exception as e:
                    logger.warning(f"Error computing normalized_rs in momentum engine: {e}")

    def get_momentum_candidates(self, min_price: float = 5.00, min_vol_sma: int = 100000, min_dollar_vol: float = 10000000.0, min_rank: int = 70) -> List[Dict[str, Any]]:
        """
        Retrieves candidates passing price, volume, dollar volume, and momentum rank thresholds from daily_bars
        for the latest date in the database.
        """
        query = """
            WITH latest_date_const AS (
                SELECT MAX(date) as val FROM daily_bars
            )
            SELECT 
                db.symbol, db.date, db.close, db.vol_50d_ma, COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) as dollar_vol_50d_ma,
                db.rs_score, db.rs_rank, db.atr_20d, db.pp_runup_pct, db.pp_drawdown_pct, 
                db.sma_50, db.sma_150, db.sma_200, db.vcp_is_setup, db.vcp_troughs, db.vcp_depths, 
                db.ipo_days_count, db.ipo_all_time_high, db.ipo_drawdown_from_high, db.ipo_base_depth,
                db.pp_runup_days
            FROM daily_bars db
            LEFT JOIN symbols s ON db.symbol = s.symbol
            WHERE db.date = (SELECT val FROM latest_date_const)
              AND (s.asset_type IS NULL OR (UPPER(s.asset_type) != 'ETF' AND UPPER(s.asset_type) NOT LIKE '%ETF%'))
              AND (s.industry IS NULL OR UPPER(s.industry) NOT LIKE '%ETF%')
              AND db.close >= ?
              AND db.vol_50d_ma >= ?
              AND COALESCE(db.dollar_vol_50d_ma, db.close * db.vol_50d_ma) >= ?
              AND db.rs_rank >= ?
            ORDER BY db.rs_rank DESC;
        """
        
        candidates = []
        with self.get_connection() as conn:
            res = conn.execute(query, [min_price, min_vol_sma, min_dollar_vol, min_rank]).fetchall()
            for row in res:
                candidates.append({
                    "symbol": row[0],
                    "date": row[1].strftime("%Y-%m-%d") if row[1] else None,
                    "close": row[2],
                    "vol_50d_ma": row[3],
                    "dollar_vol_50d_ma": row[4],
                    "rs_score": row[5],
                    "rs_rank": row[6],
                    "atr_20d": row[7],
                    "pp_runup_pct": row[8],
                    "pp_drawdown_pct": row[9],
                    "sma_50": row[10],
                    "sma_150": row[11],
                    "sma_200": row[12],
                    "vcp_is_setup": bool(row[13]) if row[13] is not None else False,
                    "vcp_troughs": row[14],
                    "vcp_depths": row[15],
                    "ipo_days_count": row[16],
                    "ipo_all_time_high": row[17],
                    "ipo_drawdown_from_high": row[18],
                    "ipo_base_depth": row[19],
                    "pp_runup_days": row[20]
                })
        return candidates

    def update_intraday_metrics(
        self,
        target_date: str = None,
        symbols: Optional[List[str]] = None,
        conn=None
    ) -> int:
        """
        Ultra-fast (<0.05s) intraday momentum and Episodic Pivot calculation targeting
        strictly the latest session date (and optionally a subset of symbols such as watchlist stocks).
        Reuses previous day's rolling indicators and computes live gap_pct, rel_vol_50d,
        EMAs, 52w high/low distances, returns, and ep_is_setup.
        Returns the count of candidates with ep_is_setup = true.
        """
        sym_filter_b = ""
        sym_filter_curr = ""
        if symbols:
            clean_syms = [s.strip().upper().replace("'", "''") for s in symbols if s and s.strip()]
            if clean_syms:
                syms_sql = ", ".join(f"'{s}'" for s in clean_syms)
                sym_filter_b = f" AND b.symbol IN ({syms_sql})"
                sym_filter_curr = f" AND curr.symbol IN ({syms_sql})"

        update_query = f"""
            WITH target AS (
                SELECT COALESCE(CAST(? AS DATE), MAX(date)) AS t_date FROM daily_bars
            ),
            prior_bars AS (
                SELECT
                    b.symbol,
                    b.close AS prev_close,
                    b.volume AS bar_vol,
                    b.vol_50d_ma,
                    b.dollar_vol_50d_ma,
                    b.sma_50,
                    b.sma_150,
                    b.sma_200,
                    b.sma_200_20d_ago,
                    b.sma_200_80d_ago,
                    b.sma_200_100d_ago,
                    b.stage2_days,
                    b.weinstein_stage,
                    b.ti_65,
                    b.er_20d,
                    b.atr_20d,
                    b.adr_20d,
                    b.high_52w,
                    b.days_since_52w_high,
                    b.vol_52w_high,
                    b.low_52w,
                    b.rs_rank,
                    b.rs_score,
                    b.normalized_rs,
                    b.ret_1m,
                    b.ret_3m,
                    b.ret_6m,
                    b.ret_1y,
                    b.ema_10,
                    b.ema_20,
                    b.ema_50,
                    b.pp_runup_pct,
                    b.pp_drawdown_pct,
                    b.pp_days_since_peak,
                    b.pp_runup_days,
                    b.vcp_is_setup,
                    b.vcp_troughs,
                    b.vcp_depths,
                    b.low_cheat_is_setup,
                    b.low_cheat_pivot_price,
                    b.low_cheat_stop_loss,
                    b.low_cheat_risk_pct,
                    b.low_cheat_base_depth,
                    b.ipo_days_count,
                    b.ipo_all_time_high,
                    b.ipo_drawdown_from_high,
                    b.ipo_base_depth,
                    b.pivot_spread_pct,
                    b.pivot_close_clustering_pct,
                    ROW_NUMBER() OVER (PARTITION BY b.symbol ORDER BY b.date DESC) AS rn
                FROM daily_bars b, target t
                WHERE b.date < t.t_date{sym_filter_b}
            ),
            latest_prior AS (
                SELECT * FROM prior_bars WHERE rn = 1
            ),
            prior_vol_20d AS (
                SELECT symbol, AVG(bar_vol) AS vol_20d_ma
                FROM prior_bars
                WHERE rn <= 20
                GROUP BY symbol
            ),
            calculated AS (
                SELECT
                    curr.rowid AS r_id,
                    p.prev_close,
                    pv20.vol_20d_ma,
                    p.vol_50d_ma,
                    COALESCE(p.dollar_vol_50d_ma, curr.close * p.vol_50d_ma) AS dollar_vol_50d_ma,
                    p.sma_50,
                    p.sma_150,
                    p.sma_200,
                    p.sma_200_20d_ago,
                    p.sma_200_80d_ago,
                    p.sma_200_100d_ago,
                    p.stage2_days,
                    p.weinstein_stage,
                    p.ti_65,
                    p.er_20d,
                    p.atr_20d,
                    p.adr_20d,
                    GREATEST(COALESCE(p.high_52w, curr.high), curr.high) AS high_52w,
                    CASE 
                        WHEN curr.high >= COALESCE(p.high_52w, curr.high) THEN 0 
                        ELSE COALESCE(p.days_since_52w_high, 0) + 1 
                    END AS days_since_52w_high,
                    (curr.high >= COALESCE(p.high_52w, curr.high)) AS is_52w_high,
                    GREATEST(COALESCE(p.vol_52w_high, curr.volume), curr.volume) AS vol_52w_high,
                    (curr.volume >= COALESCE(p.vol_52w_high, curr.volume)) AS is_52w_high_vol,
                    LEAST(COALESCE(p.low_52w, curr.low), curr.low) AS low_52w,
                    ROUND(((GREATEST(COALESCE(p.high_52w, curr.high), curr.high) - curr.close) / NULLIF(GREATEST(COALESCE(p.high_52w, curr.high), curr.high), 0)) * 100.0, 2) AS dist_from_52w_high,
                    ROUND(((curr.close - LEAST(COALESCE(p.low_52w, curr.low), curr.low)) / NULLIF(LEAST(COALESCE(p.low_52w, curr.low), curr.low), 0)) * 100.0, 2) AS dist_from_52w_low,
                    ROUND(((curr.open - p.prev_close) / NULLIF(p.prev_close, 0)) * 100, 2) AS gap_pct,
                    ROUND(curr.volume / NULLIF(p.vol_50d_ma, 0), 2) AS rel_vol_50d,
                    p.rs_rank,
                    p.rs_score,
                    p.normalized_rs,
                    CASE WHEN p.ret_1m IS NOT NULL AND p.prev_close > 0 THEN ROUND(((1.0 + p.ret_1m / 100.0) * (curr.close / p.prev_close) - 1.0) * 100.0, 2) ELSE p.ret_1m END AS ret_1m,
                    CASE WHEN p.ret_3m IS NOT NULL AND p.prev_close > 0 THEN ROUND(((1.0 + p.ret_3m / 100.0) * (curr.close / p.prev_close) - 1.0) * 100.0, 2) ELSE p.ret_3m END AS ret_3m,
                    CASE WHEN p.ret_6m IS NOT NULL AND p.prev_close > 0 THEN ROUND(((1.0 + p.ret_6m / 100.0) * (curr.close / p.prev_close) - 1.0) * 100.0, 2) ELSE p.ret_6m END AS ret_6m,
                    CASE WHEN p.ret_1y IS NOT NULL AND p.prev_close > 0 THEN ROUND(((1.0 + p.ret_1y / 100.0) * (curr.close / p.prev_close) - 1.0) * 100.0, 2) ELSE p.ret_1y END AS ret_1y,
                    CASE WHEN p.ema_10 IS NOT NULL THEN ROUND(curr.close * (2.0 / 11.0) + p.ema_10 * (9.0 / 11.0), 2) ELSE curr.close END AS ema_10,
                    CASE WHEN p.ema_20 IS NOT NULL THEN ROUND(curr.close * (2.0 / 21.0) + p.ema_20 * (19.0 / 21.0), 2) ELSE curr.close END AS ema_20,
                    CASE WHEN p.ema_50 IS NOT NULL THEN ROUND(curr.close * (2.0 / 51.0) + p.ema_50 * (49.0 / 51.0), 2) ELSE p.sma_50 END AS ema_50,
                    p.pp_runup_pct,
                    p.pp_drawdown_pct,
                    p.pp_days_since_peak,
                    p.pp_runup_days,
                    p.vcp_is_setup,
                    p.vcp_troughs,
                    p.vcp_depths,
                    p.low_cheat_is_setup,
                    p.low_cheat_pivot_price,
                    p.low_cheat_stop_loss,
                    p.low_cheat_risk_pct,
                    p.low_cheat_base_depth,
                    p.ipo_days_count,
                    p.ipo_all_time_high,
                    p.ipo_drawdown_from_high,
                    p.ipo_base_depth,
                    p.pivot_spread_pct,
                    p.pivot_close_clustering_pct,
                    ROUND(curr.volume / NULLIF(p.vol_50d_ma, 0), 2) AS pivot_vol_ratio,
                    CASE 
                        WHEN ((curr.open - p.prev_close) / NULLIF(p.prev_close, 0)) * 100 >= 8.0 
                        THEN true 
                        ELSE false 
                    END AS ep_is_setup,
                    ROUND(((curr.open - p.prev_close) / NULLIF(p.prev_close, 0)) * 100, 2) AS ep_gap_pct,
                    ROUND(curr.volume / NULLIF(p.vol_50d_ma, 0), 2) AS ep_rel_vol
                FROM daily_bars curr
                JOIN target t ON curr.date = t.t_date
                LEFT JOIN latest_prior p ON curr.symbol = p.symbol
                LEFT JOIN prior_vol_20d pv20 ON curr.symbol = pv20.symbol
                WHERE 1=1{sym_filter_curr}
            )
            UPDATE daily_bars
            SET
                vol_20d_ma = c.vol_20d_ma,
                vol_50d_ma = c.vol_50d_ma,
                dollar_vol_50d_ma = c.dollar_vol_50d_ma,
                sma_50 = c.sma_50,
                sma_150 = c.sma_150,
                sma_200 = c.sma_200,
                sma_200_20d_ago = c.sma_200_20d_ago,
                sma_200_80d_ago = c.sma_200_80d_ago,
                sma_200_100d_ago = c.sma_200_100d_ago,
                stage2_days = c.stage2_days,
                weinstein_stage = c.weinstein_stage,
                ti_65 = c.ti_65,
                er_20d = c.er_20d,
                atr_20d = c.atr_20d,
                adr_20d = c.adr_20d,
                high_52w = c.high_52w,
                days_since_52w_high = c.days_since_52w_high,
                is_52w_high = c.is_52w_high,
                vol_52w_high = c.vol_52w_high,
                is_52w_high_vol = c.is_52w_high_vol,
                low_52w = c.low_52w,
                dist_from_52w_high = c.dist_from_52w_high,
                dist_from_52w_low = c.dist_from_52w_low,
                surge_off_low_pct = c.dist_from_52w_low,
                gap_pct = c.gap_pct,
                rel_vol_50d = c.rel_vol_50d,
                rs_rank = c.rs_rank,
                rs_score = c.rs_score,
                normalized_rs = c.normalized_rs,
                ret_1m = c.ret_1m,
                ret_3m = c.ret_3m,
                ret_6m = c.ret_6m,
                ret_1y = c.ret_1y,
                ema_10 = c.ema_10,
                ema_20 = c.ema_20,
                ema_50 = c.ema_50,
                dist_ema10_pct = CASE WHEN c.ema_10 > 0 THEN ROUND(((daily_bars.close - c.ema_10) / c.ema_10) * 100.0, 2) ELSE NULL END,
                dist_ema20_pct = CASE WHEN c.ema_20 > 0 THEN ROUND(((daily_bars.close - c.ema_20) / c.ema_20) * 100.0, 2) ELSE NULL END,
                dist_ema50_pct = CASE WHEN c.ema_50 > 0 THEN ROUND(((daily_bars.close - c.ema_50) / c.ema_50) * 100.0, 2) ELSE NULL END,
                pp_runup_pct = c.pp_runup_pct,
                pp_drawdown_pct = c.pp_drawdown_pct,
                pp_days_since_peak = c.pp_days_since_peak,
                pp_runup_days = c.pp_runup_days,
                vcp_is_setup = c.vcp_is_setup,
                vcp_troughs = c.vcp_troughs,
                vcp_depths = c.vcp_depths,
                low_cheat_is_setup = c.low_cheat_is_setup,
                low_cheat_pivot_price = c.low_cheat_pivot_price,
                low_cheat_stop_loss = c.low_cheat_stop_loss,
                low_cheat_risk_pct = c.low_cheat_risk_pct,
                low_cheat_base_depth = c.low_cheat_base_depth,
                ipo_days_count = c.ipo_days_count,
                ipo_all_time_high = c.ipo_all_time_high,
                ipo_drawdown_from_high = c.ipo_drawdown_from_high,
                ipo_base_depth = c.ipo_base_depth,
                pivot_spread_pct = c.pivot_spread_pct,
                pivot_close_clustering_pct = c.pivot_close_clustering_pct,
                pivot_vol_ratio = c.pivot_vol_ratio,
                ep_is_setup = c.ep_is_setup,
                ep_gap_pct = c.ep_gap_pct,
                ep_rel_vol = c.ep_rel_vol
            FROM calculated c
            WHERE daily_bars.rowid = c.r_id;
        """
        count_query = """
            SELECT count(*) 
            FROM daily_bars 
            WHERE date = (SELECT COALESCE(CAST(? AS DATE), MAX(date)) FROM daily_bars)
              AND ep_is_setup = true;
        """
        if conn is not None:
            conn.execute("ALTER TABLE daily_bars ADD COLUMN IF NOT EXISTS vol_20d_ma DOUBLE;")
            conn.execute("ALTER TABLE daily_bars ADD COLUMN IF NOT EXISTS ret_1y DOUBLE;")
            conn.execute(update_query, [target_date])
            res = conn.execute(count_query, [target_date]).fetchone()
            return res[0] if res else 0
        with self.get_connection() as db_conn:
            db_conn.execute("ALTER TABLE daily_bars ADD COLUMN IF NOT EXISTS vol_20d_ma DOUBLE;")
            db_conn.execute("ALTER TABLE daily_bars ADD COLUMN IF NOT EXISTS ret_1y DOUBLE;")
            db_conn.execute(update_query, [target_date])
            res = db_conn.execute(count_query, [target_date]).fetchone()
            return res[0] if res else 0

