import os
import unittest
import tempfile
import datetime
import pandas as pd
from unittest.mock import patch, MagicMock
from application.database import DatabaseManager
from application.providers.yfinance_prov import YFinanceProvider


class TestSyncPriceModes(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_sync.db")
        self.db = DatabaseManager(self.db_path)
        self.provider = YFinanceProvider()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_database_manager_get_all_watchlist_symbols(self):
        # Create watchlist and items
        with self.db.get_connection() as conn:
            conn.execute("INSERT OR IGNORE INTO watchlist_items (watchlist_id, symbol) VALUES (1, 'AAPL'), (1, 'NVDA')")
        
        syms = self.db.get_all_watchlist_symbols()
        self.assertIn("AAPL", syms)
        self.assertIn("NVDA", syms)

    @patch("yfinance.download")
    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    def test_fetch_daily_bars_when_market_open_uses_latest_price(self, mock_status, mock_download):
        mock_status.return_value = {
            "state": "REGULAR",
            "target_date": "2026-11-16",
            "trading_date": "2026-11-16",
            "base_date": "2026-11-13",
            "reason": "Regular market open"
        }
        # Mock yf.download returning completed bars up to yesterday (2026-11-13)
        yesterday_df = pd.DataFrame([{
            "Date": pd.Timestamp("2026-11-13"),
            "Open": 100.0, "High": 105.0, "Low": 99.0, "Close": 104.0, "Volume": 500000,
            "Stock Splits": 0.0
        }])
        mock_download.return_value = yesterday_df

        # Mock quote response with latest intraday price for today
        with patch("yfinance.data.YfData.get_raw_json") as mock_json:
            mock_json.return_value = {
                "quoteResponse": {
                    "result": [{
                        "symbol": "AAPL",
                        "regularMarketPrice": 108.5,
                        "regularMarketOpen": 105.0,
                        "regularMarketDayHigh": 109.0,
                        "regularMarketDayLow": 104.5,
                        "regularMarketVolume": 1200000,
                        "regularMarketTime": int(datetime.datetime(2026, 11, 16, 14, 0).timestamp())
                    }]
                }
            }
            bars = self.provider.fetch_daily_bars(["AAPL"], start_date="2026-11-10")
            
            self.assertFalse(bars.empty)
            today_bars = bars[bars["date"] == datetime.date(2026, 11, 16)]
            self.assertEqual(len(today_bars), 1)
            # Must have latest price (108.5)
            self.assertEqual(today_bars.iloc[0]["close"], 108.5)
            self.assertEqual(today_bars.iloc[0]["volume"], 1200000)

    @patch("yfinance.download")
    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    def test_fetch_daily_bars_when_market_closed_uses_close_price(self, mock_status, mock_download):
        mock_status.return_value = {
            "state": "CLOSED",
            "target_date": "2026-11-13",
            "trading_date": "2026-11-13",
            "base_date": "2026-11-13",
            "reason": "Market closed for weekend"
        }
        completed_df = pd.DataFrame([{
            "Date": pd.Timestamp("2026-11-13"),
            "Open": 100.0, "High": 105.0, "Low": 99.0, "Close": 104.0, "Volume": 500000,
            "Stock Splits": 0.0
        }])
        mock_download.return_value = completed_df

        with patch("yfinance.data.YfData.get_raw_json") as mock_json:
            mock_json.return_value = {
                "quoteResponse": {
                    "result": [{
                        "symbol": "AAPL",
                        "regularMarketPrice": 104.0,
                        "regularMarketOpen": 100.0,
                        "regularMarketDayHigh": 105.0,
                        "regularMarketDayLow": 99.0,
                        "regularMarketVolume": 500000,
                    }]
                }
            }
            bars = self.provider.fetch_daily_bars(["AAPL"], start_date="2026-11-10")
            self.assertFalse(bars.empty)
            self.assertEqual(bars.iloc[-1]["date"], datetime.date(2026, 11, 13))
            self.assertEqual(bars.iloc[-1]["close"], 104.0)

    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    def test_fetch_premarket_or_intraday_bars_always_pulls_latest(self, mock_status):
        mock_status.return_value = {
            "state": "CLOSED",
            "target_date": "2026-11-16",
            "trading_date": "2026-11-16",
            "base_date": "2026-11-13"
        }
        with patch("yfinance.data.YfData.get_raw_json") as mock_json:
            mock_json.return_value = {
                "quoteResponse": {
                    "result": [{
                        "symbol": "TSLA",
                        "regularMarketPrice": 250.0,
                        "regularMarketOpen": 245.0,
                        "regularMarketDayHigh": 252.0,
                        "regularMarketDayLow": 244.0,
                        "regularMarketVolume": 850000
                    }]
                }
            }
            bars = self.provider.fetch_premarket_or_intraday_bars(["TSLA"], session_state="CLOSED", target_date="2026-11-16")
            self.assertFalse(bars.empty)
            self.assertEqual(bars.iloc[0]["symbol"], "TSLA")
            self.assertEqual(bars.iloc[0]["close"], 250.0)


    def test_upsert_daily_bars_handles_nan_high_open_low(self):
        # Create symbols first to satisfy foreign key or directory if needed
        self.db.upsert_symbols([{"symbol": "TEST", "exchange": "NASDAQ", "name": "Test Co", "asset_type": "Common Stock", "active": True}])
        
        # Test dataframe with NaN in high, open, low
        df = pd.DataFrame([{
            "symbol": "TEST",
            "date": "2026-11-16",
            "open": None,
            "high": float("nan"),
            "low": None,
            "close": 150.0,
            "volume": None
        }])
        
        # Should NOT raise ConstraintException: NOT NULL constraint failed: daily_bars.high
        self.db.upsert_daily_bars(df)
        
        with self.db.get_connection() as conn:
            row = conn.execute("SELECT symbol, date, open, high, low, close, volume FROM daily_bars WHERE symbol = 'TEST'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "TEST")
            self.assertEqual(row[2], 150.0) # open filled with close
            self.assertEqual(row[3], 150.0) # high filled with max(open, close)
            self.assertEqual(row[4], 150.0) # low filled with min(open, close)
            self.assertEqual(row[5], 150.0) # close
            self.assertEqual(row[6], 0)     # volume filled with 0

    @patch("yfinance.download")
    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    def test_fetch_daily_bars_post_market_skips_quote_api_when_target_bar_present(self, mock_status, mock_download):
        mock_status.return_value = {
            "state": "POST_MARKET",
            "target_date": "2026-11-24",
            "trading_date": "2026-11-24",
            "base_date": "2026-11-24",
            "reason": "Post-market active"
        }
        completed_df = pd.DataFrame([{
            "Date": pd.Timestamp("2026-11-24"),
            "Open": 200.0, "High": 205.0, "Low": 198.0, "Close": 203.5, "Volume": 900000,
            "Stock Splits": 0.0
        }])
        mock_download.return_value = completed_df

        with patch("yfinance.data.YfData.get_raw_json") as mock_json:
            bars = self.provider.fetch_daily_bars(["AAPL"], start_date="2026-11-20")
            # Because 2026-11-24 is already present in yf.download output in POST_MARKET,
            # get_raw_json on v7/finance/quote must NOT be called at all.
            mock_json.assert_not_called()
            self.assertFalse(bars.empty)
            self.assertEqual(bars.iloc[-1]["date"], datetime.date(2026, 11, 24))
            self.assertEqual(bars.iloc[-1]["close"], 203.5)

    @patch("yfinance.download")
    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    @patch("application.providers.tradingview_prov.TradingViewScannerProvider.fetch_bulk_daily_quotes")
    def test_fetch_daily_bars_falls_back_to_tradingview_when_yahoo_rate_limited(
        self, mock_tv_quotes, mock_status, mock_download
    ):
        mock_status.return_value = {
            "state": "POST_MARKET",
            "target_date": "2026-11-24",
            "trading_date": "2026-11-24",
            "base_date": "2026-11-24",
            "reason": "Post-market active"
        }
        # Simulate Yahoo rate-limiting yf.download so target_date (2026-11-24) is missing
        prev_df = pd.DataFrame([{
            "Date": pd.Timestamp("2026-11-23"),
            "Open": 180.0, "High": 182.0, "Low": 179.0, "Close": 181.0, "Volume": 400000,
            "Stock Splits": 0.0
        }])
        mock_download.return_value = prev_df

        # TradingView bulk fallback returns today's bar
        mock_tv_quotes.return_value = {
            "PODD": {
                "symbol": "PODD",
                "regularMarketPrice": 185.25,
                "regularMarketOpen": 181.50,
                "regularMarketDayHigh": 186.00,
                "regularMarketDayLow": 181.00,
                "regularMarketVolume": 650000,
            }
        }

        with patch("yfinance.data.YfData.get_raw_json", side_effect=Exception("Too Many Requests. Rate limited.")):
            bars = self.provider.fetch_daily_bars(["PODD"], start_date="2026-11-20")
            # Should only call yf.download once (no slow sub-batch retry needed because TV fallback resolved PODD)
            self.assertEqual(mock_download.call_count, 1)
            self.assertEqual(len(bars), 2)
            today_bar = bars[bars["date"] == datetime.date(2026, 11, 24)]
            self.assertEqual(len(today_bar), 1)
            self.assertEqual(today_bar.iloc[0]["close"], 185.25)
            self.assertEqual(today_bar.iloc[0]["volume"], 650000)

    def test_get_market_session_status_overnight_et_uses_previous_trading_day(self):
        from zoneinfo import ZoneInfo

        # 2026-12-17 22:17 MST == 2026-12-18 00:17 EST (Friday early morning before 04:00 ET)
        mst_late_evening = datetime.datetime(2026, 12, 17, 22, 17, tzinfo=ZoneInfo("America/Denver"))
        status = self.provider.get_market_session_status(as_of=mst_late_evening)
        self.assertEqual(status["state"], "POST_MARKET")
        self.assertEqual(status["target_date"], "2026-12-17")
        self.assertEqual(status["trading_date"], "2026-12-17")
        self.assertEqual(status["base_date"], "2026-12-17")

        # Monday 00:30 EST (Sunday evening in Pacific/Mountain) -> must target Friday 2026-12-18
        monday_overnight = datetime.datetime(2026, 12, 21, 0, 30, tzinfo=ZoneInfo("America/New_York"))
        status_mon = self.provider.get_market_session_status(as_of=monday_overnight)
        self.assertEqual(status_mon["state"], "POST_MARKET")
        self.assertEqual(status_mon["target_date"], "2026-12-18")
        self.assertEqual(status_mon["trading_date"], "2026-12-18")
        self.assertEqual(status_mon["base_date"], "2026-12-18")

        # Once pre-market opens at 04:05 EST on Friday 2026-12-18 -> PRE_MARKET for 2026-12-18
        premarket_open = datetime.datetime(2026, 12, 18, 4, 5, tzinfo=ZoneInfo("America/New_York"))
        status_pre = self.provider.get_market_session_status(as_of=premarket_open)
        self.assertEqual(status_pre["state"], "PRE_MARKET")
        self.assertEqual(status_pre["target_date"], "2026-12-18")
        self.assertEqual(status_pre["base_date"], "2026-12-17")

    @patch("yfinance.download")
    @patch("application.providers.yfinance_prov.YFinanceProvider.get_market_session_status")
    def test_fetch_daily_bars_premarket_targets_base_date_not_upcoming_session(self, mock_status, mock_download):
        mock_status.return_value = {
            "state": "PRE_MARKET",
            "target_date": "2026-12-18",
            "trading_date": "2026-12-18",
            "base_date": "2026-12-17",
            "reason": "Pre-market active"
        }
        completed_df = pd.DataFrame([{
            "Date": pd.Timestamp("2026-12-17"),
            "Open": 130.4, "High": 138.46, "Low": 130.35, "Close": 137.77, "Volume": 391000000,
            "Stock Splits": 0.0
        }])
        mock_download.return_value = completed_df

        with patch("yfinance.data.YfData.get_raw_json") as mock_json:
            bars = self.provider.fetch_daily_bars(["NVDA"], start_date="2026-12-10")
            # 2026-12-17 is already present, so quote fallback must NOT fire for 2026-12-18
            mock_json.assert_not_called()
            self.assertEqual(len(bars), 1)
            self.assertEqual(bars.iloc[0]["date"], datetime.date(2026, 12, 17))



if __name__ == "__main__":
    unittest.main()
