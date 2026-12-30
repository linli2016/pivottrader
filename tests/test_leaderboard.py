import unittest
from tests.test_db_helper import IsolatedDatabaseTestCase
from application.services.leaderboard_service import LeaderboardService
from application.services.database import db_service
from application.router import get_leaderboard


class TestLeaderboardService(IsolatedDatabaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = LeaderboardService(db_path=db_service.get_db_path())
        cls.test_date = "2026-09-18"

    def test_board_near_52w_high(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="near_52w_high", min_rs=90)
        self.assertEqual(res["board"], "near_52w_high")
        self.assertEqual(res["board_title"], "Near 52w high")
        self.assertGreater(len(res["stocks"]), 0)
        self.assertGreater(len(res["sector_distribution"]), 0)
        
        # Verify that stocks meet Near-Highs criteria
        for s in res["stocks"]:
            self.assertLessEqual(s["dist_from_52w_high"], 10.0)
            self.assertGreaterEqual(s["rs_rank"], 90)
            self.assertIsNotNone(s.get("ret_1w"))
            self.assertIsNotNone(s.get("change_pct"))

    def test_board_new_highs(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="new_highs", min_rs=0)
        self.assertEqual(res["board"], "new_highs")
        self.assertEqual(res["board_title"], "New highs")
        self.assertGreater(len(res["stocks"]), 0)
        
        # Verify all stocks are at or right near new 52w highs
        for s in res["stocks"]:
            self.assertTrue(s.get("dist_from_52w_high") <= 0.2 or s.get("days_at_highs") is not None)

    def test_board_gainers(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="gainers", min_rs=0)
        self.assertEqual(res["board"], "gainers")
        self.assertEqual(res["board_title"], "Gainers")
        self.assertGreater(len(res["stocks"]), 0)

        # Verify sorted by change_pct descending and positive gain
        stocks = res["stocks"]
        self.assertGreater(stocks[0]["change_pct"], 0)
        for i in range(min(10, len(stocks) - 1)):
            self.assertGreaterEqual(stocks[i]["change_pct"], stocks[i + 1]["change_pct"])

    def test_board_strongest(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="strongest", min_rs=90)
        self.assertEqual(res["board"], "strongest")
        self.assertEqual(res["board_title"], "Strongest")
        self.assertGreater(len(res["stocks"]), 0)

        for s in res["stocks"]:
            self.assertGreaterEqual(s["rs_rank"], 90)
            self.assertGreaterEqual(s["close"], 5.0)

    def test_board_pre_market(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="pre_market", min_rs=0)
        self.assertEqual(res["board"], "pre_market")
        self.assertEqual(res["board_title"], "Pre-market")
        self.assertGreater(len(res["stocks"]), 0)

        for s in res["stocks"]:
            self.assertGreaterEqual(s["gap_pct"], 1.0)

    def test_board_new_rs_highs(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="new_rs_highs", min_rs=0)
        self.assertEqual(res["board"], "new_rs_highs")
        self.assertEqual(res["board_title"], "New RS highs")
        self.assertGreater(len(res["stocks"]), 0)
        self.assertIn("blue_dot_count", res["summary"])
        self.assertIn("ath_rs_count", res["summary"])

        for s in res["stocks"]:
            self.assertTrue(s.get("is_rs_52w_high"))
            self.assertIsNotNone(s.get("rs_line"))
            self.assertIsInstance(s.get("is_rs_blue_dot"), bool)
            self.assertIsInstance(s.get("is_rs_ath"), bool)

    def test_exact_1w_return_benchmark(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="near_52w_high", min_rs=80)
        stocks_by_sym = {s["symbol"]: s for s in res["stocks"]}
        
        # TWST, NTRA, HZO benchmark from KovaView screenshot
        if "TWST" in stocks_by_sym:
            self.assertAlmostEqual(stocks_by_sym["TWST"]["ret_1w"], 31.26, delta=0.5)
            self.assertAlmostEqual(stocks_by_sym["TWST"]["change_pct"], 7.35, delta=0.5)
        if "NTRA" in stocks_by_sym:
            self.assertAlmostEqual(stocks_by_sym["NTRA"]["ret_1w"], 12.30, delta=0.5)
            self.assertAlmostEqual(stocks_by_sym["NTRA"]["change_pct"], 0.84, delta=0.5)
        if "HZO" in stocks_by_sym:
            self.assertAlmostEqual(stocks_by_sym["HZO"]["ret_1w"], 0.67, delta=0.5)
            self.assertAlmostEqual(stocks_by_sym["HZO"]["change_pct"], 0.46, delta=0.5)

    def test_router_get_leaderboard(self):
        res = get_leaderboard(date=self.test_date, board="gainers")
        self.assertEqual(res["board"], "gainers")
        self.assertIn("summary", res)
        self.assertIn("sector_distribution", res)
        self.assertIn("stocks", res)

    def test_pivot_score_removed(self):
        res = self.service.get_leaderboard(target_date=self.test_date, board="near_52w_high", min_rs=90)
        self.assertIn("rs_90_count", res["summary"])
        self.assertNotIn("prs_90_count", res["summary"])
        self.assertNotIn("accelerating_count", res["summary"])
        for s in res["stocks"]:
            self.assertNotIn("pivot_rs", s)
            self.assertNotIn("rs_shift", s)
            self.assertNotIn("is_prs_90", s)
            self.assertIn("rs_rank", s)

    def test_sector_or_industry_exclusive_filtering(self):
        # 1. Get an existing sector from distribution
        base_res = self.service.get_leaderboard(target_date=self.test_date, board="gainers")
        self.assertGreater(len(base_res["sector_distribution"]), 1)
        test_sec = base_res["sector_distribution"][0]["sector"]
        other_sec = base_res["sector_distribution"][1]["sector"]

        # Filter by sector only
        res_sec = self.service.get_leaderboard(target_date=self.test_date, board="gainers", sector=test_sec)
        self.assertGreater(len(res_sec["stocks"]), 0)
        for s in res_sec["stocks"]:
            self.assertEqual(s["sector"].lower(), test_sec.lower())

        # 2. Filter by industry only
        first_ind = res_sec["stocks"][0]["industry"]
        res_ind = self.service.get_leaderboard(target_date=self.test_date, board="gainers", industry=first_ind)
        self.assertGreater(len(res_ind["stocks"]), 0)
        for s in res_ind["stocks"]:
            self.assertEqual(s["industry"].lower(), first_ind.lower())

        # 3. If both are passed (conflicting sector + industry), industry takes precedence and does not intersect with the mismatched sector
        # For example, industry from test_sec with sector=other_sec
        res_both = self.service.get_leaderboard(target_date=self.test_date, board="gainers", sector=other_sec, industry=first_ind)
        self.assertGreater(len(res_both["stocks"]), 0)
        for s in res_both["stocks"]:
            self.assertEqual(s["industry"].lower(), first_ind.lower())

    def test_strength_score_sorting_and_all_in_group_expansion(self):
        base_res = self.service.get_leaderboard(target_date=self.test_date, board="near_52w_high", min_rs=80)
        inds = base_res["industry_distribution"]
        self.assertGreater(len(inds), 1)
        for item in inds:
            self.assertIn("strength_score", item)
            self.assertIn("breadth_pct", item)
            self.assertIn("total_members", item)
            self.assertGreaterEqual(item["total_members"], item["count"])
        # Verify sorted descending by strength_score
        for i in range(len(inds) - 1):
            self.assertGreaterEqual(inds[i]["strength_score"], inds[i + 1]["strength_score"])

        # Pick an industry and verify include_all_group_stocks expands & sorts by RS strength
        target_ind = inds[0]["industry"]
        res_qual = self.service.get_leaderboard(
            target_date=self.test_date, board="near_52w_high", min_rs=80,
            industry=target_ind, include_all_group_stocks=False
        )
        res_all = self.service.get_leaderboard(
            target_date=self.test_date, board="near_52w_high", min_rs=80,
            industry=target_ind, include_all_group_stocks=True
        )
        self.assertGreaterEqual(len(res_all["stocks"]), len(res_qual["stocks"]))
        self.assertEqual(res_all["summary"]["group_qualified_count"], len(res_qual["stocks"]))
        self.assertEqual(res_all["summary"]["group_total_count"], len(res_all["stocks"]))

        # Qualified stocks should be flagged is_board_qualified=True
        qual_syms = {s["symbol"] for s in res_qual["stocks"]}
        for s in res_all["stocks"]:
            self.assertEqual(s["industry"].lower(), target_ind.lower())
            self.assertEqual(s["is_board_qualified"], s["symbol"] in qual_syms)

        # Verify sorted by rs_rank descending
        for i in range(len(res_all["stocks"]) - 1):
            self.assertGreaterEqual(res_all["stocks"][i]["rs_rank"], res_all["stocks"][i + 1]["rs_rank"])


if __name__ == "__main__":
    unittest.main()

