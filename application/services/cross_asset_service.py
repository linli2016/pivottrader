import time
import threading
import logging
import copy
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict, Any, Optional
import requests
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

DEFAULT_BASE_ASSETS: List[Dict[str, Any]] = [
    # 1. EQUITIES
    {"symbol": "SPY", "name": "S&P 500 ETF", "category": "EQUITIES", "price": 761.69, "change_pct": -0.12, "format": "price"},
    {"symbol": "QQQ", "name": "Nasdaq 100 ETF", "category": "EQUITIES", "price": 721.45, "change_pct": 0.63, "format": "price"},
    {"symbol": "IWM", "name": "Russell 2000 ETF", "category": "EQUITIES", "price": 284.10, "change_pct": -0.47, "format": "price"},
    {"symbol": "DIA", "name": "Dow Jones 30 ETF", "category": "EQUITIES", "price": 515.88, "change_pct": -0.48, "format": "price"},
    # 2. RATES
    {"symbol": "US10Y", "name": "10-Year Treasury Yield", "category": "RATES", "price": 5.00, "change_pct": 1.03, "format": "yield_pct"},
    {"symbol": "2S10S", "name": "10Y-2Y Yield Curve Spread", "category": "RATES", "price": "27bp", "change_pct": None, "format": "text"},
    {"symbol": "IEF", "name": "7-10 Year Treasury Bond ETF", "category": "RATES", "price": 90.80, "change_pct": -0.49, "format": "price"},
    # 3. CREDIT
    {"symbol": "HYG", "name": "High Yield Corporate Bond ETF", "category": "CREDIT", "price": 78.53, "change_pct": -0.24, "format": "price"},
    {"symbol": "HY OAS", "name": "High Yield Option-Adjusted Spread", "category": "CREDIT", "price": "270bp", "change_pct": None, "format": "text"},
    # 4. FX + COMM
    {"symbol": "DXY", "name": "US Dollar Index", "category": "FX + COMM", "price": 99.94, "change_pct": 0.01, "format": "index"},
    {"symbol": "WTI", "name": "WTI Crude Oil ($/bbl)", "category": "FX + COMM", "price": 93.79, "change_pct": -2.38, "format": "price"},
    {"symbol": "GOLD", "name": "Gold Spot / Futures ($/oz)", "category": "FX + COMM", "price": 4415.9, "change_pct": -0.20, "format": "price_comma"},
    {"symbol": "CU/AU", "name": "Copper / Gold Growth Ratio", "category": "FX + COMM", "price": 0.00149, "change_pct": -0.14, "format": "ratio_5dec"},
    # 5. VOLATILITY
    {"symbol": "VIX", "name": "CBOE Volatility Index", "category": "VOLATILITY", "price": 14.81, "change_pct": -4.08, "format": "index"},
    {"symbol": "MOVE", "name": "ICE BofA Bond Volatility Index", "category": "VOLATILITY", "price": 80.6, "change_pct": 5.80, "format": "index"},
    # 6. CRYPTO
    {"symbol": "BTC", "name": "Bitcoin ($)", "category": "CRYPTO", "price": 81359, "change_pct": 0.25, "format": "crypto_comma"},
    {"symbol": "ETH", "name": "Ethereum ($)", "category": "CRYPTO", "price": 2673, "change_pct": 1.07, "format": "crypto_comma"},
]

YF_TICKERS = [
    'SPY', 'QQQ', 'IWM', 'DIA',
    '^TNX', 'IEF',
    'HYG',
    'DX-Y.NYB', 'CL=F', 'GC=F', 'HG=F',
    '^VIX', '^MOVE',
    'BTC-USD', 'ETH-USD'
]

YF_MAP = {
    'SPY': 'SPY',
    'QQQ': 'QQQ',
    'IWM': 'IWM',
    'DIA': 'DIA',
    'US10Y': '^TNX',
    'IEF': 'IEF',
    'HYG': 'HYG',
    'DXY': 'DX-Y.NYB',
    'WTI': 'CL=F',
    'GOLD': 'GC=F',
    'VIX': '^VIX',
    'MOVE': '^MOVE',
    'BTC': 'BTC-USD',
    'ETH': 'ETH-USD'
}

FRED_HEADERS = {
    'User-Agent': 'curl/8.7.1'
}


class CrossAssetService:
    def __init__(self, cache_ttl_seconds: int = 300):
        self._cache_ttl = cache_ttl_seconds
        self._cache_data: Optional[List[Dict[str, Any]]] = None
        self._cache_timestamp: float = 0.0
        self._lock = threading.Lock()
        self._refreshing = False

    def clear_cache(self):
        """Invalidates the in-memory cross-asset cache."""
        with self._lock:
            self._cache_data = None
            self._cache_timestamp = 0.0

    def get_cached_data(self) -> Optional[List[Dict[str, Any]]]:
        """Returns a copy of cached cross-asset data if present, without network I/O."""
        with self._lock:
            if self._cache_data is not None:
                return copy.deepcopy(self._cache_data)
        return None

    def _fetch_fred_series(self, series_id: str) -> tuple[Optional[float], Optional[float]]:
        """Fetches the latest and previous values from FRED CSV endpoint."""
        url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
        try:
            resp = requests.get(url, headers=FRED_HEADERS, timeout=3)
            if resp.status_code == 200:
                lines = [line.strip() for line in resp.text.split('\n') if line.strip() and not line.strip().endswith('.')]
                if len(lines) >= 2:
                    last_val = float(lines[-1].split(',')[1])
                    prev_val = float(lines[-2].split(',')[1])
                    return last_val, prev_val
                elif len(lines) == 1:
                    last_val = float(lines[-1].split(',')[1])
                    return last_val, None
        except Exception as e:
            logger.warning(f"Error fetching FRED series {series_id}: {e}")
        return None, None

    def _fetch_yahoo_quotes(self) -> Dict[str, Dict[str, Any]]:
        """Fetches live quotes from Yahoo Finance quote endpoint with batch download fallback."""
        results: Dict[str, Dict[str, Any]] = {}

        # 1. Fetch official real-time quotes via Yahoo Finance quote endpoint
        try:
            from yfinance.data import YfData
            dm = YfData()
            all_symbols = list(set(YF_MAP.values()) | {'HG=F', 'GC=F'})
            params = {'symbols': ','.join(all_symbols), 'formatted': 'false'}
            q_data = dm.get_raw_json('https://query1.finance.yahoo.com/v7/finance/quote', params=params)
            if q_data and 'quoteResponse' in q_data:
                quotes_by_sym = {q['symbol']: q for q in q_data['quoteResponse'].get('result', []) if 'symbol' in q}
                for asset_sym, yf_sym in YF_MAP.items():
                    if yf_sym in quotes_by_sym:
                        q = quotes_by_sym[yf_sym]
                        price = q.get('regularMarketPrice')
                        chg_pct = q.get('regularMarketChangePercent')
                        if price is not None:
                            results[asset_sym] = {
                                'price': float(price),
                                'change_pct': round(float(chg_pct), 2) if chg_pct is not None else 0.0
                            }

                # Calculate Copper / Gold ratio: HG=F / GC=F
                if 'HG=F' in quotes_by_sym and 'GC=F' in quotes_by_sym:
                    cu_q = quotes_by_sym['HG=F']
                    au_q = quotes_by_sym['GC=F']
                    cu_price = cu_q.get('regularMarketPrice')
                    au_price = au_q.get('regularMarketPrice')
                    cu_prev = cu_q.get('regularMarketPreviousClose')
                    au_prev = au_q.get('regularMarketPreviousClose')
                    if cu_price and au_price and cu_price > 0 and au_price > 0:
                        ratio_curr = float(cu_price / au_price)
                        ratio_prev = float(cu_prev / au_prev) if cu_prev and au_prev and au_prev > 0 else ratio_curr
                        ratio_pct = round(((ratio_curr - ratio_prev) / ratio_prev) * 100, 2) if ratio_prev > 0 else 0.0
                        results['CU/AU'] = {
                            'price': round(ratio_curr, 5),
                            'change_pct': ratio_pct
                        }
        except Exception as e:
            logger.warning(f"Error fetching live quotes from quote endpoint: {e}")

        # Fallback to yf.download only for YF_MAP symbols missing from quote endpoint
        missing_syms = [yf_sym for asset_sym, yf_sym in YF_MAP.items() if asset_sym not in results]
        if missing_syms:
            try:
                df = yf.download(missing_syms, period='5d', progress=False, timeout=5)
                if df is not None and not df.empty:
                    close_df = df['Close'] if 'Close' in df.columns else df
                    for asset_sym, yf_sym in YF_MAP.items():
                        if asset_sym not in results and yf_sym in close_df.columns:
                            series = close_df[yf_sym].dropna()
                            if len(series) >= 2:
                                c = float(series.iloc[-1])
                                p = float(series.iloc[-2])
                                pct = round(((c - p) / p) * 100, 2) if p > 0 else 0.0
                                results[asset_sym] = {"price": c, "change_pct": pct}
                            elif len(series) == 1:
                                c = float(series.iloc[-1])
                                results[asset_sym] = {"price": c, "change_pct": 0.0}
            except Exception as e:
                logger.warning(f"Error in Yahoo Finance cross-asset batch download fallback: {e}")

        return results

    def _fetch_live_quotes(self) -> Dict[str, Dict[str, Any]]:
        """Batch downloads latest quotes via Yahoo Finance and FRED in parallel."""
        results: Dict[str, Dict[str, Any]] = {}

        with ThreadPoolExecutor(max_workers=3) as executor:
            fut_yf = executor.submit(self._fetch_yahoo_quotes)
            fut_hy = executor.submit(self._fetch_fred_series, 'BAMLH0A0HYM2')
            fut_spread = executor.submit(self._fetch_fred_series, 'T10Y2Y')

            try:
                results.update(fut_yf.result())
            except Exception as e:
                logger.warning(f"Error in Yahoo quotes future: {e}")

            try:
                hy_last, hy_prev = fut_hy.result()
                if hy_last is not None:
                    pct = round(((hy_last - hy_prev) / hy_prev) * 100, 2) if hy_prev and hy_prev > 0 else None
                    results['HY OAS'] = {
                        "price": f"{int(round(hy_last * 100))}bp",
                        "change_pct": pct
                    }
            except Exception as e:
                logger.warning(f"Error in HY OAS future: {e}")

            try:
                spread_last, spread_prev = fut_spread.result()
                if spread_last is not None:
                    pct = round(((spread_last - spread_prev) / abs(spread_prev)) * 100, 2) if spread_prev and spread_prev != 0 else None
                    results['2S10S'] = {
                        "price": f"{int(round(spread_last * 100))}bp",
                        "change_pct": pct
                    }
            except Exception as e:
                logger.warning(f"Error in 2S10S future: {e}")

        return results

    def _build_assets(self, live_quotes: Dict[str, Dict[str, Any]], db_prices: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Merges live quotes and local DuckDB prices into formatted asset list."""
        assets = copy.deepcopy(DEFAULT_BASE_ASSETS)
        for item in assets:
            sym = item["symbol"]

            # Prioritize live quotes
            if sym in live_quotes:
                q = live_quotes[sym]
                item["price"] = q["price"]
                item["change_pct"] = q["change_pct"]
            elif sym in db_prices:
                db_data = db_prices[sym]
                item["price"] = db_data["price"]
                if db_data["change_pct"] is not None:
                    item["change_pct"] = db_data["change_pct"]

            # Always prefer local DuckDB daily_bars for US equity benchmarks (SPY, QQQ, IWM, DIA)
            # when DuckDB has been synced with today's or a newer session, or when live_quotes failed
            # due to Yahoo rate limits.
            if sym in ("SPY", "QQQ", "IWM", "DIA") and sym in db_prices:
                db_data = db_prices[sym]
                if sym not in live_quotes or db_data.get("is_latest_session"):
                    item["price"] = db_data["price"]
                    if db_data["change_pct"] is not None:
                        item["change_pct"] = db_data["change_pct"]

            # Formatting rounding
            if isinstance(item["price"], (int, float)):
                if item["format"] == "price":
                    item["price"] = round(item["price"], 2)
                elif item["format"] == "yield_pct":
                    item["price"] = round(item["price"], 2)
                elif item["format"] == "index":
                    item["price"] = round(item["price"], 2)
                elif item["format"] == "price_comma":
                    item["price"] = round(item["price"], 1)
                elif item["format"] == "crypto_comma":
                    item["price"] = round(item["price"], 0)
                elif item["format"] == "ratio_5dec":
                    item["price"] = round(item["price"], 5)

        return assets

    def _trigger_background_refresh(self):
        """Starts a single background daemon thread to refresh live quotes without blocking callers."""
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True

        def _worker():
            try:
                live_quotes = {}
                try:
                    live_quotes = self._fetch_live_quotes()
                except Exception as e:
                    logger.warning(f"Background cross-asset live fetch error: {e}")

                db_prices = {}
                try:
                    db_prices = self._query_duckdb_prices(conn=None)
                except Exception as e:
                    logger.warning(f"Background cross-asset DuckDB error: {e}")

                assets = self._build_assets(live_quotes, db_prices)
                with self._lock:
                    self._cache_data = copy.deepcopy(assets)
                    self._cache_timestamp = time.time()
            finally:
                with self._lock:
                    self._refreshing = False

        threading.Thread(target=_worker, name="cross-asset-refresh", daemon=True).start()

    def get_cross_asset_data(
        self,
        conn=None,
        as_of_date: Optional[str] = None,
        force_refresh: bool = False,
        non_blocking: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Returns dynamic cross-asset macro market instruments across Equities, Rates, Credit, FX/Comm, Volatility, and Crypto.
        Uses in-memory caching with TTL for live quotes, with robust fallback to DuckDB and static defaults.
        When non_blocking=True, returns immediately from cache or DuckDB+defaults and refreshes live quotes in the background.
        """
        # Historical as_of_date handling
        if as_of_date:
            return self._get_historical_cross_asset_data(conn=conn, as_of_date=as_of_date)

        now = time.time()
        with self._lock:
            if not force_refresh and self._cache_data is not None and (now - self._cache_timestamp < self._cache_ttl):
                return copy.deepcopy(self._cache_data)
            stale_cache = copy.deepcopy(self._cache_data) if self._cache_data is not None else None

        if non_blocking:
            self._trigger_background_refresh()
            if stale_cache is not None:
                return stale_cache
            db_prices = {}
            try:
                db_prices = self._query_duckdb_prices(conn=conn)
            except Exception as e:
                logger.warning(f"Error querying DuckDB prices: {e}")
            return self._build_assets({}, db_prices)

        # Build fresh snapshot synchronously
        live_quotes = {}
        try:
            live_quotes = self._fetch_live_quotes()
        except Exception as e:
            logger.warning(f"Error fetching live quotes: {e}")

        # Check DuckDB if any local benchmark tickers are newer or available
        db_prices = {}
        try:
            db_prices = self._query_duckdb_prices(conn=conn)
        except Exception as e:
            logger.warning(f"Error querying DuckDB prices: {e}")

        assets = self._build_assets(live_quotes, db_prices)

        # Update cache
        with self._lock:
            self._cache_data = copy.deepcopy(assets)
            self._cache_timestamp = time.time()

        return assets

    def _query_duckdb_prices(self, conn=None, as_of_date: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """Queries local DuckDB daily_bars for benchmark ETF prices."""
        db_symbols = ['SPY', 'QQQ', 'IWM', 'DIA', 'HYG', 'IEF', 'TLT', 'GLD', 'USO', 'UUP']
        queried: Dict[str, Dict[str, Any]] = {}
        should_close = False
        try:
            if conn is None:
                from application.services.database import db_service
                conn = db_service.get_read_only_conn()
                should_close = True

            sym_tuple = "('" + "', '".join(db_symbols) + "')"
            date_filter = f"AND date <= '{as_of_date}'" if as_of_date else "AND date <= CURRENT_DATE"
            sql = f"""
                WITH max_db AS (
                    SELECT MAX(date) as max_dt FROM daily_bars WHERE 1=1 {date_filter}
                ),
                recent AS (
                    SELECT 
                        symbol,
                        date,
                        close,
                        LAG(close, 1) OVER (PARTITION BY symbol ORDER BY date) as prev_close,
                        ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                    FROM daily_bars
                    WHERE symbol IN {sym_tuple} {date_filter}
                )
                SELECT r.symbol, r.close, r.prev_close, (r.date = m.max_dt) as is_latest_session
                FROM recent r, max_db m
                WHERE r.rn = 1
            """
            rows = conn.execute(sql).fetchall()
            for sym, close, prev, is_latest in rows:
                pct = None
                if prev and prev > 0:
                    pct = round(((close - prev) / prev) * 100, 2)
                queried[sym] = {
                    "price": round(close, 2),
                    "change_pct": pct,
                    "is_latest_session": bool(is_latest)
                }
        except Exception as e:
            logger.warning(f"Error querying DuckDB for cross-asset symbols: {e}")
        finally:
            if should_close and conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        return queried

    def _get_historical_cross_asset_data(self, conn=None, as_of_date: str = "") -> List[Dict[str, Any]]:
        """Returns cross-asset data for historical as-of dates."""
        assets = copy.deepcopy(DEFAULT_BASE_ASSETS)
        db_prices = self._query_duckdb_prices(conn=conn, as_of_date=as_of_date)
        for item in assets:
            sym = item["symbol"]
            if sym in db_prices:
                db_data = db_prices[sym]
                item["price"] = db_data["price"]
                if db_data["change_pct"] is not None:
                    item["change_pct"] = db_data["change_pct"]
        return assets


cross_asset_service = CrossAssetService()
