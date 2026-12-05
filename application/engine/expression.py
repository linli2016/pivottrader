import ast
import datetime
import re
from typing import Dict, Any, List, Set, Tuple, Optional
from zoneinfo import ZoneInfo


def get_current_et_date_str(as_of: Optional[datetime.datetime] = None) -> str:
    """Returns the current date in America/New_York as YYYY-MM-DD."""
    if as_of is not None:
        now_et = as_of if as_of.tzinfo else as_of.replace(tzinfo=ZoneInfo("America/New_York"))
        now_et = now_et.astimezone(ZoneInfo("America/New_York"))
    else:
        now_et = datetime.datetime.now(ZoneInfo("America/New_York"))
    return now_et.date().strftime("%Y-%m-%d")


def get_intraday_elapsed_minutes(
    as_of: Optional[datetime.datetime] = None,
    target_date: Optional[str] = None
) -> Optional[float]:
    """
    Returns elapsed minutes in [0.0, 390.0) during regular US market hours (09:30–16:00 ET)
    when target_date matches today's active US trading session; otherwise returns None.
    """
    if as_of is not None:
        now_et = as_of if as_of.tzinfo else as_of.replace(tzinfo=ZoneInfo("America/New_York"))
        now_et = now_et.astimezone(ZoneInfo("America/New_York"))
    else:
        now_et = datetime.datetime.now(ZoneInfo("America/New_York"))

    today_dt = now_et.date()
    today_str = today_dt.strftime("%Y-%m-%d")

    if target_date is not None and str(target_date)[:10] != today_str:
        return None

    if today_dt.weekday() in (5, 6):
        return None

    try:
        from application.providers.yfinance_prov import is_us_market_holiday
        if is_us_market_holiday(today_dt):
            return None
    except Exception:
        pass

    cur_time = now_et.time()
    if cur_time < datetime.time(9, 30) or cur_time >= datetime.time(16, 0):
        return None

    elapsed_min = (now_et.hour - 9) * 60 + (now_et.minute - 30) + (now_et.second / 60.0)
    return max(0.0, min(390.0, elapsed_min))


def get_intraday_volume_fraction(
    as_of: Optional[datetime.datetime] = None,
    target_date: Optional[str] = None
) -> float:
    """
    Computes the expected cumulative fraction of daily volume elapsed during regular
    US market hours (09:30 to 16:00 ET = 390 minutes) using a realistic U-shaped
    intraday volume curve:
      intensity w(x) = 1 + a * (2x - 1)^2  with a = 1.5 (open/close rate = 2.5x midday rate)
      cumulative F(x) = (x + 0.25 * ((2x - 1)^3 + 1)) / 1.5
    Outside regular trading hours, on weekends/holidays, or when target_date is a
    completed historical date, returns 1.0.
    """
    elapsed_min = get_intraday_elapsed_minutes(as_of=as_of, target_date=target_date)
    if elapsed_min is None:
        return 1.0

    x = max(0.0, min(1.0, elapsed_min / 390.0))
    frac = (x + 0.25 * ((2.0 * x - 1.0) ** 3 + 1.0)) / 1.5
    return round(max(0.03, min(1.0, frac)), 4)


class ExpressionError(Exception):
    """Raised when scan expression syntax or variable validation fails."""
    pass


# Variable catalog with metadata (label, category, description, sql mapping)
# table_alias: 'b' for daily_bars, 'f' for quarterly_fundamentals
VARIABLE_CATALOG: Dict[str, Dict[str, Any]] = {
    # ---------------- Bar Prices & Volume ----------------
    "C": {
        "sql": "b.close",
        "type": "numeric",
        "label": "Close",
        "category": "price",
        "description": "Current bar closing price"
    },
    "CLOSE": {
        "sql": "b.close",
        "type": "numeric",
        "label": "Close",
        "category": "price",
        "description": "Current bar closing price"
    },
    "O": {
        "sql": "b.open",
        "type": "numeric",
        "label": "Open",
        "category": "price",
        "description": "Current bar opening price"
    },
    "OPEN": {
        "sql": "b.open",
        "type": "numeric",
        "label": "Open",
        "category": "price",
        "description": "Current bar opening price"
    },
    "H": {
        "sql": "b.high",
        "type": "numeric",
        "label": "High",
        "category": "price",
        "description": "Current bar intraday high price"
    },
    "HIGH": {
        "sql": "b.high",
        "type": "numeric",
        "label": "High",
        "category": "price",
        "description": "Current bar intraday high price"
    },
    "L": {
        "sql": "b.low",
        "type": "numeric",
        "label": "Low",
        "category": "price",
        "description": "Current bar intraday low price"
    },
    "LOW": {
        "sql": "b.low",
        "type": "numeric",
        "label": "Low",
        "category": "price",
        "description": "Current bar intraday low price"
    },
    "CLOSE_RANGE": {
        "sql": "((b.close - b.low) / NULLIF(b.high - b.low, 0))",
        "type": "numeric",
        "label": "Close Range Position",
        "category": "price",
        "description": "Intraday position of Close within candle range (0.0 to 1.0, e.g. >= 0.75 for top quartile)"
    },
    "RANGE_POS": {
        "sql": "((b.close - b.low) / NULLIF(b.high - b.low, 0))",
        "type": "numeric",
        "label": "Close Range Position",
        "category": "price",
        "description": "Intraday position of Close within candle range (0.0 to 1.0)"
    },
    "V": {
        "sql": "b.volume",
        "type": "numeric",
        "label": "Volume",
        "category": "volume",
        "description": "Current bar share volume"
    },
    "VOL": {
        "sql": "b.volume",
        "type": "numeric",
        "label": "Volume",
        "category": "volume",
        "description": "Current bar share volume"
    },
    "VOLUME": {
        "sql": "b.volume",
        "type": "numeric",
        "label": "Volume",
        "category": "volume",
        "description": "Current bar share volume"
    },

    # ---------------- Historical Bar Lags ----------------
    "C1": {
        "sql": "b.lag_c1",
        "type": "numeric",
        "is_lag": True,
        "label": "Close 1d Ago",
        "category": "price",
        "description": "Closing price 1 bar ago (yesterday)"
    },
    "C2": {
        "sql": "b.lag_c2",
        "type": "numeric",
        "is_lag": True,
        "label": "Close 2d Ago",
        "category": "price",
        "description": "Closing price 2 bars ago"
    },
    "O1": {
        "sql": "b.lag_o1",
        "type": "numeric",
        "is_lag": True,
        "label": "Open 1d Ago",
        "category": "price",
        "description": "Opening price 1 bar ago"
    },
    "H1": {
        "sql": "b.lag_h1",
        "type": "numeric",
        "is_lag": True,
        "label": "High 1d Ago",
        "category": "price",
        "description": "High price 1 bar ago"
    },
    "L1": {
        "sql": "b.lag_l1",
        "type": "numeric",
        "is_lag": True,
        "label": "Low 1d Ago",
        "category": "price",
        "description": "Low price 1 bar ago"
    },
    "C3": {
        "sql": "b.lag_c3",
        "type": "numeric",
        "is_lag": True,
        "label": "Close 3d Ago",
        "category": "price",
        "description": "Closing price 3 bars ago"
    },
    "C4": {
        "sql": "b.lag_c4",
        "type": "numeric",
        "is_lag": True,
        "label": "Close 4d Ago",
        "category": "price",
        "description": "Closing price 4 bars ago"
    },
    "C5": {
        "sql": "b.lag_c5",
        "type": "numeric",
        "is_lag": True,
        "label": "Close 5d Ago",
        "category": "price",
        "description": "Closing price 5 bars ago"
    },
    "V1": {
        "sql": "b.lag_v1",
        "type": "numeric",
        "is_lag": True,
        "label": "Volume 1d Ago",
        "category": "volume",
        "description": "Share volume 1 bar ago"
    },

    # ---------------- Moving Averages ----------------
    "AVGC10": {
        "sql": "b.sma_10",
        "type": "numeric",
        "is_lag": True,
        "label": "10 SMA (Close)",
        "category": "averages",
        "description": "10-day simple moving average of close"
    },
    "SMA10": {
        "sql": "b.sma_10",
        "type": "numeric",
        "is_lag": True,
        "label": "10 SMA",
        "category": "averages",
        "description": "10-day simple moving average"
    },
    "SMA_10": {
        "sql": "b.sma_10",
        "type": "numeric",
        "is_lag": True,
        "label": "10 SMA",
        "category": "averages",
        "description": "10-day simple moving average"
    },
    "AVGC20": {
        "sql": "b.sma_20",
        "type": "numeric",
        "is_lag": True,
        "label": "20 SMA (Close)",
        "category": "averages",
        "description": "20-day simple moving average of close"
    },
    "SMA20": {
        "sql": "b.sma_20",
        "type": "numeric",
        "is_lag": True,
        "label": "20 SMA",
        "category": "averages",
        "description": "20-day simple moving average"
    },
    "SMA_20": {
        "sql": "b.sma_20",
        "type": "numeric",
        "is_lag": True,
        "label": "20 SMA",
        "category": "averages",
        "description": "20-day simple moving average"
    },
    "XAVGC5": {
        "sql": "b.ema_5",
        "type": "numeric",
        "is_lag": True,
        "label": "5 EMA",
        "category": "averages",
        "description": "5-day exponential moving average"
    },
    "EMA5": {
        "sql": "b.ema_5",
        "type": "numeric",
        "is_lag": True,
        "label": "5 EMA",
        "category": "averages",
        "description": "5-day exponential moving average"
    },
    "EMA_5": {
        "sql": "b.ema_5",
        "type": "numeric",
        "is_lag": True,
        "label": "5 EMA",
        "category": "averages",
        "description": "5-day exponential moving average"
    },
    "DIST_EMA5": {
        "sql": "((b.close - b.ema_5) / NULLIF(b.ema_5, 0) * 100.0)",
        "type": "numeric",
        "is_lag": True,
        "label": "Dist 5 EMA %",
        "category": "averages",
        "description": "Percentage distance of Close from 5 EMA"
    },
    "AVGC50": {
        "sql": "b.sma_50",
        "type": "numeric",
        "label": "50 SMA (Close)",
        "category": "averages",
        "description": "50-day simple moving average of close"
    },
    "SMA50": {
        "sql": "b.sma_50",
        "type": "numeric",
        "label": "50 SMA",
        "category": "averages",
        "description": "50-day simple moving average"
    },
    "SMA_50": {
        "sql": "b.sma_50",
        "type": "numeric",
        "label": "50 SMA",
        "category": "averages",
        "description": "50-day simple moving average"
    },
    "AVGC150": {
        "sql": "b.sma_150",
        "type": "numeric",
        "label": "150 SMA",
        "category": "averages",
        "description": "150-day simple moving average"
    },
    "SMA150": {
        "sql": "b.sma_150",
        "type": "numeric",
        "label": "150 SMA",
        "category": "averages",
        "description": "150-day simple moving average"
    },
    "SMA_150": {
        "sql": "b.sma_150",
        "type": "numeric",
        "label": "150 SMA",
        "category": "averages",
        "description": "150-day simple moving average"
    },
    "AVGC200": {
        "sql": "b.sma_200",
        "type": "numeric",
        "label": "200 SMA",
        "category": "averages",
        "description": "200-day simple moving average"
    },
    "SMA200": {
        "sql": "b.sma_200",
        "type": "numeric",
        "label": "200 SMA",
        "category": "averages",
        "description": "200-day simple moving average"
    },
    "SMA_200": {
        "sql": "b.sma_200",
        "type": "numeric",
        "label": "200 SMA",
        "category": "averages",
        "description": "200-day simple moving average"
    },
    "SMA_200_20D_AGO": {
        "sql": "b.sma_200_20d_ago",
        "type": "numeric",
        "label": "200 SMA 20d Ago",
        "category": "averages",
        "description": "200-day simple moving average 20 trading days ago"
    },
    "SMA200_20D": {
        "sql": "b.sma_200_20d_ago",
        "type": "numeric",
        "label": "200 SMA 20d Ago",
        "category": "averages",
        "description": "200-day simple moving average 20 trading days ago"
    },
    "SMA_200_80D_AGO": {
        "sql": "b.sma_200_80d_ago",
        "type": "numeric",
        "label": "200 SMA 80d Ago",
        "category": "averages",
        "description": "200-day simple moving average 80 trading days (~4 months) ago"
    },
    "SMA200_80D": {
        "sql": "b.sma_200_80d_ago",
        "type": "numeric",
        "label": "200 SMA 80d Ago",
        "category": "averages",
        "description": "200-day simple moving average 80 trading days (~4 months) ago"
    },
    "SMA_200_100D_AGO": {
        "sql": "b.sma_200_100d_ago",
        "type": "numeric",
        "label": "200 SMA 100d Ago",
        "category": "averages",
        "description": "200-day simple moving average 100 trading days (~5 months) ago"
    },
    "SMA200_100D": {
        "sql": "b.sma_200_100d_ago",
        "type": "numeric",
        "label": "200 SMA 100d Ago",
        "category": "averages",
        "description": "200-day simple moving average 100 trading days (~5 months) ago"
    },
    "XAVGC10": {
        "sql": "b.ema_10",
        "type": "numeric",
        "label": "10 EMA",
        "category": "averages",
        "description": "10-day exponential moving average"
    },
    "EMA10": {
        "sql": "b.ema_10",
        "type": "numeric",
        "label": "10 EMA",
        "category": "averages",
        "description": "10-day exponential moving average"
    },
    "EMA_10": {
        "sql": "b.ema_10",
        "type": "numeric",
        "label": "10 EMA",
        "category": "averages",
        "description": "10-day exponential moving average"
    },
    "XAVGC20": {
        "sql": "b.ema_20",
        "type": "numeric",
        "label": "20 EMA",
        "category": "averages",
        "description": "20-day exponential moving average"
    },
    "EMA20": {
        "sql": "b.ema_20",
        "type": "numeric",
        "label": "20 EMA",
        "category": "averages",
        "description": "20-day exponential moving average"
    },
    "EMA_20": {
        "sql": "b.ema_20",
        "type": "numeric",
        "label": "20 EMA",
        "category": "averages",
        "description": "20-day exponential moving average"
    },
    "XAVGC50": {
        "sql": "b.ema_50",
        "type": "numeric",
        "label": "50 EMA",
        "category": "averages",
        "description": "50-day exponential moving average"
    },
    "EMA50": {
        "sql": "b.ema_50",
        "type": "numeric",
        "label": "50 EMA",
        "category": "averages",
        "description": "50-day exponential moving average"
    },
    "EMA_50": {
        "sql": "b.ema_50",
        "type": "numeric",
        "label": "50 EMA",
        "category": "averages",
        "description": "50-day exponential moving average"
    },
    "AVGV20": {
        "sql": "COALESCE(b.vol_20d_ma, b.vol_50d_ma)",
        "type": "numeric",
        "label": "20d Vol MA (Prior)",
        "category": "volume",
        "description": "Prior 20-day simple moving average of completed daily volume (Dan Zanger baseline)"
    },
    "VOL_20D_MA": {
        "sql": "COALESCE(b.vol_20d_ma, b.vol_50d_ma)",
        "type": "numeric",
        "label": "20d Vol MA (Prior)",
        "category": "volume",
        "description": "Prior 20-day simple moving average of completed daily volume"
    },
    "VOL_MA20": {
        "sql": "COALESCE(b.vol_20d_ma, b.vol_50d_ma)",
        "type": "numeric",
        "label": "20d Vol MA (Prior)",
        "category": "volume",
        "description": "Prior 20-day simple moving average of completed daily volume"
    },
    "AVGV50": {
        "sql": "b.vol_50d_ma",
        "type": "numeric",
        "label": "50d Vol MA",
        "category": "volume",
        "description": "50-day simple moving average of volume"
    },
    "VOL_50D_MA": {
        "sql": "b.vol_50d_ma",
        "type": "numeric",
        "label": "50d Vol MA",
        "category": "volume",
        "description": "50-day simple moving average of volume"
    },
    "DOLLAR_VOL": {
        "sql": "COALESCE(b.dollar_vol_50d_ma, b.close * b.vol_50d_ma)",
        "type": "numeric",
        "label": "50d Dollar Vol",
        "category": "volume",
        "description": "50-day average dollar volume (Price x Volume)"
    },
    "DOLLARV50": {
        "sql": "COALESCE(b.dollar_vol_50d_ma, b.close * b.vol_50d_ma)",
        "type": "numeric",
        "label": "50d Dollar Vol",
        "category": "volume",
        "description": "50-day average dollar volume"
    },
    "IS_52W_HIGH_VOL": {
        "sql": "COALESCE(b.is_52w_high_vol, false)",
        "type": "boolean",
        "label": "52W High Volume",
        "category": "volume",
        "description": "Stock traded highest single-day volume in trailing 52 weeks (past year)"
    },
    "HIGHEST_VOL_1Y": {
        "sql": "COALESCE(b.is_52w_high_vol, false)",
        "type": "boolean",
        "label": "Highest Vol 1Y",
        "category": "volume",
        "description": "Stock traded highest single-day volume in trailing 52 weeks (past year)"
    },
    "HVE": {
        "sql": "COALESCE(b.is_52w_high_vol, false)",
        "type": "boolean",
        "label": "Highest Volume Ever (1Y)",
        "category": "volume",
        "description": "Stock traded highest single-day volume in trailing 52 weeks (past year)"
    },
    "VOL_52W_HIGH": {
        "sql": "b.vol_52w_high",
        "type": "numeric",
        "label": "52W High Volume Level",
        "category": "volume",
        "description": "Peak share volume level over trailing 52 weeks"
    },

    # ---------------- Trend, RS & Momentum ----------------
    "STAGE": {
        "sql": "b.weinstein_stage",
        "type": "numeric",
        "label": "Weinstein Stage (1-4)",
        "category": "trend",
        "description": "Stan Weinstein 4-Stage market cycle code: 1 (Basing), 2 (Advancing), 3 (Topping), 4 (Declining)"
    },
    "WEINSTEIN_STAGE": {
        "sql": "b.weinstein_stage",
        "type": "numeric",
        "label": "Weinstein Stage (1-4)",
        "category": "trend",
        "description": "Stan Weinstein 4-Stage market cycle code: 1 (Basing), 2 (Advancing), 3 (Topping), 4 (Declining)"
    },
    "STAGE2_DAYS": {
        "sql": "COALESCE(b.stage2_days, 0)",
        "type": "numeric",
        "label": "Days in Stage 2",
        "category": "trend",
        "description": "Consecutive trading days in Stage 2 moving average alignment (50 SMA > 150 SMA > 200 SMA)"
    },
    "S2_DAYS": {
        "sql": "COALESCE(b.stage2_days, 0)",
        "type": "numeric",
        "label": "Days in Stage 2",
        "category": "trend",
        "description": "Consecutive trading days in Stage 2 moving average alignment (50 SMA > 150 SMA > 200 SMA)"
    },
    "RS_RANK": {
        "sql": "b.rs_rank",
        "type": "numeric",
        "label": "RS Rank (0-99)",
        "category": "trend",
        "description": "IBD-style Relative Strength Rank percentile (0 to 99)"
    },
    "RS": {
        "sql": "b.rs_rank",
        "type": "numeric",
        "label": "RS Rank",
        "category": "trend",
        "description": "Relative Strength Rank"
    },
    "RS_SCORE": {
        "sql": "b.rs_score",
        "type": "numeric",
        "label": "RS Score",
        "category": "trend",
        "description": "Raw Relative Strength Score"
    },
    "RS_LINE": {
        "sql": "b.normalized_rs",
        "type": "numeric",
        "label": "Normalized RS Line (-1.0 to +1.0)",
        "category": "trend",
        "description": "Normalized Relative Strength Line vs SPY over trailing 1-year cycle [-1.00 to +1.00]"
    },
    "NORMALIZED_RS": {
        "sql": "b.normalized_rs",
        "type": "numeric",
        "label": "Normalized RS Line (-1.0 to +1.0)",
        "category": "trend",
        "description": "Normalized Relative Strength Line vs SPY over trailing 1-year cycle [-1.00 to +1.00]"
    },
    "TI65": {
        "sql": "b.ti_65",
        "type": "numeric",
        "label": "TI65",
        "category": "trend",
        "description": "Stockbee Trend Intensity (Close / 65 SMA)"
    },
    "TI_65": {
        "sql": "b.ti_65",
        "type": "numeric",
        "label": "TI65",
        "category": "trend",
        "description": "Stockbee Trend Intensity (Close / 65 SMA)"
    },
    "IS_52W_HIGH": {
        "sql": "COALESCE(b.is_52w_high, false)",
        "type": "boolean",
        "label": "Is 52w High",
        "category": "trend",
        "description": "Stock is currently at or within 3% of 52-week high"
    },
    "IS_52W_LOW": {
        "sql": "COALESCE(b.dist_from_52w_low <= 3.0, false)",
        "type": "boolean",
        "label": "Is 52w Low",
        "category": "trend",
        "description": "Stock is currently at or within 3% of 52-week low"
    },
    "HIGH_52W": {
        "sql": "b.high_52w",
        "type": "numeric",
        "label": "52-Week High",
        "category": "trend",
        "description": "52-week high price"
    },
    "LOW_52W": {
        "sql": "b.low_52w",
        "type": "numeric",
        "label": "52-Week Low",
        "category": "trend",
        "description": "52-week low price"
    },
    "DIST_52W_HIGH": {
        "sql": "b.dist_from_52w_high",
        "type": "numeric",
        "label": "Dist 52w High %",
        "category": "trend",
        "description": "Percentage distance below 52-week high"
    },
    "DIST_52W_LOW": {
        "sql": "b.dist_from_52w_low",
        "type": "numeric",
        "label": "Dist 52w Low %",
        "category": "trend",
        "description": "Percentage distance above 52-week low"
    },
    "SURGE_OFF_LOW": {
        "sql": "b.dist_from_52w_low",
        "type": "numeric",
        "label": "Dist 52w Low %",
        "category": "trend",
        "description": "Percentage distance above 52-week low (surge off low)"
    },
    "DAYS_52W_HIGH": {
        "sql": "b.days_since_52w_high",
        "type": "numeric",
        "label": "Days Since 52w High",
        "category": "trend",
        "description": "Trading days elapsed since 52-week high"
    },
    "DAYS_SINCE_52W_HIGH": {
        "sql": "b.days_since_52w_high",
        "type": "numeric",
        "label": "Days Since 52w High",
        "category": "trend",
        "description": "Trading days elapsed since 52-week high"
    },
    "HIGH_52W_DAYS": {
        "sql": "b.days_since_52w_high",
        "type": "numeric",
        "label": "Days Since 52w High",
        "category": "trend",
        "description": "Trading days elapsed since 52-week high"
    },
    "CHG_PCT": {
        "sql": "ROUND((b.close - b.lag_c1) / NULLIF(b.lag_c1, 0) * 100.0, 2)",
        "type": "numeric",
        "is_lag": True,
        "label": "Daily Change %",
        "category": "price",
        "description": "1-day percentage price change vs prior close"
    },
    "CHANGE_PCT": {
        "sql": "ROUND((b.close - b.lag_c1) / NULLIF(b.lag_c1, 0) * 100.0, 2)",
        "type": "numeric",
        "is_lag": True,
        "label": "Daily Change %",
        "category": "price",
        "description": "1-day percentage price change vs prior close"
    },
    "RET_1D": {
        "sql": "ROUND((b.close - b.lag_c1) / NULLIF(b.lag_c1, 0) * 100.0, 2)",
        "type": "numeric",
        "is_lag": True,
        "label": "1-Day Return %",
        "category": "trend",
        "description": "1-day percentage return vs prior close"
    },
    "RET_1W": {
        "sql": "b.ret_1w",
        "type": "numeric",
        "is_lag": True,
        "label": "1-Week Return %",
        "category": "trend",
        "description": "1-week percentage return (5 trading days)"
    },
    "RET_5D": {
        "sql": "b.ret_1w",
        "type": "numeric",
        "is_lag": True,
        "label": "5-Day Return %",
        "category": "trend",
        "description": "5-day percentage return (1 week)"
    },
    "RET_1M": {
        "sql": "b.ret_1m",
        "type": "numeric",
        "label": "1-Month Return %",
        "category": "trend",
        "description": "1-month percentage return (21 trading days)"
    },
    "RET_3M": {
        "sql": "b.ret_3m",
        "type": "numeric",
        "label": "3-Month Return %",
        "category": "trend",
        "description": "3-month percentage return (63 trading days)"
    },
    "RET_6M": {
        "sql": "b.ret_6m",
        "type": "numeric",
        "label": "6-Month Return %",
        "category": "trend",
        "description": "6-month percentage return (126 trading days)"
    },
    "RET_1Y": {
        "sql": "b.ret_1y",
        "type": "numeric",
        "label": "1-Year Return %",
        "category": "trend",
        "description": "1-year percentage return (252 trading days)"
    },

    # ---------------- Volatility & Pivot Range ----------------
    "VOLATILITY_1M": {
        "sql": "b.adr_20d",
        "type": "numeric",
        "label": "1M Volatility (ADR%)",
        "category": "volatility",
        "description": "1-month volatility represented by 20-day ADR%"
    },
    "VOLATILITY": {
        "sql": "b.adr_20d",
        "type": "numeric",
        "label": "Volatility (ADR%)",
        "category": "volatility",
        "description": "20-day Average Daily Range (ADR%) volatility"
    },
    "ADR20": {
        "sql": "b.adr_20d",
        "type": "numeric",
        "label": "ADR% (20d)",
        "category": "volatility",
        "description": "20-day Average Daily Range percentage"
    },
    "ADR": {
        "sql": "b.adr_20d",
        "type": "numeric",
        "label": "ADR% (20d)",
        "category": "volatility",
        "description": "20-day Average Daily Range percentage"
    },
    "ATR20": {
        "sql": "b.atr_20d",
        "type": "numeric",
        "label": "ATR (20d)",
        "category": "volatility",
        "description": "20-day Average True Range in dollars"
    },
    "ER20": {
        "sql": "b.er_20d",
        "type": "numeric",
        "label": "Efficiency Ratio (20d)",
        "category": "trend",
        "description": "Stockbee / Kaufman 20-day price linearity efficiency ratio (-1.0 to +1.0, >= 0.35 = linear uptrend)"
    },
    "ER_20D": {
        "sql": "b.er_20d",
        "type": "numeric",
        "label": "Efficiency Ratio (20d)",
        "category": "trend",
        "description": "Stockbee / Kaufman 20-day price linearity efficiency ratio"
    },
    "EFF_RATIO": {
        "sql": "b.er_20d",
        "type": "numeric",
        "label": "Efficiency Ratio (20d)",
        "category": "trend",
        "description": "Stockbee / Kaufman 20-day price linearity efficiency ratio"
    },
    "LINEARITY": {
        "sql": "b.er_20d",
        "type": "numeric",
        "label": "Price Linearity (ER20)",
        "category": "trend",
        "description": "Stockbee / Kaufman 20-day price linearity efficiency ratio"
    },
    "PIVOT_SPREAD": {
        "sql": "b.pivot_spread_pct",
        "type": "numeric",
        "label": "Pivot Spread %",
        "category": "volatility",
        "description": "3-day consolidation spread percentage (High - Low) / Close"
    },
    "PIVOT_CLUSTERING": {
        "sql": "b.pivot_close_clustering_pct",
        "type": "numeric",
        "label": "Pivot Clustering %",
        "category": "volatility",
        "description": "3-day close price clustering tightness percentage"
    },
    "PIVOT_VOL_RATIO": {
        "sql": "(b.volume / NULLIF(b.vol_50d_ma, 0))",
        "type": "numeric",
        "label": "Pivot Vol Ratio",
        "category": "volatility",
        "description": "Current volume compared to 50d volume average"
    },

    # ---------------- Pattern Primitives & Metrics ----------------
    "RUNUP": {
        "sql": "b.pp_runup_pct",
        "type": "numeric",
        "label": "Runup %",
        "category": "pattern",
        "description": "Explosive prior runup percentage over prior 8 weeks (40 trading days)"
    },
    "RUNUP_PCT": {
        "sql": "b.pp_runup_pct",
        "type": "numeric",
        "label": "Runup %",
        "category": "pattern",
        "description": "Explosive prior runup percentage over prior 8 weeks"
    },
    "RUNUP_DAYS": {
        "sql": "COALESCE(b.pp_runup_days, 0)",
        "type": "numeric",
        "label": "Runup Days",
        "category": "pattern",
        "description": "Trading days duration of prior runup to peak (<= 40 days / 8 weeks)"
    },
    "PULLBACK": {
        "sql": "b.pp_drawdown_pct",
        "type": "numeric",
        "label": "Pullback %",
        "category": "pattern",
        "description": "Maximum base pullback depth from peak high"
    },
    "PULLBACK_PCT": {
        "sql": "b.pp_drawdown_pct",
        "type": "numeric",
        "label": "Pullback %",
        "category": "pattern",
        "description": "Maximum base pullback depth from peak high"
    },
    "DAYS_SINCE_PEAK": {
        "sql": "b.pp_days_since_peak",
        "type": "numeric",
        "label": "Days Since Peak",
        "category": "pattern",
        "description": "Consolidation days spent in flag base"
    },
    "BASE_DAYS": {
        "sql": "b.pp_days_since_peak",
        "type": "numeric",
        "label": "Base Days",
        "category": "pattern",
        "description": "Consolidation days spent in base"
    },
    # Backward compatibility aliases
    "PP_RUNUP": {
        "sql": "b.pp_runup_pct",
        "type": "numeric",
        "label": "Power Play Runup %",
        "category": "pattern",
        "description": "Explosive prior runup percentage over prior 8 weeks"
    },
    "PP_DRAWDOWN": {
        "sql": "b.pp_drawdown_pct",
        "type": "numeric",
        "label": "Power Play Pullback %",
        "category": "pattern",
        "description": "Maximum base pullback depth from peak high"
    },
    "PP_DAYS": {
        "sql": "b.pp_days_since_peak",
        "type": "numeric",
        "label": "Power Play Base Days",
        "category": "pattern",
        "description": "Consolidation days spent in flag"
    },
    "GAP_PCT": {
        "sql": "b.gap_pct",
        "type": "numeric",
        "label": "Gap %",
        "category": "pattern",
        "description": "Overnight/morning gap percentage"
    },
    "RVOL": {
        "sql": "b.rel_vol_50d",
        "type": "numeric",
        "label": "Relative Volume",
        "category": "volume",
        "description": "Volume multiple relative to 50d average volume"
    },
    "PROJ_RVOL": {
        "sql": "ROUND(b.volume / NULLIF(COALESCE(b.vol_20d_ma, b.vol_50d_ma), 0), 2)",
        "type": "numeric",
        "label": "Projected RVOL",
        "category": "volume",
        "description": "Projected end-of-day Relative Volume vs 20-day average volume using U-shaped intraday volume curve during regular market hours (09:30-16:00 ET)"
    },
    "IN_WATCHLIST": {
        "sql": "(b.symbol IN (SELECT DISTINCT UPPER(symbol) FROM watchlist_items WHERE symbol IS NOT NULL))",
        "type": "boolean",
        "label": "In Watchlist",
        "category": "pattern",
        "description": "True if the stock is saved in any user watchlist"
    },
    "WATCHLIST": {
        "sql": "(b.symbol IN (SELECT DISTINCT UPPER(symbol) FROM watchlist_items WHERE symbol IS NOT NULL))",
        "type": "boolean",
        "label": "In Watchlist",
        "category": "pattern",
        "description": "True if the stock is saved in any user watchlist"
    },
    "LOW_CHEAT_SETUP": {
        "sql": "COALESCE(b.low_cheat_is_setup, false)",
        "type": "boolean",
        "label": "Low Cheat Setup Flag",
        "category": "pattern",
        "description": "Precomputed Minervini Low Cheat setup flag"
    },
    "CHEAT": {
        "sql": "COALESCE(b.low_cheat_is_setup, false)",
        "type": "boolean",
        "label": "Cheat / 3-C",
        "category": "pattern",
        "description": "Minervini Cheat (3-C) entry in mid-upper base"
    },
    "BASE_DEPTH": {
        "sql": "b.low_cheat_base_depth",
        "type": "numeric",
        "label": "Base Depth %",
        "category": "pattern",
        "description": "Base correction depth from peak to low"
    },
    "BASE_POS": {
        "sql": "b.low_cheat_pivot_price",
        "type": "numeric",
        "label": "Base Position",
        "category": "pattern",
        "description": "Pivot position within base"
    },
    "DIST_EMA10": {
        "sql": "b.dist_ema10_pct",
        "type": "numeric",
        "label": "Dist 10 EMA %",
        "category": "pattern",
        "description": "Percentage stretch above 10 EMA"
    },
    "DIST_EMA20": {
        "sql": "b.dist_ema20_pct",
        "type": "numeric",
        "label": "Dist 20 EMA %",
        "category": "pattern",
        "description": "Percentage stretch above 20 EMA"
    },
    "DIST_EMA50": {
        "sql": "b.dist_ema50_pct",
        "type": "numeric",
        "label": "Dist 50 EMA %",
        "category": "pattern",
        "description": "Percentage stretch above 50 EMA"
    },
    "EXT_ATR_50": {
        "sql": "(((b.close - b.sma_50) / NULLIF(b.sma_50, 0)) / NULLIF(b.atr_20d / 100.0, 0))",
        "type": "numeric",
        "label": "50 SMA ATR Extension",
        "category": "trend",
        "description": "Price extension above or below 50 SMA in multiples of 20-day ATR (Jeff Sun Guardrail <= 4x)"
    },
    "DIST_ATR_50": {
        "sql": "(((b.close - b.sma_50) / NULLIF(b.sma_50, 0)) / NULLIF(b.atr_20d / 100.0, 0))",
        "type": "numeric",
        "label": "50 SMA ATR Extension",
        "category": "trend",
        "description": "Price extension above or below 50 SMA in multiples of 20-day ATR"
    },
    "EXT_ATR_10": {
        "sql": "((b.close - b.ema_10) / NULLIF(b.close * (b.atr_20d / 100.0), 0))",
        "type": "numeric",
        "label": "10 EMA ATR Extension",
        "category": "pattern",
        "description": "Price stretch above 10 EMA in multiples of 20-day ATR"
    },
    "EXT_ATR_20": {
        "sql": "((b.close - b.ema_20) / NULLIF(b.close * (b.atr_20d / 100.0), 0))",
        "type": "numeric",
        "label": "20 EMA ATR Extension",
        "category": "pattern",
        "description": "Price stretch above 20 EMA in multiples of 20-day ATR"
    },
    "VCP": {
        "sql": "COALESCE(b.vcp_is_setup, false)",
        "type": "boolean",
        "label": "VCP Contraction",
        "category": "pattern",
        "description": "Minervini Volatility Contraction Pattern (2-4 progressive contractions)"
    },
    "IPO_DAYS": {
        "sql": "b.ipo_days_count",
        "type": "numeric",
        "label": "Days Since IPO",
        "category": "pattern",
        "description": "Trading days since initial public offering"
    },
    "IPO_DRAWDOWN": {
        "sql": "b.ipo_drawdown_from_high",
        "type": "numeric",
        "label": "IPO Drawdown %",
        "category": "pattern",
        "description": "Drawdown from all-time high in IPO base"
    },
    "IPO_DEPTH": {
        "sql": "b.ipo_base_depth",
        "type": "numeric",
        "label": "IPO Base Depth %",
        "category": "pattern",
        "description": "Correction depth of first IPO base"
    },

    # ---------------- Fundamentals ----------------
    "EPS_GROWTH": {
        "sql": "f.eps_qoq_growth",
        "type": "numeric",
        "label": "EPS Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter diluted EPS Year-over-Year growth percentage (Dan Zanger >= 40%)"
    },
    "EPS_YOY": {
        "sql": "f.eps_qoq_growth",
        "type": "numeric",
        "label": "EPS Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter diluted EPS Year-over-Year growth percentage"
    },
    "EPS_GROWTH_YOY": {
        "sql": "f.eps_qoq_growth",
        "type": "numeric",
        "label": "EPS Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter diluted EPS Year-over-Year growth percentage"
    },
    "EPS_GROWTH_QOQ": {
        "sql": "f.eps_qoq_growth",
        "type": "numeric",
        "label": "EPS Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter diluted EPS Year-over-Year growth percentage"
    },
    "SALES_GROWTH": {
        "sql": "f.sales_yoy_growth",
        "type": "numeric",
        "label": "Sales Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter Revenue/Sales Year-over-Year growth percentage (Dan Zanger >= 40%)"
    },
    "SALES_YOY": {
        "sql": "f.sales_yoy_growth",
        "type": "numeric",
        "label": "Sales Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter Revenue/Sales Year-over-Year growth percentage"
    },
    "REV_GROWTH": {
        "sql": "f.sales_yoy_growth",
        "type": "numeric",
        "label": "Revenue Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter Revenue/Sales Year-over-Year growth percentage"
    },
    "REV_YOY": {
        "sql": "f.sales_yoy_growth",
        "type": "numeric",
        "label": "Revenue Growth YoY %",
        "category": "fundamental",
        "description": "Latest quarter Revenue/Sales Year-over-Year growth percentage"
    },
    "EPS_QOQ": {
        "sql": "f.eps_seq_qoq_growth",
        "type": "numeric",
        "label": "EPS Sequential QoQ %",
        "category": "fundamental",
        "description": "Sequential quarter-over-quarter diluted EPS growth vs immediately prior quarter"
    },
    "EPS_SEQ_QOQ": {
        "sql": "f.eps_seq_qoq_growth",
        "type": "numeric",
        "label": "EPS Sequential QoQ %",
        "category": "fundamental",
        "description": "Sequential quarter-over-quarter diluted EPS growth vs immediately prior quarter"
    },
    "SALES_QOQ": {
        "sql": "f.sales_seq_qoq_growth",
        "type": "numeric",
        "label": "Sales Sequential QoQ %",
        "category": "fundamental",
        "description": "Sequential quarter-over-quarter Revenue/Sales growth vs immediately prior quarter"
    },
    "REV_QOQ": {
        "sql": "f.sales_seq_qoq_growth",
        "type": "numeric",
        "label": "Revenue Sequential QoQ %",
        "category": "fundamental",
        "description": "Sequential quarter-over-quarter Revenue/Sales growth vs immediately prior quarter"
    },
    "SALES_SEQ_QOQ": {
        "sql": "f.sales_seq_qoq_growth",
        "type": "numeric",
        "label": "Sales Sequential QoQ %",
        "category": "fundamental",
        "description": "Sequential quarter-over-quarter Revenue/Sales growth vs immediately prior quarter"
    },
    "EPS_TTM_GROWTH": {
        "sql": "f.eps_ttm_yoy_growth",
        "type": "numeric",
        "label": "EPS TTM YoY %",
        "category": "fundamental",
        "description": "Trailing 12-month diluted EPS Year-over-Year growth percentage"
    },
    "EPS_YOY_TTM": {
        "sql": "f.eps_ttm_yoy_growth",
        "type": "numeric",
        "label": "EPS TTM YoY %",
        "category": "fundamental",
        "description": "Trailing 12-month diluted EPS Year-over-Year growth percentage"
    },
    "SALES_TTM_GROWTH": {
        "sql": "f.sales_ttm_yoy_growth",
        "type": "numeric",
        "label": "Sales TTM YoY %",
        "category": "fundamental",
        "description": "Trailing 12-month Revenue/Sales Year-over-Year growth percentage"
    },
    "SALES_YOY_TTM": {
        "sql": "f.sales_ttm_yoy_growth",
        "type": "numeric",
        "label": "Sales TTM YoY %",
        "category": "fundamental",
        "description": "Trailing 12-month Revenue/Sales Year-over-Year growth percentage"
    },
    "EPS_DILUTED": {
        "sql": "f.eps_diluted",
        "type": "numeric",
        "label": "Diluted EPS",
        "category": "fundamental",
        "description": "Most recent quarterly diluted earnings per share"
    },
    "REVENUE": {
        "sql": "f.total_revenue",
        "type": "numeric",
        "label": "Total Revenue",
        "category": "fundamental",
        "description": "Quarterly total revenue in USD"
    },
    "SALES": {
        "sql": "f.total_revenue",
        "type": "numeric",
        "label": "Quarterly Sales",
        "category": "fundamental",
        "description": "Quarterly total sales/revenue in USD"
    },
    "FLOAT_SHARES": {
        "sql": "s.float_shares",
        "type": "numeric",
        "label": "Float Shares",
        "category": "fundamental",
        "description": "Publicly traded float share count (e.g. FLOAT_SHARES <= 100M)"
    },
    "FLOAT": {
        "sql": "s.float_shares",
        "type": "numeric",
        "label": "Float Shares",
        "category": "fundamental",
        "description": "Publicly traded float share count shorthand (e.g. FLOAT <= 100M)"
    },
    # ---------------- Institutional Sponsorship (CAN SLIM "I") ----------------
    "INST_HOLDERS": {
        "sql": "f.inst_holders_count",
        "type": "numeric",
        "label": "Institutional Holders Count",
        "category": "fundamental",
        "description": "Total number of institutional funds holding the stock in the latest quarter"
    },
    "INST_STREAK": {
        "sql": "f.sponsorship_streak",
        "type": "numeric",
        "label": "Sponsorship Streak Quarters",
        "category": "fundamental",
        "description": "Consecutive quarters of increasing institutional fund count (e.g. 2, 3, or 4)"
    },
    "INST_QOQ_CHANGE": {
        "sql": "f.inst_holders_qoq_change",
        "type": "numeric",
        "label": "Inst Holders QoQ Change",
        "category": "fundamental",
        "description": "Net new institutional funds added in the most recent quarter"
    },
    "INST_OWN_PCT": {
        "sql": "f.inst_ownership_pct",
        "type": "numeric",
        "label": "Institutional Ownership %",
        "category": "fundamental",
        "description": "Percentage of float held by institutions"
    },
    "MARKET_CAP": {
        "sql": "s.market_cap",
        "type": "numeric",
        "label": "Market Capitalization",
        "category": "fundamental",
        "description": "Total company market capitalization in USD"
    },
    "MCAP": {
        "sql": "s.market_cap",
        "type": "numeric",
        "label": "Market Capitalization",
        "category": "fundamental",
        "description": "Total company market capitalization in USD (shorthand)"
    }
}


# Composite Expression Aliases Catalog
# Defines reusable composite filters and setups constructed from primitive variables.
ALIAS_CATALOG: Dict[str, Dict[str, Any]] = {
    "CONFIRMED_STAGED": {
        "expr": (
            "SMA_50 IS NOT NULL AND SMA_150 IS NOT NULL AND SMA_200 IS NOT NULL "
            "AND C > SMA_50 AND SMA_50 > SMA_150 AND SMA_150 > SMA_200 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 > SMA_200_20D_AGO) "
            "AND (DIST_52W_HIGH IS NULL OR DIST_52W_HIGH <= 25.0) "
            "AND (DIST_52W_LOW IS NULL OR DIST_52W_LOW >= 30.0)"
        ),
        "type": "boolean",
        "label": "Confirmed Stage 2 Uptrend",
        "category": "trend",
        "description": "Minervini Stage 2 Trend Template (Close > 50 > 150 > 200 SMA, rising 200 SMA, within 25% of 52w high & >= 25% above 52w low)"
    },
    "CONFIRMED_STAGE2": {
        "expr": (
            "SMA_50 IS NOT NULL AND SMA_150 IS NOT NULL AND SMA_200 IS NOT NULL "
            "AND C > SMA_50 AND SMA_50 > SMA_150 AND SMA_150 > SMA_200 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 > SMA_200_20D_AGO) "
            "AND (DIST_52W_HIGH IS NULL OR DIST_52W_HIGH <= 25.0) "
            "AND (DIST_52W_LOW IS NULL OR DIST_52W_LOW >= 30.0)"
        ),
        "type": "boolean",
        "label": "Confirmed Stage 2 Uptrend",
        "category": "trend",
        "description": "Minervini Stage 2 Trend Template (Close > 50 > 150 > 200 SMA, rising 200 SMA, within 25% of 52w high & >= 25% above 52w low)"
    },
    "STAGE1": {
        "expr": "STAGE = 1",
        "type": "boolean",
        "label": "Stage 1 (Basing)",
        "category": "trend",
        "description": "Stan Weinstein Stage 1: Base building & accumulation after prior decline (flat 200-day MA with 50/150 MA convergence)"
    },
    "STAGE_1": {
        "expr": "STAGE = 1",
        "type": "boolean",
        "label": "Stage 1 (Basing)",
        "category": "trend",
        "description": "Stan Weinstein Stage 1: Base building & accumulation after prior decline (flat 200-day MA with 50/150 MA convergence)"
    },
    "STAGE2": {
        "expr": "STAGE = 2",
        "type": "boolean",
        "label": "Stage 2 (Advancing)",
        "category": "trend",
        "description": "Stan Weinstein Stage 2: Markup uptrend with rising 200-day moving average (confirmed by 150 & 50 SMAs)"
    },
    "STAGE_2": {
        "expr": "STAGE = 2",
        "type": "boolean",
        "label": "Stage 2 (Advancing)",
        "category": "trend",
        "description": "Stan Weinstein Stage 2: Markup uptrend with rising 200-day moving average (confirmed by 150 & 50 SMAs)"
    },
    "STAGE3": {
        "expr": "STAGE = 3",
        "type": "boolean",
        "label": "Stage 3 (Topping)",
        "category": "trend",
        "description": "Stan Weinstein Stage 3: Top distribution & churning near highs (flattening 200-day MA, momentum cracking)"
    },
    "STAGE_3": {
        "expr": "STAGE = 3",
        "type": "boolean",
        "label": "Stage 3 (Topping)",
        "category": "trend",
        "description": "Stan Weinstein Stage 3: Top distribution & churning near highs (flattening 200-day MA, momentum cracking)"
    },
    "STAGE4": {
        "expr": "STAGE = 4",
        "type": "boolean",
        "label": "Stage 4 (Declining)",
        "category": "trend",
        "description": "Stan Weinstein Stage 4: Markdown downtrend below falling 200-day moving average (50 < 150 < 200 alignment)"
    },
    "STAGE_4": {
        "expr": "STAGE = 4",
        "type": "boolean",
        "label": "Stage 4 (Declining)",
        "category": "trend",
        "description": "Stan Weinstein Stage 4: Markdown downtrend below falling 200-day moving average (50 < 150 < 200 alignment)"
    },
    "CONFIRMED_STAGE4": {
        "expr": (
            "SMA_50 IS NOT NULL AND SMA_150 IS NOT NULL AND SMA_200 IS NOT NULL "
            "AND C < SMA_50 AND SMA_50 < SMA_150 AND SMA_150 < SMA_200 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 < SMA_200_20D_AGO) "
            "AND (DIST_52W_LOW IS NULL OR DIST_52W_LOW <= 25.0)"
        ),
        "type": "boolean",
        "label": "Confirmed Stage 4 Downtrend",
        "category": "trend",
        "description": "Weinstein Stage 4 Downtrend Template (Close < 50 < 150 < 200 SMA, declining 200 SMA, within 25% of 52w low)"
    },
    "WEINSTEIN_BREAKDOWN": {
        "expr": (
            "STAGE4 AND C < SMA_200 AND C < SMA_150 AND C < SMA_50 AND SMA_50 < SMA_150 "
            "AND RS_RANK <= 40 AND CLOSE_RANGE <= 0.35"
        ),
        "type": "boolean",
        "label": "Weinstein Stage 4 Breakdown",
        "category": "pattern",
        "description": "Primary Stage 3 to Stage 4 breakdown below falling 200-day / 40-week MA (and 150-day MA) with weak close and lagging relative strength"
    },
    "WEINSTEIN_PULLBACK": {
        "expr": (
            "STAGE4 AND C < SMA_200 AND (SMA_200 - C) / SMA_200 <= 0.06 "
            "AND C < C1 AND RS_RANK <= 35"
        ),
        "type": "boolean",
        "label": "Weinstein Short Pullback",
        "category": "pattern",
        "description": "Second-chance short entry: reflexive bounce testing underside of falling 200-day MA and rolling over"
    },
    "STAGE4_CONTINUATION": {
        "expr": (
            "STAGE4 AND RS_RANK <= 30 AND C < SMA_50 AND SMA_50 < SMA_150 "
            "AND (DIST_52W_LOW <= 5.0 OR IS_52W_LOW) AND CLOSE_RANGE <= 0.35"
        ),
        "type": "boolean",
        "label": "Stage 4 Continuation",
        "category": "pattern",
        "description": "Entrenched Stage 4 markdown continuation breaking down near 52-week low"
    },
    "DOWNSIDE_GAP": {
        "expr": (
            "GAP_PCT <= -7.0 AND RVOL >= 2.0 AND C < SMA_50 AND CLOSE_RANGE <= 0.35"
        ),
        "type": "boolean",
        "label": "Downside Gap Breakdown",
        "category": "pattern",
        "description": "Severe downside distribution shock (negative catalyst gap-down on heavy volume)"
    },
    "LOW_CHEAT": {
        "expr": (
            "SMA_50 IS NOT NULL AND SMA_150 IS NOT NULL AND SMA_200 IS NOT NULL "
            "AND SMA_50 > SMA_150 AND SMA_150 > SMA_200 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 > SMA_200_20D_AGO) "
            "AND (DIST_52W_HIGH IS NULL OR DIST_52W_HIGH <= 25.0) "
            "AND (DIST_52W_LOW IS NULL OR DIST_52W_LOW >= 25.0)"
        ),
        "type": "boolean",
        "label": "Low Cheat",
        "category": "trend",
        "description": "Stage 2 Trend Template without C > 50 SMA (Low Cheat early base setup)"
    },
    "STAGE2A_BREAKOUT": {
        "expr": (
            "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND C > SMA_200 AND C > SMA_50 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 >= SMA_200_20D_AGO) "
            "AND STAGE2_DAYS <= 15 "
            "AND (PROJ_RVOL >= 1.5 OR RVOL >= 2.0 OR HIGHEST_VOL_1Y) "
            "AND C > C1 AND CLOSE_RANGE >= 0.70 AND RS_RANK >= 70"
        ),
        "type": "boolean",
        "label": "Stage 2A Breakout",
        "category": "pattern",
        "description": "Stan Weinstein Stage 2A: Early base breakout above flattening/rising 200 SMA on explosive volume (Tiger in the tank)"
    },
    "WEINSTEIN_STAGE2A_BREAKOUT": {
        "expr": (
            "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND C > SMA_200 AND C > SMA_50 "
            "AND (SMA_200_20D_AGO IS NULL OR SMA_200 >= SMA_200_20D_AGO) "
            "AND STAGE2_DAYS <= 15 "
            "AND (PROJ_RVOL >= 1.5 OR RVOL >= 2.0 OR HIGHEST_VOL_1Y) "
            "AND C > C1 AND CLOSE_RANGE >= 0.70 AND RS_RANK >= 70"
        ),
        "type": "boolean",
        "label": "Weinstein Stage 2A Breakout",
        "category": "pattern",
        "description": "Stan Weinstein Stage 2A: Early base breakout above flattening/rising 200 SMA on explosive volume (Tiger in the tank)"
    },
    "STAGE2A_RETEST": {
        "expr": (
            "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND C > SMA_200 AND C >= SMA_50 "
            "AND STAGE2_DAYS >= 3 AND STAGE2_DAYS <= 25 "
            "AND PULLBACK <= 12.0 AND EXT_ATR_50 <= 2.5 AND RVOL <= 0.85 AND RS_RANK >= 70"
        ),
        "type": "boolean",
        "label": "Stage 2A Retest",
        "category": "pattern",
        "description": "Stan Weinstein Stage 2A: Low-volume retest pullback ('obedient child') holding above the breakout pivot"
    },
    "STAGE2A_PULLBACK": {
        "expr": (
            "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND C > SMA_200 AND C >= SMA_50 "
            "AND STAGE2_DAYS >= 3 AND STAGE2_DAYS <= 25 "
            "AND PULLBACK <= 12.0 AND EXT_ATR_50 <= 2.5 AND RVOL <= 0.85 AND RS_RANK >= 70"
        ),
        "type": "boolean",
        "label": "Stage 2A Pullback",
        "category": "pattern",
        "description": "Stan Weinstein Stage 2A: Low-volume retest pullback ('obedient child') holding above the breakout pivot"
    },
    "WEINSTEIN_STAGE2A_RETEST": {
        "expr": (
            "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND C > SMA_200 AND C >= SMA_50 "
            "AND STAGE2_DAYS >= 3 AND STAGE2_DAYS <= 25 "
            "AND PULLBACK <= 12.0 AND EXT_ATR_50 <= 2.5 AND RVOL <= 0.85 AND RS_RANK >= 70"
        ),
        "type": "boolean",
        "label": "Weinstein Stage 2A Retest",
        "category": "pattern",
        "description": "Stan Weinstein Stage 2A: Low-volume retest pullback ('obedient child') holding above the breakout pivot"
    },
    "EPISODIC_PIVOT": {
        "expr": "COALESCE(GAP_PCT, 0) >= 10.0 AND COALESCE(RVOL, 0) >= 2.5",
        "type": "boolean",
        "label": "Episodic Pivot",
        "category": "pattern",
        "description": "Massive gap (>=10%) and heavy relative volume (>=2.5x)"
    },
    "EP9_MILLION": {
        "expr": "C >= 3.0 AND V >= 9000000 AND RVOL >= 3.0 AND C >= C1 * 1.04 AND C >= O",
        "type": "boolean",
        "label": "EP9 Million",
        "category": "pattern",
        "description": "Stockbee EP9 Million: Volume >= 9M & >= 3x ADV, daily gain >= 4%, green candle"
    },
    "EP_9_MILLION": {
        "expr": "C >= 3.0 AND V >= 9000000 AND RVOL >= 3.0 AND C >= C1 * 1.04 AND C >= O",
        "type": "boolean",
        "label": "EP9 Million",
        "category": "pattern",
        "description": "Stockbee EP9 Million: Volume >= 9M & >= 3x ADV, daily gain >= 4%, green candle"
    },
    "EP9M": {
        "expr": "C >= 3.0 AND V >= 9000000 AND RVOL >= 3.0 AND C >= C1 * 1.04 AND C >= O",
        "type": "boolean",
        "label": "EP9 Million",
        "category": "pattern",
        "description": "Stockbee EP9 Million (shorthand)"
    },
    "IPO_BASE": {
        "expr": "IPO_DAYS IS NOT NULL AND IPO_DAYS >= 10 AND IPO_DAYS <= 350 AND IPO_DRAWDOWN <= 25.0 AND IPO_DEPTH <= 35.0",
        "type": "boolean",
        "label": "IPO Base",
        "category": "pattern",
        "description": "Accumulation base in recent IPOs (< 350 trading days)"
    },
    "HIGHEST_VOLUME_1Y": {
        "expr": "HIGHEST_VOL_1Y",
        "type": "boolean",
        "label": "Highest Volume in 1 Year",
        "category": "volume",
        "description": "Highest volume day in trailing 52 weeks"
    },
    "HIGHEST_VOLUME_EVER": {
        "expr": "HIGHEST_VOL_1Y",
        "type": "boolean",
        "label": "Highest Volume Ever",
        "category": "volume",
        "description": "Highest volume day in trailing 52 weeks"
    },
    "MAXV_1Y": {
        "expr": "HIGHEST_VOL_1Y",
        "type": "boolean",
        "label": "Max Volume in 1 Year",
        "category": "volume",
        "description": "Highest volume day in trailing 52 weeks (TC2000 style)"
    },
    "MAXV250": {
        "expr": "HIGHEST_VOL_1Y",
        "type": "boolean",
        "label": "Max Volume 250d",
        "category": "volume",
        "description": "Highest volume day in 250 trading days (TC2000 style)"
    },
    "MAXV252": {
        "expr": "HIGHEST_VOL_1Y",
        "type": "boolean",
        "label": "Max Volume 252d",
        "category": "volume",
        "description": "Highest volume day in 252 trading days (TC2000 style)"
    },
    "HIGHEST_VOLUME_BREAKOUT": {
        "expr": "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND HIGHEST_VOL_1Y AND C >= O * 1.025 AND ((IS_52W_HIGH AND CLOSE_RANGE >= 0.75) OR (DIST_52W_HIGH <= 15.0 AND CLOSE_RANGE >= 0.70))",
        "type": "boolean",
        "label": "Highest Volume Ever Breakout",
        "category": "pattern",
        "description": "Breakout on 52-week peak volume with strong closing range"
    },
    "INSIDE_DAY": {
        "expr": "H <= H1 AND L >= L1",
        "type": "boolean",
        "label": "Inside Day",
        "category": "pattern",
        "description": "Inside Day consolidation (High <= Prior High and Low >= Prior Low)"
    },
    "PARABOLIC_SHORT": {
        "expr": (
            "ADR20 >= 5.0 AND DIST_EMA10 >= 20.0 "
            "AND C > C1 AND C1 > C2 AND C2 > C3 "
            "AND ("
            "(MARKET_CAP >= 2000000000 AND (RET_1M >= 50.0 OR RET_1W >= 40.0)) "
            "OR "
            "(COALESCE(MARKET_CAP, 0) < 2000000000 AND (RET_1M >= 150.0 OR RET_3M >= 250.0 OR DIST_EMA10 >= 40.0))"
            ")"
        ),
        "type": "boolean",
        "label": "Parabolic Climax Short",
        "category": "pattern",
        "description": "Kristjan Qullamaggie Parabolic Short: 3-5+ green days, extended >= 20% above 10 EMA, ADR >= 5% with +50-100%+ move (large cap) or +150-300%+ move (small cap)"
    },
    "PARABOLIC_LONG": {
        "expr": (
            "ADR20 >= 5.0 AND DIST_EMA10 <= -20.0 "
            "AND C < C1 AND C1 < C2 AND C2 < C3 "
            "AND ("
            "(MARKET_CAP >= 2000000000 AND (RET_1M <= -30.0 OR RET_1W <= -20.0)) "
            "OR "
            "(COALESCE(MARKET_CAP, 0) < 2000000000 AND (RET_1M <= -50.0 OR RET_3M <= -60.0 OR DIST_EMA10 <= -35.0))"
            ")"
        ),
        "type": "boolean",
        "label": "Parabolic Climax Long",
        "category": "pattern",
        "description": "Kristjan Qullamaggie Parabolic Long: 3-5+ red days, extended <= -20% below 10 EMA, ADR >= 5% on capitulation drop (large cap -30-50%+ or small cap -50-70%+)"
    }
}


class ScanExpressionEngine:
    """
    Parser, validator, and DuckDB SQL transpiler for TC2000 PCF scan expressions.
    Supports case-insensitive math, comparisons, logical operations, pattern primitives,
    and composite expression aliases.
    """

    _alias_sql_cache: Dict[Tuple[str, str], str] = {}

    @classmethod
    def clear_cache(cls):
        """Clears the transpiled alias SQL cache."""
        cls._alias_sql_cache.clear()

    @classmethod
    def get_screener_alias_expr(cls, token: str) -> Optional[str]:
        """
        Resolves a SCREENER_<ID> token to its underlying boolean expression from screeners.yaml.
        Strips trailing ORDER BY and LIMIT clauses.
        Supports case-insensitivity and minor singular/plural variations.
        """
        token_upper = token.upper()
        if not token_upper.startswith("SCREENER_"):
            return None
        sc_id = token_upper[9:].lower()
        try:
            from application.services.setup_service import setup_service
            sc = setup_service.get_setup_by_id(sc_id)
            if not sc:
                sc = setup_service.get_setup_by_id(sc_id + "s")
            if not sc and sc_id.endswith("s"):
                sc = setup_service.get_setup_by_id(sc_id[:-1])
            if not sc and sc_id in ("leaders", "leader"):
                sc = setup_service.get_setup_by_id("gainers")
            if not sc and sc_id.startswith("zanger_"):
                sc = setup_service.get_setup_by_id(sc_id[7:])
            if sc and sc.get("expression"):
                raw_expr = sc["expression"]
                clean_expr = re.sub(r'\s+ORDER\s+BY\s+.*$', '', raw_expr, flags=re.IGNORECASE).strip()
                return clean_expr
        except Exception as e:
            logger.debug(f"Failed to resolve screener alias '{token}': {e}")
        return None

    @classmethod
    def get_screener_aliases(cls) -> Dict[str, Dict[str, Any]]:
        """
        Dynamically discovers all screener expressions from screeners.yaml
        and exposes them as SCREENER_<ID> aliases.
        """
        res = {}
        try:
            from application.services.setup_service import setup_service
            config = setup_service.get_setups_config(visible_only=False)
            for f in config.get("folders", []):
                for sc in f.get("screeners", []):
                    sc_id = sc.get("id")
                    if sc_id and sc.get("expression"):
                        alias_name = f"SCREENER_{sc_id.upper()}"
                        clean_expr = re.sub(r'\s+ORDER\s+BY\s+.*$', '', sc["expression"], flags=re.IGNORECASE).strip()
                        res[alias_name] = {
                            "expr": clean_expr,
                            "type": "boolean",
                            "label": f"Screener: {sc.get('name', sc_id)}",
                            "category": "screeners",
                            "description": sc.get("description", f"Filter from '{sc.get('name')}' screener"),
                            "is_alias": True,
                            "is_screener": True,
                        }
        except Exception as e:
            logger.debug(f"Failed loading screener aliases: {e}")
        return res

    @classmethod
    def get_alias_catalog(cls) -> Dict[str, Dict[str, Any]]:
        """Returns dictionary of all supported composite expression aliases, including screeners."""
        combined = dict(ALIAS_CATALOG)
        combined.update(cls.get_screener_aliases())
        return combined

    @classmethod
    def get_alias_sql(cls, alias_name: str, table_alias: str = "b") -> str:
        """
        Returns transpiled SQL for a known alias, caching result for speed.
        Supports empty string '' for un-prefixed column names.
        """
        alias_key = alias_name.upper()
        cache_key = (alias_key, table_alias)
        if cache_key in cls._alias_sql_cache:
            return cls._alias_sql_cache[cache_key]

        if alias_key in ALIAS_CATALOG:
            expr_to_transpile = ALIAS_CATALOG[alias_key]["expr"]
        else:
            screener_expr = cls.get_screener_alias_expr(alias_key)
            if screener_expr:
                expr_to_transpile = screener_expr
            else:
                raise ExpressionError(f"Unknown alias '{alias_name}'.")

        sql, _, _, _, _, _ = cls.transpile_to_sql(
            expr_to_transpile,
            table_alias=table_alias if table_alias else "b"
        )
        if not table_alias:
            sql = re.sub(r'\bb\.', '', sql)
        cls._alias_sql_cache[cache_key] = sql
        return sql

    @classmethod
    def expand_aliases(cls, expr: str, max_depth: int = 10) -> Tuple[str, Set[str]]:
        """
        Recursively expands all expression aliases to their underlying expressions.
        Returns: (expanded_expression, set_of_expanded_aliases)
        Raises: ExpressionError if a circular alias reference is detected.
        """
        used_aliases: Set[str] = set()
        current_expr = expr

        for _ in range(max_depth):
            expanded = False

            def _replace_alias(match):
                nonlocal expanded
                token = match.group(0)
                token_upper = token.upper()
                if token_upper in ALIAS_CATALOG:
                    used_aliases.add(token_upper)
                    expanded = True
                    return f"({ALIAS_CATALOG[token_upper]['expr']})"

                screener_expr = cls.get_screener_alias_expr(token_upper)
                if screener_expr:
                    used_aliases.add(token_upper)
                    expanded = True
                    return f"({screener_expr})"

                return token

            # Matches word tokens that are identifiers
            current_expr = re.sub(r'\b[A-Za-z_][A-Za-z0-9_]*\b', _replace_alias, current_expr)
            if not expanded:
                break
        else:
            raise ExpressionError("Circular alias reference detected during alias expansion.")

        return current_expr, used_aliases

    @classmethod
    def get_catalog(cls) -> Dict[str, Dict[str, Any]]:
        """Returns the full dictionary of supported variables and metadata, including aliases and screeners."""
        combined = dict(VARIABLE_CATALOG)
        alias_dict = cls.get_alias_catalog()
        for alias_name, meta in alias_dict.items():
            if alias_name not in combined:
                combined[alias_name] = {
                    "sql": cls.get_alias_sql(alias_name, table_alias="b"),
                    "type": meta.get("type", "boolean"),
                    "label": meta.get("label", alias_name),
                    "category": meta.get("category", "trend"),
                    "description": meta.get("description", ""),
                    "is_alias": True,
                    "expr": meta.get("expr", "")
                }
        return combined

    @classmethod
    def get_variables_by_category(cls) -> Dict[str, List[Dict[str, Any]]]:
        """Returns variables grouped by category for UI cheat-sheet and helper drawers."""
        grouped: Dict[str, List[Dict[str, Any]]] = {
            "price": [],
            "volume": [],
            "averages": [],
            "trend": [],
            "volatility": [],
            "pattern": [],
            "fundamental": [],
            "screeners": []
        }
        seen_sql = set()
        catalog = cls.get_catalog()
        for var_name, meta in catalog.items():
            # Skip redundant alias keys in cheat-sheet display (e.g. CLOSE vs C)
            dedup_key = (meta.get("category"), meta.get("sql"))
            if dedup_key in seen_sql and len(var_name) > 4 and not meta.get("is_alias"):
                continue
            seen_sql.add(dedup_key)
            cat = meta.get("category", "price")
            item = dict(meta)
            item["symbol"] = var_name
            if cat in grouped:
                grouped[cat].append(item)
            else:
                grouped.setdefault(cat, []).append(item)
        return grouped

    @classmethod
    def normalize_expression(cls, expr: str) -> str:
        """
        Normalizes a TC2000-style formula string for safe Python AST parsing:
        1. Replace IS NOT NULL, != NULL, <> NULL with 'is not None'.
        2. Replace IS NULL, == NULL, = NULL with 'is None'.
        3. Replace <> with !=.
        4. Replace single '=' with '==' (when not part of <=, >=, !=, ==).
        5. Replace case-insensitive AND, OR, NOT with lowercase Python equivalents.
        """
        if not expr or not expr.strip():
            return ""

        s = expr.strip()
        # Replace newlines with spaces so multiline expressions parse cleanly
        s = re.sub(r'[\r\n]+', ' ', s)

        # Normalize IS NOT NULL / IS NULL and comparisons with NULL
        s = re.sub(r'\bIS\s+NOT\s+NULL\b', 'is not None', s, flags=re.IGNORECASE)
        s = re.sub(r'\bIS\s+NULL\b', 'is None', s, flags=re.IGNORECASE)
        s = re.sub(r'(!=|<>)\s*NULL\b', 'is not None', s, flags=re.IGNORECASE)
        s = re.sub(r'(?<![<>!=])={1,2}\s*NULL\b', 'is None', s, flags=re.IGNORECASE)

        # Replace <> with !=
        s = s.replace("<>", "!=")

        # Replace single = with == (lookbehind and lookahead to avoid changing <=, >=, !=, ==)
        s = re.sub(r'(?<![<>!=])=(?![=])', '==', s)

        # Tokenize or replace case-insensitive word operators: AND, OR, NOT
        s = re.sub(r'\bAND\b', 'and', s, flags=re.IGNORECASE)
        s = re.sub(r'\bOR\b', 'or', s, flags=re.IGNORECASE)
        s = re.sub(r'\bNOT\b', 'not', s, flags=re.IGNORECASE)

        # Colloquial TC2000 & trader shorthand: '10 EMA', '20 EMA', '50 SMA' -> 'EMA_10', 'EMA_20', 'SMA_50'
        s = re.sub(r'\b(\d+)\s*EMA\b', r'EMA_\1', s, flags=re.IGNORECASE)
        s = re.sub(r'\b(\d+)\s*SMA\b', r'SMA_\1', s, flags=re.IGNORECASE)

        # Financial shorthand: '50M USD' or '50M' -> 50000000, '2B' -> 2000000000 when following comparison or arithmetic operator
        s = re.sub(r'(?<=[<>=!+\-*/\s])(\d+(?:\.\d+)?)\s*B(?:\s*USD)?\b', lambda m: str(int(float(m.group(1)) * 1_000_000_000)), s, flags=re.IGNORECASE)
        s = re.sub(r'(?<=[<>=!+\-*/\s])(\d+(?:\.\d+)?)\s*M(?:\s*USD)?\b', lambda m: str(int(float(m.group(1)) * 1_000_000)), s, flags=re.IGNORECASE)

        return s

    @classmethod
    def validate_and_parse(cls, expr: str) -> Tuple[ast.Expression, Set[str], bool]:
        """
        Parses expression into an AST, checks all nodes against whitelist,
        validates variable symbols, and identifies whether lagged variables (C1, V1, etc.) are present.
        Returns: (parsed_ast, used_variables, has_lags)
        Raises: ExpressionError if syntax is invalid or unknown variable is used.
        """
        expanded_expr, used_aliases = cls.expand_aliases(expr)
        normalized = cls.normalize_expression(expanded_expr)
        if not normalized:
            raise ExpressionError("Expression cannot be empty.")

        try:
            tree = ast.parse(normalized, mode='eval')
        except SyntaxError as se:
            raise ExpressionError(f"Syntax error at col {se.offset}: {se.text.strip() if se.text else str(se)}")

        used_variables: Set[str] = set()
        has_lags = False

        # Whitelist of allowed AST node classes
        allowed_nodes = (
            ast.Expression,
            ast.BoolOp, ast.And, ast.Or,
            ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
            ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
            ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot,
            ast.Name, ast.Load,
            ast.Constant,
            ast.Call
        )

        allowed_functions = {"MAX", "MIN", "AVG", "ABS", "COALESCE", "GREATEST", "LEAST", "TOP", "RANK", "NULLIF"}

        for node in ast.walk(tree):
            if not isinstance(node, allowed_nodes):
                raise ExpressionError(f"Disallowed construct in expression: {type(node).__name__}")

            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id.upper()
                if func_name not in allowed_functions:
                    raise ExpressionError(f"Unsupported function '{func_name}'. Allowed: {', '.join(sorted(allowed_functions))}")
                if func_name == "TOP":
                    if len(node.args) < 2:
                        raise ExpressionError("TOP() requires at least 2 arguments: TOP(variable, N)")
                    if not isinstance(node.args[1], ast.Constant) or not isinstance(node.args[1].value, (int, float)):
                        raise ExpressionError("The second argument to TOP() must be a numeric integer limit, e.g. TOP(RET_1M, 50)")
                if func_name == "RANK":
                    if len(node.args) < 1:
                        raise ExpressionError("RANK() requires 1 argument: RANK(variable)")

            if isinstance(node, ast.Name):
                var_upper = node.id.upper()
                if var_upper in ("TRUE", "FALSE", "NONE"):
                    continue
                # If function name, ignore here
                if var_upper in allowed_functions:
                    continue

                if var_upper not in VARIABLE_CATALOG and var_upper not in ALIAS_CATALOG:
                    # Check for general Cn or Vn pattern (e.g. C3, V2)
                    lag_match = re.match(r'^([COHLV])(\d+)$', var_upper)
                    if lag_match:
                        # Auto-permit common lag notations
                        used_variables.add(var_upper)
                        has_lags = True
                        continue
                    raise ExpressionError(f"Unknown variable '{node.id}'. Check variable reference for valid symbols.")

                used_variables.add(var_upper)
                if var_upper in VARIABLE_CATALOG and VARIABLE_CATALOG[var_upper].get("is_lag"):
                    has_lags = True

        used_variables.update(used_aliases)
        return tree, used_variables, has_lags

    @classmethod
    def get_proj_rvol_sql(cls, table_alias: str = "b", as_of: Optional[datetime.datetime] = None) -> str:
        """
        Returns the SQL expression for Projected RVOL using the U-shaped intraday
        volume curve during regular market hours on today's session date, and 1.0
        for historical dates or outside regular market hours.
        Uses 20-day MA baseline (falling back to 50d MA if 20d MA is null).
        """
        frac = get_intraday_volume_fraction(as_of=as_of)
        base_vol_sql = f"COALESCE({table_alias}.vol_20d_ma, {table_alias}.vol_50d_ma)"
        if frac < 1.0:
            today_et = get_current_et_date_str(as_of=as_of)
            return (
                f"ROUND({table_alias}.volume / NULLIF({base_vol_sql} * "
                f"(CASE WHEN {table_alias}.date = CAST('{today_et}' AS DATE) THEN {frac} ELSE 1.0 END), 0), 2)"
            )
        return f"ROUND({table_alias}.volume / NULLIF({base_vol_sql}, 0), 2)"

    @classmethod
    def get_variable_sql(
        cls,
        var_name: str,
        table_alias: str = "b",
        as_of: Optional[datetime.datetime] = None,
        profile_alias: Optional[str] = None
    ) -> str:
        """Resolves a variable name from VARIABLE_CATALOG to its DuckDB SQL expression."""
        var_upper = var_name.upper()
        if var_upper == "PROJ_RVOL":
            return cls.get_proj_rvol_sql(table_alias=table_alias, as_of=as_of)
        meta = VARIABLE_CATALOG[var_upper]
        sql_expr = meta["sql"]
        if table_alias != "b":
            sql_expr = re.sub(r'\bb\.', f"{table_alias}.", sql_expr)
        return sql_expr

    @classmethod
    def transpile_to_sql(
        cls,
        expr: str,
        table_alias: str = "b",
        as_of: Optional[datetime.datetime] = None,
        profile_alias: Optional[str] = None
    ) -> Tuple[str, Set[str], bool, Optional[str], Optional[int], Optional[str]]:
        """
        Translates a scan expression into valid DuckDB SQL query components.
        Supports optional trailing 'ORDER BY <var> [ASC|DESC]' and 'LIMIT <N>',
        as well as window ranking functions like TOP(var, N) which are routed to QUALIFY.

        Returns: (where_sql, used_variables, has_lags, order_by_sql, limit_count, qualify_sql)
        """
        order_by_sql: Optional[str] = None
        limit_count: Optional[int] = None
        order_by_vars: Set[str] = set()

        trailing_pattern = re.compile(
            r'\s+(ORDER\s+BY\s+[A-Za-z0-9_]+(?:\s+(?:ASC|DESC))?(?:\s+LIMIT\s+\d+)?|LIMIT\s+\d+)\s*$',
            re.IGNORECASE
        )
        m = trailing_pattern.search(expr)
        if m:
            clause = m.group(1)
            core_expr = expr[:m.start()].strip()
            order_match = re.search(r'ORDER\s+BY\s+([A-Za-z0-9_]+)(?:\s+(ASC|DESC))?', clause, re.IGNORECASE)
            limit_match = re.search(r'LIMIT\s+(\d+)', clause, re.IGNORECASE)
            if order_match:
                order_var = order_match.group(1).upper()
                order_dir = order_match.group(2).upper() if order_match.group(2) else "DESC"
                if order_var in VARIABLE_CATALOG:
                    col_sql = cls.get_variable_sql(
                        order_var, table_alias=table_alias, as_of=as_of, profile_alias=profile_alias
                    )
                    order_by_sql = f"{col_sql} {order_dir}"
                    order_by_vars.add(order_var)
                elif order_var in ALIAS_CATALOG:
                    col_sql = cls.get_alias_sql(order_var, table_alias=table_alias)
                    order_by_sql = f"{col_sql} {order_dir}"
                    order_by_vars.add(order_var)
                else:
                    raise ExpressionError(f"Unknown variable in ORDER BY: '{order_var}'. Check variable catalog.")
            if limit_match:
                limit_count = int(limit_match.group(1))
        else:
            core_expr = expr.strip()

        expanded_expr, used_aliases = cls.expand_aliases(core_expr)
        tree, used_variables, has_lags = cls.validate_and_parse(expanded_expr)
        used_variables.update(used_aliases)
        used_variables.update(order_by_vars)
        if not has_lags and any(VARIABLE_CATALOG.get(v, {}).get("is_lag", False) for v in order_by_vars):
            has_lags = True

        def _node_to_sql(node: ast.AST) -> str:
            if isinstance(node, ast.Expression):
                return _node_to_sql(node.body)

            if isinstance(node, ast.BoolOp):
                op_str = " AND " if isinstance(node.op, ast.And) else " OR "
                parts = [_node_to_sql(val) for val in node.values]
                return f"({op_str.join(parts)})"

            if isinstance(node, ast.UnaryOp):
                if isinstance(node.op, ast.Not):
                    operand_sql = _node_to_sql(node.operand)
                    return f"(NOT ({operand_sql}))"
                if isinstance(node.op, ast.USub):
                    return f"(-{_node_to_sql(node.operand)})"
                if isinstance(node.op, ast.UAdd):
                    return _node_to_sql(node.operand)

            if isinstance(node, ast.BinOp):
                left_sql = _node_to_sql(node.left)
                right_sql = _node_to_sql(node.right)
                op_map = {
                    ast.Add: "+",
                    ast.Sub: "-",
                    ast.Mult: "*",
                    ast.Div: "/",
                    ast.Mod: "%",
                    ast.Pow: "^"
                }
                op_symbol = op_map.get(type(node.op), "+")
                return f"({left_sql} {op_symbol} {right_sql})"

            if isinstance(node, ast.Compare):
                # Chain comparisons if any, e.g. 5 <= C <= 20
                left_sql = _node_to_sql(node.left)
                cmp_parts = []
                prev_operand = left_sql
                for op, comparator in zip(node.ops, node.comparators):
                    curr_operand = _node_to_sql(comparator)
                    op_symbol = {
                        ast.Eq: "=",
                        ast.NotEq: "!=",
                        ast.Lt: "<",
                        ast.LtE: "<=",
                        ast.Gt: ">",
                        ast.GtE: ">=",
                        ast.Is: "IS",
                        ast.IsNot: "IS NOT"
                    }.get(type(op), "=")
                    cmp_parts.append(f"{prev_operand} {op_symbol} {curr_operand}")
                    prev_operand = curr_operand
                if len(cmp_parts) == 1:
                    return f"({cmp_parts[0]})"
                return f"({' AND '.join(cmp_parts)})"

            if isinstance(node, ast.Constant):
                if isinstance(node.value, bool):
                    return "true" if node.value else "false"
                if isinstance(node.value, (int, float)):
                    return str(node.value)
                if isinstance(node.value, str):
                    clean_str = node.value.replace("'", "''")
                    return f"'{clean_str}'"
                if node.value is None:
                    return "NULL"
                return str(node.value)

            if isinstance(node, ast.Name):
                var_upper = node.id.upper()
                if var_upper == "TRUE": return "true"
                if var_upper == "FALSE": return "false"
                if var_upper == "NULL": return "NULL"

                meta = VARIABLE_CATALOG.get(var_upper)
                if meta:
                    return cls.get_variable_sql(
                        var_upper, table_alias=table_alias, as_of=as_of, profile_alias=profile_alias
                    )

                if var_upper in ALIAS_CATALOG:
                    return cls.get_alias_sql(var_upper, table_alias=table_alias)

                # Check general lag variable e.g. C3, V2
                lag_match = re.match(r'^([COHLV])(\d+)$', var_upper)
                if lag_match:
                    col_char = lag_match.group(1)
                    lag_num = lag_match.group(2)
                    col_name = {"C": "close", "O": "open", "H": "high", "L": "low", "V": "volume"}.get(col_char, "close")
                    return f"{table_alias}.lag_{col_char.lower()}{lag_num}"

                raise ExpressionError(f"Unmapped variable: {node.id}")

            if isinstance(node, ast.Call):
                func_name = node.func.id.upper() if isinstance(node.func, ast.Name) else ""
                if func_name == "TOP":
                    if not isinstance(node.args[0], ast.Name):
                        raise ExpressionError("First argument of TOP() must be a variable, e.g. TOP(RET_1M, 50)")
                    v_name = node.args[0].id.upper()
                    if v_name not in VARIABLE_CATALOG:
                        raise ExpressionError(f"Unknown variable in TOP(): '{node.args[0].id}'")
                    used_variables.add(v_name)
                    v_sql = cls.get_variable_sql(
                        v_name, table_alias=table_alias, as_of=as_of, profile_alias=profile_alias
                    )
                    n_val = int(node.args[1].value)
                    direction = "DESC"
                    if len(node.args) >= 3 and isinstance(node.args[2], ast.Constant) and str(node.args[2].value).upper() == "ASC":
                        direction = "ASC"
                    return f"(DENSE_RANK() OVER (ORDER BY {v_sql} {direction} NULLS LAST) <= {n_val})"

                if func_name == "RANK":
                    if not isinstance(node.args[0], ast.Name):
                        raise ExpressionError("Argument of RANK() must be a variable, e.g. RANK(RET_1M)")
                    v_name = node.args[0].id.upper()
                    if v_name not in VARIABLE_CATALOG:
                        raise ExpressionError(f"Unknown variable in RANK(): '{node.args[0].id}'")
                    used_variables.add(v_name)
                    v_sql = cls.get_variable_sql(
                        v_name, table_alias=table_alias, as_of=as_of, profile_alias=profile_alias
                    )
                    direction = "DESC"
                    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and str(node.args[1].value).upper() == "ASC":
                        direction = "ASC"
                    return f"(DENSE_RANK() OVER (ORDER BY {v_sql} {direction} NULLS LAST))"

                args_sql = [_node_to_sql(arg) for arg in node.args]
                if func_name in ("MAX", "GREATEST"):
                    return f"GREATEST({', '.join(args_sql)})"
                if func_name in ("MIN", "LEAST"):
                    return f"LEAST({', '.join(args_sql)})"
                if func_name == "ABS":
                    return f"ABS({args_sql[0]})"
                if func_name == "COALESCE":
                    return f"COALESCE({', '.join(args_sql)})"
                return f"{func_name}({', '.join(args_sql)})"

            raise ExpressionError(f"Unsupported expression node: {type(node).__name__}")

        def _has_window_function(n: ast.AST) -> bool:
            for sub in ast.walk(n):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    if sub.func.id.upper() in ("TOP", "RANK"):
                        return True
            return False

        if _has_window_function(tree):
            body = tree.body
            if isinstance(body, ast.BoolOp) and isinstance(body.op, ast.And):
                where_nodes = [v for v in body.values if not _has_window_function(v)]
                qualify_nodes = [v for v in body.values if _has_window_function(v)]
                where_sql = " AND ".join([_node_to_sql(n) for n in where_nodes]) if where_nodes else "true"
                qualify_sql = " AND ".join([_node_to_sql(n) for n in qualify_nodes]) if qualify_nodes else None
            else:
                where_sql = "true"
                qualify_sql = _node_to_sql(body)
        else:
            where_sql = _node_to_sql(tree.body)
            qualify_sql = None

        return where_sql, used_variables, has_lags, order_by_sql, limit_count, qualify_sql

    @classmethod
    def validate(cls, expr: str) -> Dict[str, Any]:
        """
        Comprehensive validation utility for API endpoints.
        Returns a dictionary suitable for JSON serialization.
        """
        try:
            where_sql, vars_used, has_lags, order_by_sql, limit_count, qualify_sql = cls.transpile_to_sql(expr)
            return {
                "valid": True,
                "error": None,
                "sql": where_sql,
                "qualify_sql": qualify_sql,
                "order_by_sql": order_by_sql,
                "limit": limit_count,
                "variables": sorted(list(vars_used)),
                "has_lags": has_lags
            }
        except Exception as e:
            return {
                "valid": False,
                "error": str(e),
                "sql": None,
                "qualify_sql": None,
                "order_by_sql": None,
                "limit": None,
                "variables": [],
                "has_lags": False
            }

