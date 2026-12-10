import os
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from application.services.trade_study_service import (
    TradeStudyService,
    parse_timestamp_to_seconds,
    format_seconds_to_timestamp,
    extract_youtube_info,
)


class TestTradeStudyService(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.trades_file = os.path.join(self.tmpdir.name, "trade_studies.json")
        self.cache_dir = os.path.join(self.tmpdir.name, "intraday")
        self.svc = TradeStudyService(file_path=self.trades_file, cache_dir=self.cache_dir)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_timestamp_and_youtube_parsing(self):
        self.assertEqual(parse_timestamp_to_seconds("29:18"), 1758)
        self.assertEqual(parse_timestamp_to_seconds("1:04:59"), 3899)
        self.assertEqual(parse_timestamp_to_seconds("1h4m59s"), 3899)
        self.assertEqual(format_seconds_to_timestamp(3899), "1:04:59")
        self.assertEqual(format_seconds_to_timestamp(1758), "29:18")

        vid, sec = extract_youtube_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1h4m59s")
        self.assertEqual(vid, "dQw4w9WgXcQ")
        self.assertEqual(sec, 3899)

        vid2, sec2 = extract_youtube_info("https://youtu.be/abc123XYZ?t=1758")
        self.assertEqual(vid2, "abc123XYZ")
        self.assertEqual(sec2, 1758)

    def test_create_update_delete_and_metrics(self):
        with patch.object(self.svc, "_resolve_market_regime", return_value="BULLISH"):
            created = self.svc.create_trade({
                "symbol": "spcx",
                "traded_symbol": "sspc",
                "setup_type": "PB SHORT",
                "entry_date": "2026-10-28",
                "entry_time": "09:35",
                "entry_price": 100.0,
                "stop_price": 102.0,
                "exit_date": "2026-11-02",
                "exit_price": 90.0,
                "video_url": "https://youtu.be/abc123XYZ?t=3899",
                "initial_quote": "Re-entered on ORB pullback into AVWAP",
            })

        self.assertEqual(created["symbol"], "SPCX")
        self.assertEqual(created["traded_symbol"], "SSPC")
        self.assertEqual(created["direction"], "SHORT")
        self.assertEqual(created["risk_pct"], 2.0)
        self.assertEqual(created["gain_pct"], 10.0)
        self.assertEqual(created["r_multiple"], 5.0)
        self.assertEqual(created["hold_days"], 5)
        self.assertEqual(created["video_id"], "abc123XYZ")
        self.assertEqual(created["video_seconds"], 3899)
        self.assertEqual(created["video_timestamp"], "1:04:59")
        self.assertEqual(len(created["timeline"]), 1)

        # Add another timeline note and verify sorting by timestamp
        updated = self.svc.add_timeline_note(created["id"], {
            "date": "2026-10-28",
            "timestamp": "29:18",
            "ticker": "SPCX",
            "text": "Focusing on SpaceX short setup",
        })
        self.assertEqual(len(updated["timeline"]), 2)
        self.assertEqual(updated["timeline"][0]["timestamp"], "29:18")
        self.assertEqual(updated["timeline"][1]["timestamp"], "1:04:59")

        # Update study status & delete timeline note
        updated2 = self.svc.update_trade(created["id"], {"study_status": "STUDIED", "saved": True})
        self.assertEqual(updated2["study_status"], "STUDIED")
        self.assertTrue(updated2["saved"])

        note_id = updated["timeline"][0]["id"]
        after_del_note = self.svc.delete_timeline_note(created["id"], note_id)
        self.assertEqual(len(after_del_note["timeline"]), 1)

        self.assertTrue(self.svc.delete_trade(created["id"]))
        self.assertIsNone(self.svc.get_trade(created["id"]))

    def test_alpaca_intraday_fetch_and_local_cache(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "bars": [
                # 13:30 UTC in Oct (EDT = UTC-4) -> 09:30 ET (RTH)
                {"t": "2025-10-28T13:30:00Z", "o": 100.0, "h": 101.5, "l": 99.5, "c": 101.0, "v": 15000, "vw": 100.5},
                # 12:00 UTC -> 08:00 ET (premarket, filtered out)
                {"t": "2025-10-28T12:00:00Z", "o": 99.0, "h": 99.5, "l": 98.5, "c": 99.2, "v": 500, "vw": 99.1},
            ],
            "next_page_token": None,
        }

        with patch.object(self.svc, "get_alpaca_credentials", return_value=("KEY123456", "SECRET123")), \
             patch("application.services.trade_study_service.requests.get", return_value=mock_resp) as mock_get:
            res = self.svc.get_intraday_bars("NVDA", "2025-10-28", "5m")
            self.assertEqual(res["source"], "alpaca_sip")
            self.assertFalse(res["cached"])
            self.assertEqual(len(res["bars"]), 1)
            self.assertEqual(res["bars"][0]["ts_et"], "2025-10-28 09:30")
            self.assertEqual(mock_get.call_count, 1)

            # Second call should hit local file cache without calling requests.get again
            res_cached = self.svc.get_intraday_bars("NVDA", "2025-10-28", "5m")
            self.assertTrue(res_cached["cached"])
            self.assertEqual(len(res_cached["bars"]), 1)
            self.assertEqual(mock_get.call_count, 1)

    def test_sync_from_journal_trades_idempotent_and_preserves_study_fields(self):
        sample_open = [{
            "id": "U1:100:1",
            "symbol": "MMED",
            "direction": "LONG",
            "status": "OPEN",
            "open_date": "2026-12-08",
            "open_datetime": "2026-12-08T12:05:15",
            "close_date": None,
            "avg_entry": 19.20,
            "avg_exit": None,
            "initial_stop": 18.74,
            "tags": ["Breakout"],
            "notes": "Clean base breakout",
            "mistakes": "",
            "executions": [
                {"exec_id": "1", "date_time": "2026-12-08T12:05:15", "action": "ENTRY", "price": 19.20, "quantity": 50},
            ],
        }]

        with patch.object(self.svc, "_resolve_market_regime", return_value="BULLISH"):
            r1 = self.svc.sync_from_journal_trades(sample_open, trader_label="My Trades")
            self.assertEqual(r1["added"], 1)
            self.assertEqual(r1["updated"], 0)

            trades = self.svc.list_trades()
            self.assertEqual(len(trades), 1)
            t = trades[0]
            self.assertEqual(t["trader"], "My Trades")
            self.assertEqual(t["setup_type"], "BO")
            self.assertEqual(t["entry_time"], "12:05")
            self.assertEqual(t["stop_price"], 18.74)

            # User marks it STUDIED and edits notes in Trade Study
            self.svc.update_trade(t["id"], {"study_status": "STUDIED", "saved": True, "notes": "Custom study takeaway"})

            # Later IBKR sync closes the trade
            sample_closed = [{
                **sample_open[0],
                "status": "CLOSED",
                "close_date": "2026-12-10",
                "avg_exit": 21.12,
                "executions": [
                    {"exec_id": "1", "date_time": "2026-12-08T12:05:15", "action": "ENTRY", "price": 19.20, "quantity": 50},
                    {"exec_id": "2", "date_time": "2026-12-10T14:30:00", "action": "EXIT", "price": 21.12, "quantity": 50},
                ],
            }]
            r2 = self.svc.sync_from_journal_trades(sample_closed, trader_label="My Trades")
            self.assertEqual(r2["added"], 0)
            self.assertEqual(r2["updated"], 1)

            updated = self.svc.get_trade(t["id"])
            self.assertEqual(updated["status"], "CLOSED")
            self.assertEqual(updated["exit_price"], 21.12)
            self.assertEqual(updated["gain_pct"], 10.0)
            # Preserved user study fields
            self.assertEqual(updated["study_status"], "STUDIED")
            self.assertTrue(updated["saved"])
            self.assertEqual(updated["notes"], "Custom study takeaway")


if __name__ == "__main__":
    unittest.main()
