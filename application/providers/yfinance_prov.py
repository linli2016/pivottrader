import time
import datetime
import requests
import sys
import math
import pandas as pd
import yfinance as yf
from typing import List, Dict, Any, Optional
from application.providers.base import AbstractDataProvider
from application.services.taxonomy import get_tactical_sector

def _calculate_easter(year: int) -> datetime.date:
    """Computes Easter Sunday for a given year using Butcher's algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return datetime.date(year, month, day)

def get_us_market_holidays(year: int) -> set:
    """Returns official NYSE/NASDAQ stock market holidays for a given year."""
    import datetime
    holidays = set()

    # 1. New Year's Day (Jan 1)
    nyd = datetime.date(year, 1, 1)
    if nyd.weekday() == 6:  # Sunday -> Monday
        holidays.add(datetime.date(year, 1, 2))
    elif nyd.weekday() != 5:  # If not Saturday
        holidays.add(nyd)

    # 2. Martin Luther King Jr. Day (Third Monday of January)
    first_jan = datetime.date(year, 1, 1)
    first_mon = first_jan + datetime.timedelta(days=(0 - first_jan.weekday()) % 7)
    holidays.add(first_mon + datetime.timedelta(days=14))

    # 3. Washington's Birthday / Presidents' Day (Third Monday of February)
    first_feb = datetime.date(year, 2, 1)
    first_mon_feb = first_feb + datetime.timedelta(days=(0 - first_feb.weekday()) % 7)
    holidays.add(first_mon_feb + datetime.timedelta(days=14))

    # 4. Good Friday (Friday before Easter)
    easter = _calculate_easter(year)
    holidays.add(easter - datetime.timedelta(days=2))

    # 5. Memorial Day (Last Monday of May)
    last_may = datetime.date(year, 5, 31)
    memorial_day = last_may - datetime.timedelta(days=(last_may.weekday() - 0) % 7)
    holidays.add(memorial_day)

    # 6. Juneteenth National Independence Day (June 19, since 2021)
    if year >= 2021:
        jt = datetime.date(year, 6, 19)
        if jt.weekday() == 5:
            holidays.add(datetime.date(year, 6, 18))
        elif jt.weekday() == 6:
            holidays.add(datetime.date(year, 6, 20))
        else:
            holidays.add(jt)

    # 7. Independence Day (July 4)
    july4 = datetime.date(year, 7, 4)
    if july4.weekday() == 5:
        holidays.add(datetime.date(year, 7, 3))
    elif july4.weekday() == 6:
        holidays.add(datetime.date(year, 7, 5))
    else:
        holidays.add(july4)

    # 8. Labor Day (First Monday of September)
    first_sep = datetime.date(year, 9, 1)
    labor_day = first_sep + datetime.timedelta(days=(0 - first_sep.weekday()) % 7)
    holidays.add(labor_day)

    # 9. Thanksgiving Day (Fourth Thursday of November)
    first_nov = datetime.date(year, 11, 1)
    first_thu_nov = first_nov + datetime.timedelta(days=(3 - first_nov.weekday()) % 7)
    holidays.add(first_thu_nov + datetime.timedelta(days=21))

    # 10. Christmas Day (Dec 25)
    xmas = datetime.date(year, 12, 25)
    if xmas.weekday() == 5:
        holidays.add(datetime.date(year, 12, 24))
    elif xmas.weekday() == 6:
        holidays.add(datetime.date(year, 12, 26))
    else:
        holidays.add(xmas)

    return holidays

def is_us_market_holiday(d: datetime.date) -> bool:
    """Checks if date is an official US stock market holiday."""
    return d in get_us_market_holidays(d.year)

def get_next_trading_day(d: datetime.date) -> datetime.date:
    """Returns next active US stock market trading day (skipping weekends and market holidays)."""
    import datetime
    cur = d + datetime.timedelta(days=1)
    while cur.weekday() in (5, 6) or is_us_market_holiday(cur):
        cur += datetime.timedelta(days=1)
    return cur

def get_previous_trading_day(d: datetime.date) -> datetime.date:
    """Returns most recent active US stock market trading day before date."""
    import datetime
    cur = d - datetime.timedelta(days=1)
    while cur.weekday() in (5, 6) or is_us_market_holiday(cur):
        cur -= datetime.timedelta(days=1)
    return cur

class YFinanceProvider(AbstractDataProvider):
    def connect(self) -> None:
        """No persistent connection required for yfinance."""
        pass

    def disconnect(self) -> None:
        """No connection cleanup required for yfinance."""
        pass

    def fetch_universe(self) -> List[Dict[str, Any]]:
        """Downloads full active lists of NYSE and NASDAQ issues from github mirror."""
        nyse_url = "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nyse/nyse_full_tickers.json"
        nasdaq_url = "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nasdaq/nasdaq_full_tickers.json"
        
        tickers = []
        
        def get_and_clean(url: str, exchange: str) -> List[Dict[str, Any]]:
            try:
                headers = {"User-Agent": "Mozilla/5.0"}
                r = requests.get(url, headers=headers, timeout=15)
                r.raise_for_status()
                data = r.json()
                
                clean_data = []
                for item in data:
                    sym = item.get("symbol", "").strip()
                    name = item.get("name", "").strip()
                    sector = item.get("sector", "") or ""
                    industry = item.get("industry", "") or ""
                    
                    # 1. Ticker string format filters (exclude preferreds, warrants, class suffixes)
                    if not sym.isalpha() or len(sym) > 4:
                        continue
                        
                    # 2. Heuristic ETF filters
                    if any(term in name.upper() for term in ["ETF", "ETN", "EXCHANGE TRADED", "EXCHANGE-TRADED", "FUND", "TRUST", "INDEX"]):
                        continue
                    if "ETFS" in sector.upper() or "EXCHANGE TRADED FUNDS" in sector.upper():
                        continue
                    if "ETFS" in industry.upper() or "EXCHANGE TRADED FUNDS" in industry.upper():
                        continue
                        
                    # 3. Heuristic ADR filters
                    if any(term in name.upper() for term in ["ADR", "SPONS ADR", "SPONS. ADR", "DEPOSITARY", "DEPOSITORY", "RECEIPT"]):
                        continue
                        
                    # 4. Heuristic SPAC filters (use word boundary for SPAC so 'SPACE' / 'AEROSPACE' companies like ASTS are not excluded)
                    name_upper = name.upper()
                    if any(term in name_upper for term in ["ACQUISITION CORP", "ACQUISITION CORP.", "BLANK CHECK", "ACQUISITION II"]) or " SPAC " in f" {name_upper} ":
                        continue

                    mc_val = None
                    mc_str = item.get("marketCap", "")
                    if mc_str:
                        try:
                            v = float(mc_str)
                            if v > 0:
                                mc_val = v
                        except Exception:
                            pass
                        
                    clean_data.append({
                        "symbol": sym,
                        "exchange": exchange,
                        "name": name,
                        "asset_type": "Common Stock",
                        "active": True,
                        "sector": get_tactical_sector(industry),
                        "industry": industry,
                        "market_cap": mc_val
                    })
                return clean_data
            except Exception as e:
                print(f"Warning: Failed to fetch {exchange} universe from mirror: {e}")
                return []

        tickers.extend(get_and_clean(nyse_url, "NYSE"))
        tickers.extend(get_and_clean(nasdaq_url, "NASDAQ"))
        
        # Add Sector & Industry Benchmark ETFs
        sector_etfs = [
            {"symbol": "XLK", "exchange": "NYSE", "name": "Technology Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Technology", "industry": "Technology ETF"},
            {"symbol": "XLF", "exchange": "NYSE", "name": "Financial Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Financials", "industry": "Financials ETF"},
            {"symbol": "XLV", "exchange": "NYSE", "name": "Health Care Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Health Care", "industry": "Health Care ETF"},
            {"symbol": "XLY", "exchange": "NYSE", "name": "Consumer Discretionary SPDR", "asset_type": "ETF", "active": True, "sector": "Consumer Discretionary", "industry": "Consumer Discretionary ETF"},
            {"symbol": "XLP", "exchange": "NYSE", "name": "Consumer Staples Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Consumer Staples", "industry": "Consumer Staples ETF"},
            {"symbol": "XLE", "exchange": "NYSE", "name": "Energy Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Energy", "industry": "Energy ETF"},
            {"symbol": "XLI", "exchange": "NYSE", "name": "Industrial Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Industrials", "industry": "Industrials ETF"},
            {"symbol": "XLB", "exchange": "NYSE", "name": "Materials Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Basic Materials", "industry": "Basic Materials ETF"},
            {"symbol": "XLU", "exchange": "NYSE", "name": "Utilities Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Utilities", "industry": "Utilities ETF"},
            {"symbol": "XLRE", "exchange": "NYSE", "name": "Real Estate Select Sector SPDR", "asset_type": "ETF", "active": True, "sector": "Real Estate", "industry": "Real Estate ETF"},
            {"symbol": "XLC", "exchange": "NYSE", "name": "Communication Services SPDR", "asset_type": "ETF", "active": True, "sector": "Communication Services", "industry": "Communication Services ETF"},
            {"symbol": "SMH", "exchange": "NASDAQ", "name": "VanEck Semiconductor ETF", "asset_type": "ETF", "active": True, "sector": "Technology", "industry": "Semiconductors ETF"},
            {"symbol": "XBI", "exchange": "NYSE", "name": "SPDR S&P Biotech ETF", "asset_type": "ETF", "active": True, "sector": "Health Care", "industry": "Biotech ETF"},
            {"symbol": "IGV", "exchange": "NYSE", "name": "iShares Tech-Software ETF", "asset_type": "ETF", "active": True, "sector": "Technology", "industry": "Software ETF"},
            {"symbol": "KRE", "exchange": "NYSE", "name": "SPDR S&P Regional Banking ETF", "asset_type": "ETF", "active": True, "sector": "Financials", "industry": "Regional Banking ETF"},
            {"symbol": "XOP", "exchange": "NYSE", "name": "SPDR S&P Oil & Gas Exploration ETF", "asset_type": "ETF", "active": True, "sector": "Energy", "industry": "Oil & Gas ETF"},
            {"symbol": "XRT", "exchange": "NYSE", "name": "SPDR S&P Retail ETF", "asset_type": "ETF", "active": True, "sector": "Consumer Discretionary", "industry": "Retail ETF"},
            {"symbol": "ITB", "exchange": "NYSE", "name": "iShares U.S. Home Construction ETF", "asset_type": "ETF", "active": True, "sector": "Consumer Discretionary", "industry": "Homebuilders ETF"},
            {"symbol": "ITA", "exchange": "NYSE", "name": "iShares U.S. Aerospace & Defense ETF", "asset_type": "ETF", "active": True, "sector": "Industrials", "industry": "Aerospace & Defense ETF"},
            {"symbol": "SPY", "exchange": "NYSE", "name": "SPDR S&P 500 ETF Trust", "asset_type": "ETF", "active": True, "sector": "Market Index", "industry": "S&P 500 ETF"},
            {"symbol": "QQQ", "exchange": "NASDAQ", "name": "Invesco QQQ Trust", "asset_type": "ETF", "active": True, "sector": "Market Index", "industry": "Nasdaq 100 ETF"},
            {"symbol": "IWM", "exchange": "NYSE", "name": "iShares Russell 2000 ETF", "asset_type": "ETF", "active": True, "sector": "Market Index", "industry": "Small Cap ETF"}
        ]
        tickers.extend(sector_etfs)

        # De-duplicate ticker listings
        seen = set()
        unique_tickers = []
        for t in tickers:
            if t["symbol"] not in seen:
                seen.add(t["symbol"])
                unique_tickers.append(t)
                
        return unique_tickers

    @staticmethod
    def _adjust_unadjusted_splits(sym_df: pd.DataFrame, symbol: str = "") -> pd.DataFrame:
        """
        Detects if Yahoo Finance returned unadjusted historical bars for any split event
        (where Yahoo recorded a split ratio but forgot to back-adjust pre-split OHLC prices).
        If detected, back-adjusts pre-split prices (open, high, low, close) and volume.
        Also propagates split ratio to the first post-split bar if the split date row has NaN close,
        so that downstream split detection in incremental pipeline runs remains aware of the split.
        """
        if "stock_splits" not in sym_df.columns or sym_df.empty:
            return sym_df

        splits = sym_df[(sym_df["stock_splits"] > 0) & (sym_df["stock_splits"] != 1.0)]
        if splits.empty:
            return sym_df

        # Sort descending by date so most recent split is evaluated and adjusted first
        for _, s in splits.sort_values(by="date", ascending=False).iterrows():
            s_date = s["date"]
            s_ratio = float(s["stock_splits"])
            if s_ratio <= 0:
                continue

            expected_jump = 1.0 / s_ratio
            pre_mask = (sym_df["date"] < s_date) & sym_df["close"].notna()
            post_mask = (sym_df["date"] >= s_date) & sym_df["close"].notna()

            if pre_mask.any() and post_mask.any():
                pre_close = float(sym_df.loc[pre_mask, "close"].iloc[-1])
                post_close = float(sym_df.loc[post_mask, "close"].iloc[0])
                if pre_close > 0 and post_close > 0:
                    actual_ratio = post_close / pre_close
                    # Compare log-distance to expected split jump vs normal continuous trading (ratio ~ 1.0)
                    dist_to_unadjusted = abs(math.log(actual_ratio) - math.log(expected_jump))
                    dist_to_adjusted = abs(math.log(actual_ratio))

                    if dist_to_unadjusted < dist_to_adjusted and dist_to_unadjusted < 0.6:
                        sym_str = f" [{symbol}]" if symbol else ""
                        print(f"\n[YFinance]{sym_str} Detected unadjusted split on {s_date} (ratio: {s_ratio}, factor: {expected_jump:.2f}). Applying split adjustment...")
                        # Adjust all pre-split bars
                        for col in ["open", "high", "low", "close"]:
                            if col in sym_df.columns:
                                sym_df.loc[sym_df["date"] < s_date, col] *= expected_jump
                        if "volume" in sym_df.columns:
                            sym_df.loc[sym_df["date"] < s_date, "volume"] = (
                                sym_df.loc[sym_df["date"] < s_date, "volume"] * s_ratio
                            ).round()

                        # If the split date bar itself has NaN close (ex-date halt / holiday),
                        # carry the split ratio over to the first valid post-split bar
                        if pd.isna(s["close"]):
                            first_post_idx = sym_df[post_mask].index[0]
                            sym_df.loc[first_post_idx, "stock_splits"] = s_ratio
                    elif pd.isna(s["close"]):
                        # Already adjusted, but split row has NaN close -> propagate to first post-split bar
                        first_post_idx = sym_df[post_mask].index[0]
                        sym_df.loc[first_post_idx, "stock_splits"] = s_ratio
            elif pd.isna(s["close"]) and post_mask.any():
                # Split at the boundary of downloaded range and split row has NaN close
                first_post_idx = sym_df[post_mask].index[0]
                sym_df.loc[first_post_idx, "stock_splits"] = s_ratio

        return sym_df

    def fetch_daily_bars(self, symbols: List[str], start_date: str) -> pd.DataFrame:
        """Fetches historical price bars using multi-threaded batching."""
        if not symbols:
            return pd.DataFrame()
            
        all_bars = []
        batch_size = 100
        
        # Instantiate YfData once outside batch loop to maintain persistent session/cookies
        try:
            from yfinance.data import YfData
            data_mgr = YfData()
        except Exception:
            data_mgr = None

        # Determine market session status and target trading session date
        session_info = self.get_market_session_status()
        session_state = session_info.get("state")  # 'REGULAR', 'POST_MARKET', 'PRE_MARKET', 'CLOSED'
        if session_state == "PRE_MARKET":
            # Regular session for today hasn't opened yet; historical daily bars target the latest completed session
            target_date_str = session_info.get("base_date") or session_info.get("trading_date")
        else:
            target_date_str = session_info.get("target_date") or session_info.get("trading_date")
        target_dt = datetime.date.fromisoformat(target_date_str) if target_date_str else pd.Timestamp.now().date()
        is_market_open = (session_state == "REGULAR")
        is_post_market = (session_state == "POST_MARKET")

        # Lazy-loaded bulk quote cache from TradingView scanner when Yahoo Finance throttles
        tv_bulk_quotes_cache: Optional[Dict[str, Dict[str, Any]]] = None

        def _get_tv_fallback_quotes() -> Dict[str, Dict[str, Any]]:
            nonlocal tv_bulk_quotes_cache
            if tv_bulk_quotes_cache is None:
                try:
                    from application.providers.tradingview_prov import TradingViewScannerProvider
                    tv_bulk_quotes_cache = TradingViewScannerProvider().fetch_bulk_daily_quotes()
                except Exception:
                    tv_bulk_quotes_cache = {}
            return tv_bulk_quotes_cache

        total = len(symbols)
        for i in range(0, len(symbols), batch_size):
            batch = symbols[i:i+batch_size]
            done = min(i + batch_size, total)
            pct = (done / total) * 100
            if sys.stdout.isatty():
                sys.stdout.write(f"\r[YFINANCE] Progress: {done}/{total} ({pct:.1f}%) | Fetching batch starting with {batch[0]:<5}")
                sys.stdout.flush()
            else:
                print(f"[YFINANCE] Progress: {done}/{total} ({pct:.1f}%) | Batch: {batch[0]}", flush=True)
            try:
                # yf.download performs multi-threaded requests
                df = yf.download(batch, start=start_date, group_by='ticker', threads=True, progress=False, actions=True)
                is_multi = hasattr(df.columns, 'levels') and len(df.columns.levels) > 1

                # Identify symbols missing target_dt from yf.download (e.g. post-market chart delay or chart rate-limit)
                def _df_has_target_dt(s_df: pd.DataFrame) -> bool:
                    if s_df is None or s_df.empty or "Close" not in s_df.columns:
                        return False
                    s_clean = s_df.dropna(subset=["Close"])
                    if s_clean.empty:
                        return False
                    if "Date" in s_clean.columns:
                        idx_dates = pd.to_datetime(s_clean["Date"]).dt.date
                    else:
                        idx_dates = pd.to_datetime(s_clean.index).date
                    return (idx_dates == target_dt).any()

                def _batch_missing_target(cur_df: pd.DataFrame, cur_multi: bool) -> List[str]:
                    missing = []
                    for s in batch:
                        if cur_df is None or cur_df.empty:
                            missing.append(s)
                        elif cur_multi:
                            if s not in cur_df.columns.levels[0] or not _df_has_target_dt(cur_df[s]):
                                missing.append(s)
                        else:
                            if not _df_has_target_dt(cur_df):
                                missing.append(s)
                    return missing

                missing_target_syms = _batch_missing_target(df, is_multi)

                # Only hit the v7/finance/quote endpoint if:
                # - market is currently open (need live intraday price override), OR
                # - symbols in the batch are actually missing target_dt from yf.download
                quotes_map: Dict[str, Dict[str, Any]] = {}
                need_quote_syms = batch if is_market_open else missing_target_syms
                last_quote_err = None

                if need_quote_syms:
                    params = {"symbols": ",".join(need_quote_syms), "formatted": "false"}
                    for attempt in range(2):
                        try:
                            if not data_mgr or attempt > 0:
                                from yfinance.data import YfData
                                data_mgr = YfData()
                                if attempt > 0:
                                    try:
                                        with data_mgr._cookie_lock:
                                            data_mgr._crumb = None
                                            data_mgr._cookie = None
                                    except Exception:
                                        pass
                            endpoint = (
                                "https://query1.finance.yahoo.com/v7/finance/quote"
                                if attempt % 2 == 0
                                else "https://query2.finance.yahoo.com/v7/finance/quote"
                            )
                            q_data = data_mgr.get_raw_json(endpoint, params=params)
                            if q_data and "quoteResponse" in q_data:
                                quotes_map = {
                                    q["symbol"]: q
                                    for q in q_data["quoteResponse"].get("result", [])
                                    if "symbol" in q
                                }
                                if quotes_map:
                                    break
                        except Exception as qe:
                            last_quote_err = qe
                            err_str = str(qe).lower()
                            if "rate limit" in err_str or "too many requests" in err_str or "429" in err_str:
                                break
                            if attempt == 0:
                                time.sleep(1.0)

                # If symbols are STILL missing target_dt in both df and quotes_map (e.g. Yahoo rate-limited batch):
                # 1. First check TradingView bulk quote cache (instant, zero Yahoo rate-limit impact)
                still_missing_target = [s for s in missing_target_syms if s not in quotes_map]
                if still_missing_target and (
                    is_market_open
                    or is_post_market
                    or len(still_missing_target) > len(batch) // 2
                    or any(b in still_missing_target for b in ("SPY", "QQQ", "IWM"))
                ):
                    tv_quotes = _get_tv_fallback_quotes()
                    if tv_quotes:
                        for s_sym in list(still_missing_target):
                            if s_sym in tv_quotes:
                                quotes_map[s_sym] = tv_quotes[s_sym]
                        still_missing_target = [s for s in missing_target_syms if s not in quotes_map]

                # 2. If any symbols still remain missing after TV fallback, cool down and retry smaller sub-batches
                if still_missing_target and (
                    is_market_open
                    or is_post_market
                    or len(still_missing_target) > len(batch) // 2
                    or any(b in still_missing_target for b in ("SPY", "QQQ", "IWM"))
                ):
                    is_rate_limited = last_quote_err is not None and (
                        "rate limit" in str(last_quote_err).lower()
                        or "too many requests" in str(last_quote_err).lower()
                        or "429" in str(last_quote_err).lower()
                    )
                    cooldown_sec = 8.0 if is_rate_limited else 2.5
                    print(
                        f"\n[YFINANCE] Notice: Batch {batch[0]} missing {target_dt} bars for {len(still_missing_target)}/{len(batch)} tickers "
                        f"(quote fallback err: {last_quote_err}). Cooling down {cooldown_sec:.1f}s and retrying..."
                    )
                    time.sleep(cooldown_sec)
                    try:
                        from yfinance.data import YfData
                        data_mgr = YfData()
                        with data_mgr._cookie_lock:
                            data_mgr._crumb = None
                            data_mgr._cookie = None
                    except Exception:
                        pass

                    sub_chunk = 25
                    for s_idx in range(0, len(still_missing_target), sub_chunk):
                        sub_syms = still_missing_target[s_idx:s_idx + sub_chunk]
                        try:
                            sub_df = yf.download(sub_syms, start=start_date, group_by='ticker', threads=False, progress=False, actions=True)
                            if sub_df is not None and not sub_df.empty:
                                sub_multi = hasattr(sub_df.columns, 'levels') and len(sub_df.columns.levels) > 1
                                for s_sym in sub_syms:
                                    s_part = sub_df[s_sym] if (sub_multi and s_sym in sub_df.columns.levels[0]) else (sub_df if not sub_multi else pd.DataFrame())
                                    if not s_part.empty and _df_has_target_dt(s_part):
                                        last_row = s_part.dropna(subset=["Close"]).iloc[-1]
                                        quotes_map[s_sym] = {
                                            "symbol": s_sym,
                                            "regularMarketPrice": float(last_row["Close"]),
                                            "regularMarketOpen": float(last_row.get("Open", last_row["Close"])),
                                            "regularMarketDayHigh": float(last_row.get("High", last_row["Close"])),
                                            "regularMarketDayLow": float(last_row.get("Low", last_row["Close"])),
                                            "regularMarketVolume": int(last_row.get("Volume", 0) or 0),
                                        }
                        except Exception:
                            pass
                        time.sleep(1.0)

                # 3. Dedicated v8/finance/chart fallback for benchmark ETFs (SPY, QQQ, IWM) if still missing target_dt
                for b_sym in [s for s in batch if s in ("SPY", "QQQ", "IWM") and s in still_missing_target and s not in quotes_map]:
                    try:
                        chart_url = f"https://query2.finance.yahoo.com/v8/finance/chart/{b_sym}?range=5d&interval=1d"
                        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
                        c_resp = requests.get(chart_url, headers=headers, timeout=6)
                        if c_resp.status_code == 200:
                            c_res = c_resp.json().get("chart", {}).get("result", [])
                            if c_res:
                                meta = c_res[0].get("meta", {})
                                reg_p = meta.get("regularMarketPrice")
                                if reg_p and float(reg_p) > 0:
                                    quotes_map[b_sym] = {
                                        "symbol": b_sym,
                                        "regularMarketPrice": float(reg_p),
                                        "regularMarketOpen": float(meta.get("regularMarketOpen") or reg_p),
                                        "regularMarketDayHigh": float(meta.get("regularMarketDayHigh") or reg_p),
                                        "regularMarketDayLow": float(meta.get("regularMarketDayLow") or reg_p),
                                        "regularMarketVolume": int(meta.get("regularMarketVolume") or 0),
                                    }
                    except Exception:
                        pass

                if df.empty and not quotes_map:
                    continue
                
                # Process batch DataFrame regardless of batch size
                batch_syms = batch

                for sym in batch_syms:
                    if is_multi:
                        if sym not in df.columns.levels[0]:
                            sym_df = pd.DataFrame()
                        else:
                            sym_df = df[sym].copy().reset_index()
                    else:
                        if "Close" not in df.columns:
                            sym_df = pd.DataFrame()
                        else:
                            sym_df = df.copy().reset_index()

                    if not sym_df.empty:
                        sym_df["symbol"] = sym
                        if "Stock Splits" not in sym_df.columns:
                            sym_df["Stock Splits"] = 0.0
                        sym_df = sym_df.rename(columns={
                            "Date": "date", "Open": "open", "High": "high", 
                            "Low": "low", "Close": "close", "Volume": "volume",
                            "Stock Splits": "stock_splits"
                        })
                        sym_df["date"] = pd.to_datetime(sym_df["date"]).dt.date

                        for col in ["open", "high", "low", "close"]:
                            if col in sym_df.columns:
                                sym_df[col] = pd.to_numeric(sym_df[col], errors="coerce").astype(float)

                        if "volume" in sym_df.columns:
                            sym_df["volume"] = pd.to_numeric(sym_df["volume"], errors="coerce").fillna(0)

                        if "stock_splits" in sym_df.columns:
                            sym_df["stock_splits"] = pd.to_numeric(sym_df["stock_splits"], errors="coerce").fillna(0.0).astype(float)

                        # Drop rows with no close price and guarantee non-null OHLC
                        sym_df = sym_df.dropna(subset=["close"])
                        if not sym_df.empty:
                            sym_df["open"] = sym_df["open"].fillna(sym_df["close"])
                            sym_df["high"] = sym_df["high"].fillna(sym_df[["open", "close"]].max(axis=1))
                            sym_df["low"] = sym_df["low"].fillna(sym_df[["open", "close"]].min(axis=1))
                            sym_df["high"] = sym_df[["high", "open", "close"]].max(axis=1)
                            sym_df["low"] = sym_df[["low", "open", "close"]].min(axis=1)

                        sym_df = self._adjust_unadjusted_splits(sym_df, symbol=sym)

                    # Update latest session bar:
                    # - If market is OPEN: always pull latest real-time price
                    # - If market is CLOSED: pull regular close price
                    if sym in quotes_map:
                        q = quotes_map[sym]
                        reg_p = q.get("regularMarketPrice")
                        if reg_p is not None and float(reg_p) > 0:
                            latest_price = float(reg_p)
                            o_val = float(q.get("regularMarketOpen") or latest_price)
                            h_val = float(q.get("regularMarketDayHigh") or max(latest_price, o_val))
                            l_val = float(q.get("regularMarketDayLow") or min(latest_price, o_val))
                            vol_val = int(q.get("regularMarketVolume") or 0)

                            if is_market_open:
                                # Market is OPEN: always set current day bar to latest price
                                has_today = not sym_df.empty and (sym_df["date"] == target_dt).any()
                                if has_today:
                                    t_idx = sym_df.index[sym_df["date"] == target_dt][-1]
                                    sym_df.loc[t_idx, "close"] = latest_price
                                    if pd.isna(sym_df.loc[t_idx, "open"]) or sym_df.loc[t_idx, "open"] == 0:
                                        sym_df.loc[t_idx, "open"] = o_val
                                    curr_h = sym_df.loc[t_idx, "high"]
                                    h_prev = latest_price if (pd.isna(curr_h) or curr_h <= 0) else float(curr_h)
                                    sym_df.loc[t_idx, "high"] = max(h_prev, h_val, latest_price)

                                    curr_l = sym_df.loc[t_idx, "low"]
                                    l_prev = latest_price if (pd.isna(curr_l) or curr_l <= 0) else float(curr_l)
                                    sym_df.loc[t_idx, "low"] = min(l_prev, l_val, latest_price)
                                    sym_df.loc[t_idx, "volume"] = max(int(sym_df.loc[t_idx, "volume"] or 0), vol_val)
                                else:
                                    new_row = pd.DataFrame([{
                                        "symbol": sym,
                                        "date": target_dt,
                                        "open": o_val,
                                        "high": h_val,
                                        "low": l_val,
                                        "close": latest_price,
                                        "volume": vol_val,
                                        "stock_splits": 0.0
                                    }])
                                    sym_df = pd.concat([sym_df, new_row], ignore_index=True)
                            elif is_post_market:
                                # Today's regular session closed: regularMarketPrice is official close price
                                has_today = not sym_df.empty and (sym_df["date"] == target_dt).any()
                                if has_today:
                                    t_idx = sym_df.index[sym_df["date"] == target_dt][-1]
                                    if pd.isna(sym_df.loc[t_idx, "close"]) or sym_df.loc[t_idx, "volume"] == 0:
                                        sym_df.loc[t_idx, "close"] = latest_price
                                        sym_df.loc[t_idx, "open"] = o_val
                                        sym_df.loc[t_idx, "high"] = h_val
                                        sym_df.loc[t_idx, "low"] = l_val
                                        sym_df.loc[t_idx, "volume"] = vol_val
                                else:
                                    new_row = pd.DataFrame([{
                                        "symbol": sym,
                                        "date": target_dt,
                                        "open": o_val,
                                        "high": h_val,
                                        "low": l_val,
                                        "close": latest_price,
                                        "volume": vol_val,
                                        "stock_splits": 0.0
                                    }])
                                    sym_df = pd.concat([sym_df, new_row], ignore_index=True)
                            else:
                                # Market is CLOSED (weekend, holiday, overnight): keep official close
                                if not sym_df.empty:
                                    last_idx = sym_df.index[-1]
                                    if pd.isna(sym_df.loc[last_idx, "close"]) or sym_df.loc[last_idx, "volume"] == 0:
                                        sym_df.loc[last_idx, "close"] = latest_price
                                        if pd.isna(sym_df.loc[last_idx, "open"]) or sym_df.loc[last_idx, "open"] == 0:
                                            sym_df.loc[last_idx, "open"] = o_val
                                        if pd.isna(sym_df.loc[last_idx, "high"]) or sym_df.loc[last_idx, "high"] == 0:
                                            sym_df.loc[last_idx, "high"] = h_val
                                        if pd.isna(sym_df.loc[last_idx, "low"]) or sym_df.loc[last_idx, "low"] == 0:
                                            sym_df.loc[last_idx, "low"] = l_val
                                        if pd.isna(sym_df.loc[last_idx, "volume"]) or sym_df.loc[last_idx, "volume"] == 0:
                                            sym_df.loc[last_idx, "volume"] = vol_val

                    if not sym_df.empty:
                        sym_df["open"] = sym_df["open"].fillna(sym_df["close"])
                        sym_df["high"] = sym_df["high"].fillna(sym_df[["open", "close"]].max(axis=1))
                        sym_df["low"] = sym_df["low"].fillna(sym_df[["open", "close"]].min(axis=1))
                        sym_df["high"] = sym_df[["high", "open", "close"]].max(axis=1)
                        sym_df["low"] = sym_df[["low", "open", "close"]].min(axis=1)
                        sym_df = sym_df.dropna(subset=["symbol", "date", "open", "high", "low", "close"])
                        sym_df = sym_df[sym_df["date"] <= target_dt]

                    if not sym_df.empty:
                        if "volume" in sym_df.columns:
                            sym_df["volume"] = sym_df["volume"].fillna(0).round().astype("int64")
                        all_bars.append(sym_df[["symbol", "date", "open", "high", "low", "close", "volume", "stock_splits"]])
                    
                    if not is_multi:
                        break
                            
                # Micro sleep cooling to avoid IP ban triggers
                time.sleep(0.5)
            except Exception as e:
                sys.stdout.write("\n")
                print(f"Warning: Failed to fetch daily bars for batch starting {batch[0]}: {e}")
                
        if symbols:
            sys.stdout.write("\n")
            sys.stdout.flush()
                
        if all_bars:
            return pd.concat(all_bars, ignore_index=True)
        return pd.DataFrame()

    def fetch_quarterly_fundamentals(self, symbols: List[str]) -> pd.DataFrame:
        """Fetches quarterly financials to compute QoQ EPS acceleration using multi-threading."""
        if not symbols:
            return pd.DataFrame()

        def _fetch_single(symbol: str) -> Optional[pd.DataFrame]:
            try:
                ticker = yf.Ticker(symbol)
                stmt = ticker.quarterly_income_stmt
                if stmt is None or stmt.empty:
                    stmt = ticker.quarterly_financials
                    
                if stmt is None or stmt.empty:
                    return None
                
                # Check for EPS row key variations
                eps_row = None
                for idy in ["Diluted EPS", "Basic EPS"]:
                    if idy in stmt.index:
                        eps_row = idy
                        break
                        
                if eps_row is None:
                    return None
                
                # Check for Revenue row key variations
                rev_row = None
                for idy in ["Total Revenue", "Operating Revenue"]:
                    if idy in stmt.index:
                        rev_row = idy
                        break
                
                eps_series = stmt.loc[eps_row]
                rev_series = stmt.loc[rev_row] if rev_row is not None else pd.Series(index=stmt.columns, dtype=float)
                
                records = []
                for dt in stmt.columns:
                    val_eps = eps_series.get(dt)
                    val_rev = rev_series.get(dt) if rev_row is not None else None
                    
                    if pd.isna(val_eps):
                        continue
                        
                    date_obj = pd.to_datetime(dt)
                    year = date_obj.year
                    quarter = (date_obj.month - 1) // 3 + 1
                    fiscal_q = f"{year}-Q{quarter}"
                    
                    records.append({
                        "symbol": symbol,
                        "report_date": date_obj.date(),
                        "fiscal_quarter": fiscal_q,
                        "eps_diluted": float(val_eps),
                        "eps_qoq_growth": None, # Calculated below
                        "total_revenue": float(val_rev) if val_rev is not None and not pd.isna(val_rev) else None
                    })
                    
                # Try to fetch additional historical EPS actuals from earnings_dates
                try:
                    try:
                        ed = ticker.get_earnings_dates(limit=100)
                    except Exception:
                        ed = ticker.earnings_dates
                    if ed is not None and not ed.empty:
                        for earnings_dt, ed_row in ed.iterrows():
                            val_eps = ed_row.get("Reported EPS")
                            if pd.isna(val_eps) or val_eps is None:
                                continue
                            
                            # Parse dates (index is datetime-like)
                            date_obj = pd.to_datetime(earnings_dt)
                            if date_obj.tzinfo is not None:
                                date_obj = date_obj.tz_localize(None)
                                
                            # Map to calendar quarter using the 30-day offset rule
                            adjusted_date = date_obj - pd.Timedelta(days=30)
                            year = adjusted_date.year
                            quarter = (adjusted_date.month - 1) // 3 + 1
                            fiscal_q = f"{year}-Q{quarter}"
                            
                            # Check if this quarter is already in records
                            if not any(r["fiscal_quarter"] == fiscal_q for r in records):
                                records.append({
                                    "symbol": symbol,
                                    "report_date": date_obj.date(),
                                    "fiscal_quarter": fiscal_q,
                                    "eps_diluted": float(val_eps),
                                    "eps_qoq_growth": None,
                                    "total_revenue": None
                                })
                except Exception:
                    pass

                if records:
                    df = pd.DataFrame(records)
                    df["sales_yoy_growth"] = None
                    df = df.sort_values(by="fiscal_quarter")
                    
                    # Compute YoY EPS and Revenue growth against same quarter prior year (Q-4)
                    for idz, row in df.iterrows():
                        fq = row["fiscal_quarter"]
                        try:
                            y, q = fq.split("-Q")
                            prior_fq = f"{int(y)-1}-Q{q}"
                            prior_rows = df[df["fiscal_quarter"] == prior_fq]
                            if not prior_rows.empty:
                                prior_eps = prior_rows.iloc[0]["eps_diluted"]
                                curr_eps = row["eps_diluted"]
                                if prior_eps is not None and not pd.isna(prior_eps):
                                    denominator = max(0.01, abs(prior_eps))
                                    growth = ((curr_eps - prior_eps) / denominator) * 100
                                    df.at[idz, "eps_qoq_growth"] = float(growth)
                                prior_rev = prior_rows.iloc[0]["total_revenue"]
                                curr_rev = row["total_revenue"]
                                if (
                                    prior_rev is not None and not pd.isna(prior_rev) and prior_rev > 0
                                    and curr_rev is not None and not pd.isna(curr_rev)
                                ):
                                    rev_growth = ((curr_rev - prior_rev) / prior_rev) * 100
                                    df.at[idz, "sales_yoy_growth"] = float(rev_growth)
                        except Exception:
                            pass
                    return df
            except Exception:
                return None
            return None

        from concurrent.futures import ThreadPoolExecutor, as_completed
        all_funds = []
        total = len(symbols)
        completed = 0

        with ThreadPoolExecutor(max_workers=8) as executor:
            future_to_sym = {executor.submit(_fetch_single, sym): sym for sym in symbols}
            for future in as_completed(future_to_sym):
                sym = future_to_sym[future]
                completed += 1
                try:
                    res_df = future.result()
                    if res_df is not None and not res_df.empty:
                        all_funds.append(res_df)
                except Exception:
                    pass

                pct = (completed / total) * 100
                if sys.stdout.isatty():
                    sys.stdout.write(f"\r[YFINANCE] Fetching fundamentals: {completed}/{total} ({pct:.1f}%) | Last: {sym:<5}")
                    sys.stdout.flush()
                else:
                    if completed % 25 == 0 or completed == total:
                        print(f"[YFINANCE] Fetching fundamentals: {completed}/{total} ({pct:.1f}%) | Last: {sym:<5}", flush=True)

        if sys.stdout.isatty():
            sys.stdout.write("\n")
            sys.stdout.flush()

        if all_funds:
            return pd.concat(all_funds, ignore_index=True)
        return pd.DataFrame()

    def get_market_session_status(self, as_of: datetime.datetime = None) -> Dict[str, Any]:
        """
        Determines current US Equities market session status based on America/New_York time
        and benchmark (SPY) quote validation.

        Returns dict with:
          - state: 'POST_MARKET' | 'PRE_MARKET' | 'REGULAR' | 'CLOSED'
          - target_date: YYYY-MM-DD for the bar date in DuckDB
          - base_date: YYYY-MM-DD for the preceding regular trading bar
          - reason: Human-readable explanation of session status
          - current_time_et: Formatted time string in ET
          - trading_date: YYYY-MM-DD in ET
          - market_state: Raw Yahoo marketState if available ('PRE', 'REGULAR', 'POST', 'CLOSED')
        """
        from zoneinfo import ZoneInfo
        from datetime import datetime as dt, time

        if as_of is not None:
            now_et = as_of if as_of.tzinfo else as_of.replace(tzinfo=ZoneInfo("America/New_York"))
            now_et = now_et.astimezone(ZoneInfo("America/New_York"))
        else:
            now_et = dt.now(ZoneInfo("America/New_York"))

        today_dt = now_et.date()
        today_str = today_dt.strftime("%Y-%m-%d")
        time_str = now_et.strftime("%Y-%m-%d %H:%M:%S %Z")
        weekday = now_et.weekday()  # 0 = Monday, ..., 4 = Friday, 5 = Saturday, 6 = Sunday
        cur_time = now_et.time()

        next_trade_dt = get_next_trading_day(today_dt)
        next_trade_str = next_trade_dt.strftime("%Y-%m-%d")

        # 1. Weekend Check: Sat/Sun -> Market closed, latest completed session is last trade date
        if weekday in (5, 6):
            day_name = now_et.strftime("%A")
            last_trade_dt = get_previous_trading_day(today_dt)
            last_trade_str = last_trade_dt.strftime("%Y-%m-%d")
            return {
                "state": "CLOSED",
                "reason": f"Today is {day_name} (weekend). Market is closed. Latest regular trading session was {last_trade_str}.",
                "current_time_et": time_str,
                "trading_date": last_trade_str,
                "target_date": last_trade_str,
                "base_date": last_trade_str,
                "market_state": "CLOSED"
            }

        # 2. Holiday Check: Weekday holiday -> Market closed, latest completed session is last trade date
        if is_us_market_holiday(today_dt):
            last_trade_dt = get_previous_trading_day(today_dt)
            last_trade_str = last_trade_dt.strftime("%Y-%m-%d")
            return {
                "state": "CLOSED",
                "reason": f"Today is a US market holiday. Market is closed. Latest regular trading session was {last_trade_str}.",
                "current_time_et": time_str,
                "trading_date": last_trade_str,
                "target_date": last_trade_str,
                "base_date": last_trade_str,
                "market_state": "CLOSED"
            }

        # 3. Post-Market / Evening Check (16:00 ET onwards on active trading day)
        if cur_time >= time(16, 0):
            return {
                "state": "POST_MARKET",
                "reason": f"Post-market session active ({now_et.strftime('%H:%M %Z')}). Latest regular trading session: {today_str}.",
                "current_time_et": time_str,
                "trading_date": today_str,
                "target_date": today_str,
                "base_date": today_str,
                "market_state": "POST"
            }

        # 4. Overnight / Early Morning Check (00:00 to 04:00 ET on active trading day)
        # Pre-market hasn't opened yet for today_str, so the latest regular/post-market quotes still belong
        # to the preceding completed trading session (prev_trade_dt), NOT today_str.
        if cur_time < time(4, 0):
            prev_trade_dt = get_previous_trading_day(today_dt)
            prev_trade_str = prev_trade_dt.strftime("%Y-%m-%d")
            return {
                "state": "POST_MARKET",
                "reason": f"Overnight session before pre-market open ({now_et.strftime('%H:%M %Z')}). Latest regular trading session: {prev_trade_str}. Pre-market opens at 04:00 ET.",
                "current_time_et": time_str,
                "trading_date": prev_trade_str,
                "target_date": prev_trade_str,
                "base_date": prev_trade_str,
                "market_state": "POST"
            }

        # 5. Pre-Market Session: 04:00 ET to 09:30 ET
        if cur_time < time(9, 30):
            prev_trade_dt = get_previous_trading_day(today_dt)
            return {
                "state": "PRE_MARKET",
                "reason": f"Pre-market trading session is currently active ({now_et.strftime('%H:%M %Z')}). Updating quotes for today ({today_str}).",
                "current_time_et": time_str,
                "trading_date": today_str,
                "target_date": today_str,
                "base_date": prev_trade_dt.strftime("%Y-%m-%d"),
                "market_state": "PRE"
            }

        # 6. Regular Trading Session: 09:30 ET to 16:00 ET
        prev_trade_dt = get_previous_trading_day(today_dt)
        return {
            "state": "REGULAR",
            "reason": f"Regular market trading is OPEN ({now_et.strftime('%H:%M %Z')}). Updating live intraday quotes for today ({today_str}).",
            "current_time_et": time_str,
            "trading_date": today_str,
            "target_date": today_str,
            "base_date": prev_trade_dt.strftime("%Y-%m-%d"),
            "market_state": "REGULAR"
        }

    def fetch_premarket_or_intraday_bars(
        self,
        symbols: List[str],
        session_state: str = None,
        target_date: str = None,
        base_date: str = None
    ) -> pd.DataFrame:
        """
        Fetches pre-market, post-market, or intraday live quotes for symbols using fast batch querying.
        If session_state or target_date is None, inspects get_market_session_status() first.
        - In 'POST_MARKET': sets close = postMarketPrice, target date = next trading day. Also stages base_date regular close.
        - In 'PRE_MARKET': sets close = preMarketPrice, target date = today (overwriting previous post-market bar).
        - In 'REGULAR': sets close = regularMarketPrice, target date = today (overwriting pre-market bar).
        """
        if not symbols:
            return pd.DataFrame()

        if session_state is None or target_date is None:
            status = self.get_market_session_status()
            if session_state is None:
                session_state = status["state"]
            if target_date is None:
                target_date = status.get("target_date") or status.get("trading_date")
            if base_date is None:
                base_date = status.get("base_date")

        mode_name = "Post-Market" if session_state == "POST_MARKET" else ("Pre-Market" if session_state == "PRE_MARKET" else "Intraday Live")
        print(f"Fetching {mode_name} real-time quotes for {len(symbols)} symbols (Target Date: {target_date})...")

        records = []
        batch_size = 500
        total = len(symbols)
        batches = [symbols[i:i+batch_size] for i in range(0, total, batch_size)]

        from concurrent.futures import ThreadPoolExecutor, as_completed
        from yfinance.data import YfData
        data_mgr = YfData()

        def fetch_batch_quotes(b):
            params = {"symbols": ",".join(b), "formatted": "false"}
            for attempt in range(2):
                try:
                    data = data_mgr.get_raw_json("https://query1.finance.yahoo.com/v7/finance/quote", params=params)
                    if data and "quoteResponse" in data:
                        return data["quoteResponse"].get("result", [])
                except Exception:
                    if attempt == 0:
                        time.sleep(0.5)
            return []

        quotes = []
        with ThreadPoolExecutor(max_workers=5) as executor:
            future_to_batch = {executor.submit(fetch_batch_quotes, b): b for b in batches}
            done_count = 0
            for future in as_completed(future_to_batch):
                batch_res = future.result()
                quotes.extend(batch_res)
                done_count += len(future_to_batch[future])
                pct = (min(done_count, total) / total) * 100
                if sys.stdout.isatty():
                    sys.stdout.write(f"\r[{mode_name.upper()}] Fetched {min(done_count, total)}/{total} ({pct:.1f}%) symbols...")
                    sys.stdout.flush()
                else:
                    print(f"[{mode_name.upper()}] Fetched {min(done_count, total)}/{total} ({pct:.1f}%) symbols...", flush=True)

        sys.stdout.write("\n")
        sys.stdout.flush()

        # If Yahoo quote endpoint was rate-limited or missed symbols, fallback to TradingView bulk scanner quotes
        returned_syms = {q.get("symbol") for q in quotes if q.get("symbol")}
        missing_syms = [s for s in symbols if s not in returned_syms]
        if missing_syms:
            try:
                from application.providers.tradingview_prov import TradingViewScannerProvider
                tv_quotes = TradingViewScannerProvider().fetch_bulk_daily_quotes(target_symbols=missing_syms)
                for s_sym in missing_syms:
                    if s_sym in tv_quotes:
                        quotes.append(tv_quotes[s_sym])
                        returned_syms.add(s_sym)
            except Exception:
                pass

            # Dedicated v8/finance/chart fallback for any remaining missing symbols (e.g. SPY/QQQ ETFs)
            still_missing = [s for s in missing_syms if s not in returned_syms]
            for b_sym in still_missing[:25]:
                try:
                    chart_url = f"https://query2.finance.yahoo.com/v8/finance/chart/{b_sym}?range=5d&interval=1d"
                    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
                    c_resp = requests.get(chart_url, headers=headers, timeout=5)
                    if c_resp.status_code == 200:
                        c_res = c_resp.json().get("chart", {}).get("result", [])
                        if c_res:
                            meta = c_res[0].get("meta", {})
                            reg_p = meta.get("regularMarketPrice")
                            if reg_p and float(reg_p) > 0:
                                quotes.append({
                                    "symbol": b_sym,
                                    "regularMarketPrice": float(reg_p),
                                    "regularMarketOpen": float(meta.get("regularMarketOpen") or reg_p),
                                    "regularMarketDayHigh": float(meta.get("regularMarketDayHigh") or reg_p),
                                    "regularMarketDayLow": float(meta.get("regularMarketDayLow") or reg_p),
                                    "regularMarketVolume": int(meta.get("regularMarketVolume") or 0),
                                })
                except Exception:
                    pass

        for q in quotes:
            sym = q.get("symbol")
            if not sym:
                continue

            if session_state == "POST_MARKET":
                post_price = q.get("postMarketPrice")
                reg_price = q.get("regularMarketPrice")

                # Prefer official regular market session for target_date (today)
                if reg_price and float(reg_price) > 0:
                    reg_p = float(reg_price)
                    r_open = float(q.get("regularMarketOpen") or reg_p)
                    r_high = float(q.get("regularMarketDayHigh") or max(reg_p, r_open))
                    r_low = float(q.get("regularMarketDayLow") or min(reg_p, r_open))
                    r_vol = int(q.get("regularMarketVolume") or 0)
                    records.append({
                        "symbol": sym,
                        "date": target_date,
                        "open": r_open,
                        "high": r_high,
                        "low": r_low,
                        "close": reg_p,
                        "volume": r_vol,
                        "vol_50d_ma": 0
                    })
                elif post_price and float(post_price) > 0:
                    p_val = float(post_price)
                    vol = int(q.get("postMarketVolume") or 0)
                    records.append({
                        "symbol": sym,
                        "date": target_date,
                        "open": p_val,
                        "high": p_val,
                        "low": p_val,
                        "close": p_val,
                        "volume": vol,
                        "vol_50d_ma": 0
                    })

            elif session_state == "PRE_MARKET":
                pm_price = q.get("preMarketPrice")
                if pm_price and float(pm_price) > 0:
                    p_val = float(pm_price)
                    prev_c = float(q.get("regularMarketPreviousClose") or p_val)
                    vol = int(q.get("preMarketVolume") or q.get("regularMarketVolume") or 0)
                    records.append({
                        "symbol": sym,
                        "date": target_date,
                        "open": p_val,
                        "high": max(p_val, prev_c),
                        "low": min(p_val, prev_c),
                        "close": p_val,
                        "volume": vol,
                        "vol_50d_ma": 0
                    })
                else:
                    reg_price = q.get("regularMarketPrice")
                    if reg_price and float(reg_price) > 0:
                        p_val = float(reg_price)
                        records.append({
                            "symbol": sym,
                            "date": target_date,
                            "open": p_val,
                            "high": p_val,
                            "low": p_val,
                            "close": p_val,
                            "volume": 0,
                            "vol_50d_ma": 0
                        })

            else:  # REGULAR, CLOSED, PRE_OPEN_NO_DATA
                reg_price = q.get("regularMarketPrice") or q.get("regularMarketPreviousClose")
                if reg_price and float(reg_price) > 0:
                    p_val = float(reg_price)
                    o_val = float(q.get("regularMarketOpen") or p_val)
                    h_val = float(q.get("regularMarketDayHigh") or max(p_val, o_val))
                    l_val = float(q.get("regularMarketDayLow") or min(p_val, o_val))
                    vol = int(q.get("regularMarketVolume") or 0)
                    records.append({
                        "symbol": sym,
                        "date": target_date,
                        "open": o_val,
                        "high": h_val,
                        "low": l_val,
                        "close": p_val,
                        "volume": vol,
                        "vol_50d_ma": 0
                    })

        if records:
            df = pd.DataFrame(records)
            print(f"Successfully retrieved {len(df)} {mode_name.lower()} bar records (Target Date: {target_date}).")
            return df
        return pd.DataFrame()

    def fetch_extended_or_intraday_bars(
        self,
        symbols: List[str],
        session_state: str = None,
        target_date: str = None,
        base_date: str = None
    ) -> pd.DataFrame:
        """Alias for fetch_premarket_or_intraday_bars to reflect pre and post market support."""
        return self.fetch_premarket_or_intraday_bars(
            symbols, session_state=session_state, target_date=target_date, base_date=base_date
        )

    def fetch_premarket_bars(self, symbols: List[str]) -> pd.DataFrame:
        """Maintains backwards-compatibility by delegating to fetch_premarket_or_intraday_bars."""
        return self.fetch_premarket_or_intraday_bars(symbols)

    def fetch_institutional_sponsorship(self, symbols: List[str]) -> pd.DataFrame:
        """
        Fetches current institutional holder count and float ownership percentage
        from Yahoo Finance quoteSummary / majorHoldersBreakdown using multi-threading.
        Returns a DataFrame ready for upsert_institutional_sponsorship.
        """
        if not symbols:
            return pd.DataFrame()

        import datetime
        import time
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from yfinance.data import YfData

        def _fetch_single_inst(symbol: str) -> Optional[Dict[str, Any]]:
            for attempt in range(2):
                try:
                    ticker = yf.Ticker(symbol)
                    holders_count = None
                    ownership_pct = None

                    # 1. Single lightweight call to major_holders
                    try:
                        major_df = ticker.major_holders
                        if major_df is not None and not major_df.empty:
                            for idx_val in major_df.index:
                                str_idx = str(idx_val).lower()
                                val = major_df.loc[idx_val].values[0]
                                if any(k in str_idx for k in ["institutionscount", "institutions count", "number of institutions"]):
                                    try:
                                        holders_count = int(float(val))
                                    except Exception:
                                        pass
                                elif any(k in str_idx for k in ["institutionsfloatpercentheld", "institutions float", "float held by institutions"]):
                                    try:
                                        ownership_pct = float(val) * 100.0 if float(val) <= 1.0 else float(val)
                                    except Exception:
                                        pass
                                elif "institutionspercentheld" in str_idx and ownership_pct is None:
                                    try:
                                        ownership_pct = float(val) * 100.0 if float(val) <= 1.0 else float(val)
                                    except Exception:
                                        pass
                    except Exception as me:
                        err_str = str(me).lower()
                        if "401" in err_str or "crumb" in err_str or "unauthorized" in err_str:
                            try:
                                yf_data = YfData()
                                with yf_data._cookie_lock:
                                    yf_data._crumb = None
                                    yf_data._cookie = None
                            except Exception:
                                pass
                            time.sleep(1.0)
                            continue

                    # 2. Only fallback to ticker.info if holders_count was not found in major_holders
                    if holders_count is None:
                        try:
                            info = ticker.info
                            if info:
                                h_c = info.get("institutionsCount")
                                if h_c is not None:
                                    holders_count = int(h_c)
                                if ownership_pct is None:
                                    h_pct = info.get("heldPercentInstitutions")
                                    if h_pct is not None:
                                        ownership_pct = float(h_pct) * 100.0 if float(h_pct) <= 1.0 else float(h_pct)
                        except Exception as ie:
                            err_str = str(ie).lower()
                            if "401" in err_str or "crumb" in err_str or "unauthorized" in err_str:
                                try:
                                    yf_data = YfData()
                                    with yf_data._cookie_lock:
                                        yf_data._crumb = None
                                        yf_data._cookie = None
                                except Exception:
                                    pass
                                time.sleep(1.0)
                                continue

                    if holders_count is None:
                        return None

                    today = datetime.date.today()
                    m = today.month
                    y = today.year
                    curr_q = (m - 1) // 3 + 1
                    report_q = curr_q - 1 if curr_q > 1 else 4
                    report_y = y if curr_q > 1 else y - 1
                    q_end_dates = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
                    rm, rd = q_end_dates[report_q]
                    rep_date = datetime.date(report_y, rm, rd)
                    fiscal_q = f"{report_y}-Q{report_q}"

                    return {
                        "symbol": symbol.upper(),
                        "report_date": rep_date,
                        "fiscal_quarter": fiscal_q,
                        "holders_count": max(0, holders_count),
                        "ownership_pct": round(ownership_pct, 2) if ownership_pct is not None else None,
                        "source": "yfinance"
                    }
                except Exception:
                    pass
            return None

        all_records = []
        total = len(symbols)
        completed = 0

        with ThreadPoolExecutor(max_workers=6) as executor:
            future_to_sym = {executor.submit(_fetch_single_inst, sym): sym for sym in symbols}
            for future in as_completed(future_to_sym):
                sym = future_to_sym[future]
                completed += 1
                try:
                    res = future.result()
                    if res:
                        all_records.append(res)
                except Exception:
                    pass

                pct = (completed / total) * 100
                if sys.stdout.isatty():
                    sys.stdout.write(f"\r[YFINANCE] Syncing institutional sponsorship: {completed}/{total} ({pct:.1f}%) | Last: {sym:<5}")
                    sys.stdout.flush()
                else:
                    if completed % 25 == 0 or completed == total:
                        print(f"[YFINANCE] Syncing institutional sponsorship: {completed}/{total} ({pct:.1f}%) | Last: {sym:<5}", flush=True)

        if sys.stdout.isatty():
            sys.stdout.write("\n")
            sys.stdout.flush()

        if all_records:
            df = pd.DataFrame(all_records)
            return df
        return pd.DataFrame()

    @staticmethod
    def compute_5m_volume_curve_from_series(
        vol_series: pd.Series,
        cutoff_date: str = None,
        lookback_days: int = 20,
        min_days: int = 5
    ) -> Dict[str, Any]:
        """
        Builds a 78-slot cumulative regular-session (09:30–16:00 ET) volume curve
        from a 5-minute Volume Series indexed by timestamp.
        Strictly filters to completed sessions < cutoff_date (zero lookahead / zero self-dilution)
        and excludes half-day holiday sessions lacking afternoon trading (>= 15:00 ET).
        """
        from zoneinfo import ZoneInfo
        import numpy as np

        if vol_series is None or vol_series.empty:
            return {}

        et_tz = ZoneInfo("America/New_York")
        if cutoff_date:
            cutoff_dt = datetime.date.fromisoformat(str(cutoff_date)[:10])
        else:
            cutoff_dt = datetime.datetime.now(et_tz).date()

        s = vol_series.dropna()
        if s.empty:
            return {}

        idx = pd.DatetimeIndex(s.index)
        if idx.tz is None:
            idx = idx.tz_localize("UTC").tz_convert(et_tz)
        else:
            idx = idx.tz_convert(et_tz)

        # Group volumes by (date, 5-min slot 0..77)
        day_slots: Dict[datetime.date, np.ndarray] = {}
        vals = s.to_numpy(dtype=float)

        for ts, vol in zip(idx, vals):
            if vol < 0 or np.isnan(vol):
                continue
            d = ts.date()
            if d >= cutoff_dt or d.weekday() in (5, 6):
                continue
            mins_from_open = (ts.hour - 9) * 60 + (ts.minute - 30)
            if mins_from_open < 0 or mins_from_open >= 390:
                continue
            slot = int(mins_from_open // 5)
            if 0 <= slot < 78:
                arr = day_slots.get(d)
                if arr is None:
                    arr = np.zeros(78, dtype=float)
                    day_slots[d] = arr
                arr[slot] += float(vol)

        # Keep full regular sessions (total volume > 0 and afternoon activity >= 15:00 ET, slot >= 66)
        valid_days = [
            d for d in sorted(day_slots.keys())
            if day_slots[d].sum() > 0 and day_slots[d][66:].sum() > 0
        ]
        if len(valid_days) < min_days:
            return {}

        recent_days = valid_days[-lookback_days:]
        slot_totals = np.zeros(78, dtype=float)
        for d in recent_days:
            slot_totals += day_slots[d]

        grand_total = float(slot_totals.sum())
        if grand_total <= 0:
            return {}

        cum_fracs = np.cumsum(slot_totals) / grand_total
        cum_fracs = np.clip(cum_fracs, 0.0, 1.0)
        cum_fracs[-1] = 1.0

        return {
            "as_of_date": cutoff_dt.strftime("%Y-%m-%d"),
            "sample_days": len(recent_days),
            "avg_daily_vol": round(grand_total / len(recent_days), 2),
            "curve_5m": [round(float(x), 4) for x in cum_fracs],
        }

    def fetch_intraday_5m_volume_profiles(
        self,
        symbols: List[str],
        cutoff_date: str = None,
        lookback_days: int = 20
    ) -> List[Dict[str, Any]]:
        """
        Fetches 1 month (~21 trading days) of regular-hours 5-minute bars from Yahoo Finance
        for the given symbols (e.g. Watchlists) and returns 78-slot cumulative volume curves.
        """
        from zoneinfo import ZoneInfo

        clean_syms = list(dict.fromkeys([
            s.strip().upper() for s in (symbols or [])
            if s and s.strip() and not s.strip().startswith("^")
        ]))
        if not clean_syms:
            return []

        if not cutoff_date:
            cutoff_date = datetime.datetime.now(ZoneInfo("America/New_York")).date().strftime("%Y-%m-%d")

        profiles: List[Dict[str, Any]] = []
        batch_size = 50
        for i in range(0, len(clean_syms), batch_size):
            batch = clean_syms[i:i + batch_size]
            try:
                df = yf.download(
                    tickers=batch,
                    period="1mo",
                    interval="5m",
                    prepost=False,
                    group_by="ticker",
                    threads=True,
                    progress=False,
                )
                if df is None or df.empty:
                    continue

                if isinstance(df.columns, pd.MultiIndex):
                    lvl0 = set(df.columns.get_level_values(0))
                    for sym in batch:
                        vol_s = None
                        if sym in lvl0 and "Volume" in df[sym].columns:
                            vol_s = df[sym]["Volume"]
                        elif "Volume" in lvl0 and sym in df["Volume"].columns:
                            vol_s = df["Volume"][sym]
                        if vol_s is not None:
                            res = self.compute_5m_volume_curve_from_series(
                                vol_s, cutoff_date=cutoff_date, lookback_days=lookback_days
                            )
                            if res:
                                res["symbol"] = sym
                                profiles.append(res)
                else:
                    if len(batch) == 1 and "Volume" in df.columns:
                        res = self.compute_5m_volume_curve_from_series(
                            df["Volume"], cutoff_date=cutoff_date, lookback_days=lookback_days
                        )
                        if res:
                            res["symbol"] = batch[0]
                            profiles.append(res)
            except Exception as e:
                print(f"[YFINANCE] Warning fetching 5m volume profiles for batch starting {batch[0]}: {e}")

        return profiles
