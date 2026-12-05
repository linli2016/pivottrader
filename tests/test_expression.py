import unittest
from application.engine.expression import ScanExpressionEngine, ExpressionError

class TestScanExpressionEngine(unittest.TestCase):
    def test_user_prompt_expression(self):
        expr = "((C - C1) >= 5 AND V > 10000 AND C >= 62.50 AND V > V1) OR ((( 100 * (C - C1) / C1) >= 8 AND V > 3000 AND (100 * V / AVGV50) >= 300) AND C > 1)"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIsNone(res["error"])
        self.assertTrue(res["has_lags"])
        self.assertIn("C", res["variables"])
        self.assertIn("C1", res["variables"])
        self.assertIn("V", res["variables"])
        self.assertIn("V1", res["variables"])
        self.assertIn("AVGV50", res["variables"])
        # Check generated SQL
        sql = res["sql"]
        self.assertIn("b.close", sql)
        self.assertIn("b.lag_c1", sql)
        self.assertIn("b.volume", sql)
        self.assertIn("b.lag_v1", sql)

    def test_boolean_flags_and_stage2(self):
        expr = "CONFIRMED_STAGED AND C >= 10.0 AND DOLLAR_VOL >= 3000000"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertFalse(res["has_lags"])
        self.assertIn("CONFIRMED_STAGED", res["variables"])
        self.assertIn("sma_50", res["sql"])

        # Test Weinstein stages
        res_s2 = ScanExpressionEngine.validate("STAGE2 AND C >= 10.0")
        self.assertTrue(res_s2["valid"])
        self.assertIn("weinstein_stage = 2", res_s2["sql"])

    def test_pattern_primitives(self):
        expr = "RUNUP >= 100 AND RUNUP_DAYS <= 40 AND PULLBACK <= 25 AND DAYS_SINCE_PEAK >= 10"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("pp_runup_pct", res["sql"])
        self.assertIn("pp_runup_days", res["sql"])
        self.assertIn("pp_drawdown_pct", res["sql"])
        self.assertIn("pp_days_since_peak", res["sql"])

        # Test backward-compatible aliases
        compat_expr = "PP_RUNUP >= 100 AND PP_DRAWDOWN <= 25 AND PP_DAYS >= 10"
        res_compat = ScanExpressionEngine.validate(compat_expr)
        self.assertTrue(res_compat["valid"])
        self.assertIn("pp_runup_pct", res_compat["sql"])

    def test_52w_high_days_expressions(self):
        # Test primary name DAYS_52W_HIGH and aliases DAYS_SINCE_52W_HIGH, HIGH_52W_DAYS
        expr1 = "DAYS_52W_HIGH <= 20 AND DIST_52W_HIGH <= 10.0"
        res1 = ScanExpressionEngine.validate(expr1)
        self.assertTrue(res1["valid"])
        self.assertIn("b.days_since_52w_high <= 20", res1["sql"])
        self.assertIn("b.dist_from_52w_high <= 10.0", res1["sql"])

        expr2 = "DAYS_SINCE_52W_HIGH >= 5 AND DAYS_SINCE_52W_HIGH <= 30"
        res2 = ScanExpressionEngine.validate(expr2)
        self.assertTrue(res2["valid"])
        self.assertIn("b.days_since_52w_high >= 5", res2["sql"])
        self.assertIn("b.days_since_52w_high <= 30", res2["sql"])

        expr3 = "HIGH_52W_DAYS == 0"
        res3 = ScanExpressionEngine.validate(expr3)
        self.assertTrue(res3["valid"])
        self.assertIn("b.days_since_52w_high = 0", res3["sql"])

    def test_single_equal_operator(self):
        expr = "C = 50.0 AND V >= 10000"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("b.close = 50.0", res["sql"])

    def test_case_insensitivity(self):
        expr = "c >= 5.0 and v > 50000 and (c - c1) / c1 * 100 >= 5"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("C", res["variables"])
        self.assertIn("C1", res["variables"])

    def test_functions_abs_max_min(self):
        expr = "ABS(C - C1) >= 2.0 AND MAX(C, O) >= 25.0"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("ABS(", res["sql"])
        self.assertIn("GREATEST(", res["sql"])

    def test_unknown_variable_rejection(self):
        expr = "C >= 5 AND INVALID_VAR_NAME > 100"
        res = ScanExpressionEngine.validate(expr)
        self.assertFalse(res["valid"])
        self.assertIn("Unknown variable 'INVALID_VAR_NAME'", res["error"])

    def test_malicious_or_disallowed_syntax(self):
        expr = "__import__('os').system('ls')"
        res = ScanExpressionEngine.validate(expr)
        self.assertFalse(res["valid"])

    def test_syntax_error_handling(self):
        expr = "C >= AND V > 100"
        res = ScanExpressionEngine.validate(expr)
        self.assertFalse(res["valid"])
        self.assertIn("Syntax error", res["error"])

    def test_variables_by_category(self):
        categories = ScanExpressionEngine.get_variables_by_category()
        self.assertIn("price", categories)
        self.assertIn("volume", categories)
        self.assertIn("averages", categories)
        self.assertIn("pattern", categories)
        self.assertTrue(len(categories["price"]) > 0)

    def test_xavgc50_and_ema_variables(self):
        expr = "C > XAVGC50 AND XAVGC10 > XAVGC20 AND XAVGC20 > XAVGC50"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("b.ema_50", res["sql"])
        self.assertIn("b.ema_10", res["sql"])
        self.assertIn("b.ema_20", res["sql"])
        self.assertIn("XAVGC50", res["variables"])

    def test_order_by_and_limit_parsing(self):
        expr = "C >= 5.0 AND DOLLAR_VOL >= 10000000 AND RET_1M >= 20.0 ORDER BY RET_1M DESC LIMIT 50"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertEqual(res["order_by_sql"], "b.ret_1m DESC")
        self.assertEqual(res["limit"], 50)
        self.assertIn("b.close >= 5.0", res["sql"])
        self.assertIn("b.ret_1m >= 20.0", res["sql"])
        self.assertIsNone(res["qualify_sql"])

    def test_top_window_function_qualify_separation(self):
        expr = "C >= 5.0 AND DOLLAR_VOL >= 10000000 AND TOP(RET_1M, 50)"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        # WHERE should contain liquid/price filters only
        self.assertIn("b.close >= 5.0", res["sql"])
        self.assertNotIn("DENSE_RANK", res["sql"])
        # QUALIFY should contain window rank
        self.assertIsNotNone(res["qualify_sql"])
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_1m DESC NULLS LAST) <= 50", res["qualify_sql"])

    def test_all_gainers_compound_top_qualify(self):
        expr = "C >= 5.0 AND DOLLAR_VOL >= 10000000 AND ((RET_1M >= 20.0 AND TOP(RET_1M, 50)) OR (RET_3M >= 30.0 AND TOP(RET_3M, 50)) OR (RET_6M >= 50.0 AND TOP(RET_6M, 50)) OR (RET_1Y >= 100.0 AND TOP(RET_1Y, 50)))"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("b.close >= 5.0", res["sql"])
        self.assertNotIn("DENSE_RANK", res["sql"])
        # Window functions partitioned into qualify
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_1m DESC NULLS LAST) <= 50", res["qualify_sql"])
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_3m DESC NULLS LAST) <= 50", res["qualify_sql"])
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_6m DESC NULLS LAST) <= 50", res["qualify_sql"])
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_1y DESC NULLS LAST) <= 50", res["qualify_sql"])
        self.assertEqual(sorted(res["variables"]), ["C", "DOLLAR_VOL", "RET_1M", "RET_1Y", "RET_3M", "RET_6M"])

    def test_rank_function(self):
        expr = "C >= 5.0 AND RANK(RET_1M) <= 10"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("DENSE_RANK() OVER (ORDER BY b.ret_1m DESC NULLS LAST)", res["qualify_sql"])

    def test_invalid_top_syntax(self):
        # TOP requires 2 arguments: (metric, N)
        expr = "C >= 5.0 AND TOP(RET_1M)"
        res = ScanExpressionEngine.validate(expr)
        self.assertFalse(res["valid"])
        self.assertIn("TOP() requires at least 2 arguments", res["error"])

    def test_alias_stage2_expansion(self):
        # CONFIRMED_STAGED is the Minervini Trend Template
        res = ScanExpressionEngine.validate("CONFIRMED_STAGED")
        self.assertTrue(res["valid"])
        self.assertIn("CONFIRMED_STAGED", res["variables"])
        self.assertIn("SMA_50", res["variables"])
        self.assertIn("SMA_150", res["variables"])
        self.assertIn("SMA_200", res["variables"])
        self.assertIn("SMA_200_20D_AGO", res["variables"])
        self.assertIn("DIST_52W_HIGH", res["variables"])
        self.assertIn("DIST_52W_LOW", res["variables"])
        sql = res["sql"]
        self.assertIn("b.sma_50 IS NOT NULL", sql)
        self.assertIn("b.close > b.sma_50", sql)
        self.assertIn("b.sma_50 > b.sma_150", sql)
        self.assertIn("b.sma_150 > b.sma_200", sql)
        self.assertIn("b.sma_200_20d_ago IS NULL", sql)
        self.assertTrue(
            "b.dist_from_52w_low >= 25.0" in sql or "b.dist_from_52w_low >= 30.0" in sql
        )

        # CONFIRMED_STAGE2 is an alias for CONFIRMED_STAGED
        res_alias = ScanExpressionEngine.validate("CONFIRMED_STAGE2")
        self.assertTrue(res_alias["valid"])
        self.assertIn("b.sma_50 > b.sma_150", res_alias["sql"])

        # STAGE1..4 are Stan Weinstein stages
        for s in (1, 2, 3, 4):
            res_s = ScanExpressionEngine.validate(f"STAGE{s}")
            self.assertTrue(res_s["valid"])
            self.assertIn(f"b.weinstein_stage = {s}", res_s["sql"])

    def test_dist_52w_low_and_surge_off_low(self):
        # DIST_52W_LOW direct expression
        res_low = ScanExpressionEngine.validate("DIST_52W_LOW >= 25.0")
        self.assertTrue(res_low["valid"])
        self.assertIn("DIST_52W_LOW", res_low["variables"])
        self.assertEqual(res_low["sql"], "(b.dist_from_52w_low >= 25.0)")

        # Backward compatibility with SURGE_OFF_LOW
        res_surge = ScanExpressionEngine.validate("SURGE_OFF_LOW >= 25.0")
        self.assertTrue(res_surge["valid"])
        self.assertIn("SURGE_OFF_LOW", res_surge["variables"])
        self.assertEqual(res_surge["sql"], "(b.dist_from_52w_low >= 25.0)")

        # Both present in catalog
        cat = ScanExpressionEngine.get_catalog()
        self.assertIn("DIST_52W_LOW", cat)
        self.assertIn("SURGE_OFF_LOW", cat)

    def test_alias_low_cheat(self):
        res = ScanExpressionEngine.validate("LOW_CHEAT")
        self.assertTrue(res["valid"])
        self.assertIn("LOW_CHEAT", res["variables"])
        self.assertIn("SMA_50", res["variables"])
        self.assertIn("SMA_150", res["variables"])
        self.assertIn("SMA_200", res["variables"])
        # Must NOT require C > SMA_50
        self.assertNotIn("b.close > b.sma_50", res["sql"])
        # Must retain macro trend template
        self.assertIn("b.sma_50 > b.sma_150", res["sql"])
        self.assertIn("b.sma_150 > b.sma_200", res["sql"])

    def test_alias_episodic_pivot_and_ipo_base(self):
        # BREAKOUT alias has been removed
        res_bo = ScanExpressionEngine.validate("BREAKOUT")
        self.assertFalse(res_bo["valid"])
        self.assertIn("Unknown variable 'BREAKOUT'", res_bo.get("error", ""))

        res_ep = ScanExpressionEngine.validate("EPISODIC_PIVOT")
        self.assertTrue(res_ep["valid"])
        self.assertIn("EPISODIC_PIVOT", res_ep["variables"])
        self.assertIn("GAP_PCT", res_ep["variables"])
        self.assertIn("RVOL", res_ep["variables"])

        res_ipo = ScanExpressionEngine.validate("IPO_BASE")
        self.assertTrue(res_ipo["valid"])
        self.assertIn("IPO_BASE", res_ipo["variables"])
        self.assertIn("IPO_DAYS", res_ipo["variables"])

    def test_is_null_and_is_not_null_syntax(self):
        # IS NOT NULL / IS NULL
        res1 = ScanExpressionEngine.validate("SMA_50 IS NOT NULL AND SMA_200_20D_AGO IS NULL")
        self.assertTrue(res1["valid"])
        self.assertIn("b.sma_50 IS NOT NULL", res1["sql"])
        self.assertIn("b.sma_200_20d_ago IS NULL", res1["sql"])

        # != NULL and == NULL
        res2 = ScanExpressionEngine.validate("SMA_50 != NULL AND SMA_200_20D_AGO == NULL")
        self.assertTrue(res2["valid"])
        self.assertIn("b.sma_50 IS NOT NULL", res2["sql"])
        self.assertIn("b.sma_200_20d_ago IS NULL", res2["sql"])

    def test_composite_expression_with_stage2(self):
        expr = "C >= 15 AND CONFIRMED_STAGED AND V > 100000"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("CONFIRMED_STAGED", res["variables"])
        self.assertIn("C", res["variables"])
        self.assertIn("V", res["variables"])
        self.assertIn("b.close >= 15", res["sql"])
        self.assertIn("b.volume > 100000", res["sql"])
        self.assertIn("b.sma_50 IS NOT NULL", res["sql"])

    def test_alias_negation(self):
        expr = "NOT CONFIRMED_STAGED"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"])
        self.assertIn("NOT", res["sql"])

    def test_circular_alias_detection(self):
        from application.engine.expression import ALIAS_CATALOG
        # Temporarily inject circular alias
        ALIAS_CATALOG["_TEST_CIRC_A"] = {"expr": "_TEST_CIRC_B > 1", "type": "boolean", "label": "A"}
        ALIAS_CATALOG["_TEST_CIRC_B"] = {"expr": "_TEST_CIRC_A > 1", "type": "boolean", "label": "B"}
        try:
            with self.assertRaises(ExpressionError):
                ScanExpressionEngine.expand_aliases("_TEST_CIRC_A")
        finally:
            del ALIAS_CATALOG["_TEST_CIRC_A"]
            del ALIAS_CATALOG["_TEST_CIRC_B"]

    def test_get_alias_sql_table_aliases(self):
        sql_b = ScanExpressionEngine.get_alias_sql("CONFIRMED_STAGED", table_alias="b")
        self.assertIn("b.close > b.sma_50", sql_b)

        sql_db = ScanExpressionEngine.get_alias_sql("CONFIRMED_STAGED", table_alias="db")
        self.assertIn("db.close > db.sma_50", sql_db)

        sql_none = ScanExpressionEngine.get_alias_sql("CONFIRMED_STAGED", table_alias="")
        self.assertIn("close > sma_50", sql_none)

        sql_s2 = ScanExpressionEngine.get_alias_sql("STAGE2", table_alias="b")
        self.assertEqual(sql_s2, "(b.weinstein_stage = 2)")

    def test_catalog_and_category_metadata(self):
        cat = ScanExpressionEngine.get_catalog()
        self.assertIn("STAGE2", cat)
        self.assertTrue(cat["STAGE2"]["is_alias"])
        self.assertIn("expr", cat["STAGE2"])

        grouped = ScanExpressionEngine.get_variables_by_category()
        trend_symbols = [item["symbol"] for item in grouped["trend"]]
        self.assertIn("STAGE2", trend_symbols)


    def test_minervini_trend_templates(self):
        # Test combined 1M Trend via STAGE2_DAYS
        res_1m = ScanExpressionEngine.validate("STAGE2 AND STAGE2_DAYS <= 25 AND RS_RANK >= 70 AND C >= 5.0 AND DOLLAR_VOL >= 10000000")
        self.assertTrue(res_1m["valid"])
        self.assertIn("STAGE2", res_1m["variables"])
        self.assertIn("STAGE2_DAYS", res_1m["variables"])
        self.assertIn("b.stage2_days", res_1m["sql"])

        # Test combined 1~4M Trend via STAGE2_DAYS
        res_1_4m = ScanExpressionEngine.validate("STAGE2 AND STAGE2_DAYS > 25 AND STAGE2_DAYS <= 80 AND RS_RANK >= 70 AND C >= 5.0 AND DOLLAR_VOL >= 10000000")
        self.assertTrue(res_1_4m["valid"])
        self.assertIn("STAGE2", res_1_4m["variables"])
        self.assertIn("STAGE2_DAYS", res_1_4m["variables"])
        self.assertIn("b.stage2_days", res_1_4m["sql"])

        # Test combined 5M Trend via STAGE2_DAYS / S2_DAYS alias
        res_5m = ScanExpressionEngine.validate("STAGE2 AND S2_DAYS > 80 AND RS_RANK >= 70 AND C >= 5.0 AND DOLLAR_VOL >= 10000000")
        self.assertTrue(res_5m["valid"])
        self.assertIn("STAGE2", res_5m["variables"])
        self.assertIn("S2_DAYS", res_5m["variables"])
        self.assertIn("b.stage2_days", res_5m["sql"])

    def test_sma200_lags_catalog(self):
        cat = ScanExpressionEngine.get_catalog()
        self.assertIn("SMA_200_80D_AGO", cat)
        self.assertIn("SMA200_80D", cat)
        self.assertIn("SMA_200_100D_AGO", cat)
        self.assertIn("SMA200_100D", cat)
        self.assertIn("STAGE2_DAYS", cat)
        self.assertIn("S2_DAYS", cat)
        self.assertNotIn("STAGE2_1M", cat)
        self.assertNotIn("STAGE2_1_4M", cat)
        self.assertNotIn("STAGE2_5M", cat)

        res = ScanExpressionEngine.validate("SMA200 > SMA200_80D AND SMA200 > SMA200_100D")
        self.assertTrue(res["valid"])
        self.assertIn("b.sma_200_80d_ago", res["sql"])
        self.assertIn("b.sma_200_100d_ago", res["sql"])

    def test_nullif_and_close_range(self):
        # Test NULLIF function directly
        expr1 = "(C - L) / NULLIF(H - L, 0) >= 0.75"
        res1 = ScanExpressionEngine.validate(expr1)
        self.assertTrue(res1["valid"])
        self.assertIn("NULLIF(", res1["sql"])

        # Test CLOSE_RANGE and RANGE_POS variables
        expr2 = "CLOSE_RANGE >= 0.75 AND RANGE_POS >= 0.70"
        res2 = ScanExpressionEngine.validate(expr2)
        self.assertTrue(res2["valid"])
        self.assertIn("b.close - b.low", res2["sql"])
        self.assertIn("NULLIF(b.high - b.low, 0)", res2["sql"])

        # Test complete High Volume Breakout expression (Ultra-fast single-bar formula)
        expr3 = "STAGE2 AND RS_RANK >= 75 AND C >= 5.0 AND DOLLAR_VOL >= 5000000 AND RVOL >= 2.5 AND C >= O * 1.025 AND ((IS_52W_HIGH AND CLOSE_RANGE >= 0.75) OR (DIST_52W_HIGH <= 15.0 AND CLOSE_RANGE >= 0.70))"
        res3 = ScanExpressionEngine.validate(expr3)
        self.assertTrue(res3["valid"])
        self.assertFalse(res3["has_lags"])
        self.assertIn("is_52w_high", res3["sql"])
        self.assertIn("b.dist_from_52w_high <= 15.0", res3["sql"])
        self.assertIn("b.rel_vol_50d >= 2.5", res3["sql"])

        # Test Highest Volume Ever (HIGHEST_VOL_1Y / HVE) expression
        expr_hve = "C >= 5.0 AND DOLLAR_VOL >= 5000000 AND HIGHEST_VOL_1Y AND C >= O * 1.025 AND ((IS_52W_HIGH AND CLOSE_RANGE >= 0.75) OR (DIST_52W_HIGH <= 15.0 AND CLOSE_RANGE >= 0.70))"
        res_hve = ScanExpressionEngine.validate(expr_hve)
        self.assertTrue(res_hve["valid"])
        self.assertFalse(res_hve["has_lags"])
        self.assertIn("is_52w_high_vol", res_hve["sql"])
        self.assertIn("is_52w_high", res_hve["sql"])

        # Test alias HVE and IS_52W_HIGH_VOL
        res_alias = ScanExpressionEngine.validate("HVE AND IS_52W_HIGH_VOL")
        self.assertTrue(res_alias["valid"])
        self.assertIn("is_52w_high_vol", res_alias["sql"])

        # Test multiline expression support
        expr_multiline = """
        STAGE2 AND RS_RANK >= 75 AND C >= 5.0
        AND ((IS_52W_HIGH AND RVOL >= 1.8)
             OR (DIST_52W_HIGH <= 15.0 AND RVOL >= 1.5))
        """
        res_multi = ScanExpressionEngine.validate(expr_multiline)
        # Test Model Book expression scan integration
        from application.services.model_book_service import model_book_service
        res = model_book_service.scan_setups(
            setup_type="highest_volume_ever",
            start_date="2026-01-01",
            end_date="2026-01-15"
        )
        cands = res.get("all_candidates", [])
        # Verify that AAL on 2026-01-02 is NOT returned because it is not 52w high volume
        aal_match = [c for c in cands if c["symbol"] == "AAL" and c["setup_date"] == "2026-01-02"]
        self.assertEqual(len(aal_match), 0, "AAL on 2026-01-02 should not match highest_volume_ever")

    def test_weinstein_short_setups_and_aliases(self):
        # 1. Test CONFIRMED_STAGE4 alias
        res_s4 = ScanExpressionEngine.validate("CONFIRMED_STAGE4 AND C >= 5.0")
        self.assertTrue(res_s4["valid"], res_s4.get("error"))
        self.assertIn("b.close < b.sma_50", res_s4["sql"])
        self.assertIn("b.sma_50 < b.sma_150", res_s4["sql"])
        self.assertIn("b.sma_150 < b.sma_200", res_s4["sql"])

        # 2. Test WEINSTEIN_BREAKDOWN alias
        res_bd = ScanExpressionEngine.validate("WEINSTEIN_BREAKDOWN")
        self.assertTrue(res_bd["valid"], res_bd.get("error"))
        self.assertIn("b.weinstein_stage = 4", res_bd["sql"])
        self.assertIn("b.close < b.sma_200", res_bd["sql"])
        self.assertIn("b.close < b.sma_150", res_bd["sql"])

        # 3. Test WEINSTEIN_PULLBACK alias
        res_pb = ScanExpressionEngine.validate("WEINSTEIN_PULLBACK")
        self.assertTrue(res_pb["valid"], res_pb.get("error"))
        self.assertIn("b.close < b.sma_200", res_pb["sql"])
        self.assertIn("b.lag_c1", res_pb["sql"])
        self.assertTrue(res_pb["has_lags"])

        # 4. Test STAGE4_CONTINUATION and IS_52W_LOW
        res_cont = ScanExpressionEngine.validate("STAGE4_CONTINUATION")
        self.assertTrue(res_cont["valid"], res_cont.get("error"))
        self.assertIn("b.dist_from_52w_low", res_cont["sql"])

        res_52w_low = ScanExpressionEngine.validate("IS_52W_LOW")
        self.assertTrue(res_52w_low["valid"])
        self.assertIn("b.dist_from_52w_low <= 3.0", res_52w_low["sql"])

        # 5. Test DOWNSIDE_GAP
        res_gap = ScanExpressionEngine.validate("DOWNSIDE_GAP")
        self.assertTrue(res_gap["valid"], res_gap.get("error"))
        self.assertIn("b.gap_pct", res_gap["sql"])
        self.assertIn("(-7.0)", res_gap["sql"])

        # 6. Test screeners.yaml short folder screeners (if enabled)
        from application.services.setup_service import setup_service
        config = setup_service.get_setups_config()
        short_folder = next((f for f in config.get("folders", []) if f.get("id", "").lower() == "short"), None)
        if short_folder is not None:
            self.assertGreaterEqual(len(short_folder.get("screeners", [])), 5)
            for screener in short_folder["screeners"]:
                val = ScanExpressionEngine.validate(screener["expression"])
                self.assertTrue(val["valid"], f"Screener '{screener['id']}' expression failed: {val.get('error')}")

    def test_numeric_literals_with_underscores(self):
        # Python AST & DuckDB support digit separators (PEP 515)
        res = ScanExpressionEngine.validate("DOLLAR_VOL >= 5_000_000 AND V >= 100_000")
        self.assertTrue(res["valid"])
        self.assertIn(">= 5000000", res["sql"])
        self.assertIn(">= 100000", res["sql"])

    def test_jeff_sun_metrics_and_aliases(self):
        # EXT_ATR_50 guardrail validation
        res_ext = ScanExpressionEngine.validate("EXT_ATR_50 <= 4.0")
        self.assertTrue(res_ext["valid"], res_ext.get("error"))
        self.assertIn("b.sma_50", res_ext["sql"])
        self.assertIn("b.atr_20d", res_ext["sql"])

        # INSIDE_DAY alias validation
        res_inside = ScanExpressionEngine.validate("INSIDE_DAY AND ADR20 >= 4.0")
        self.assertTrue(res_inside["valid"], res_inside.get("error"))
        self.assertIn("b.lag_h1", res_inside["sql"])
        self.assertIn("b.lag_l1", res_inside["sql"])
        self.assertTrue(res_inside["has_lags"])

    def test_efficiency_ratio_linearity(self):
        # ER20 direct variable
        res_er = ScanExpressionEngine.validate("ER20 >= 0.35")
        self.assertTrue(res_er["valid"], res_er.get("error"))
        self.assertIn("b.er_20d >= 0.35", res_er["sql"])
        self.assertIn("ER20", res_er["variables"])

        # ER20 aliases: LINEARITY, EFF_RATIO, ER_20D
        for alias in ("LINEARITY", "EFF_RATIO", "ER_20D"):
            res_alias = ScanExpressionEngine.validate(f"{alias} >= 0.35")
            self.assertTrue(res_alias["valid"], f"Alias {alias} failed: {res_alias.get('error')}")
            self.assertIn("b.er_20d >= 0.35", res_alias["sql"])

        # Combined expression with Stage 2 and ER20
        res_comb = ScanExpressionEngine.validate("STAGE2 AND ER20 >= 0.35 AND ADR20 >= 4.0")
        self.assertTrue(res_comb["valid"], res_comb.get("error"))
        self.assertIn("b.er_20d >= 0.35", res_comb["sql"])

    def test_screener_expression_aliases(self):
        # Test resolving SCREENER_LEADERS and SCREENER_IPO_BASE
        res = ScanExpressionEngine.validate("NOT SCREENER_LEADERS AND NOT SCREENER_IPO_BASE")
        self.assertTrue(res["valid"], res.get("error"))
        self.assertIn("SCREENER_LEADERS", res["variables"])
        self.assertIn("SCREENER_IPO_BASE", res["variables"])
        self.assertIn("COALESCE(b.dollar_vol_50d_ma", res["sql"])

        # Test composite stage 2 bases expression
        expr = "(STAGE2 OR LOW_CHEAT) AND C >= 5.0 AND DOLLAR_VOL >= 5_000_000 AND ADR20 >= 3.0 AND DIST_52W_HIGH <= 25.0 AND EXT_ATR_50 <= 3.5 AND NOT SCREENER_LEADERS AND NOT SCREENER_IPO_BASE"
        res_full = ScanExpressionEngine.validate(expr)
        self.assertTrue(res_full["valid"], res_full.get("error"))
        self.assertIn("weinstein_stage = 2", res_full["sql"])
        self.assertIn("NOT", res_full["sql"])

    def test_rs_line_normalized_rs(self):
        # Test RS_LINE and NORMALIZED_RS variables
        res1 = ScanExpressionEngine.validate("RS_LINE >= 0.0")
        self.assertTrue(res1["valid"], res1.get("error"))
        self.assertIn("b.normalized_rs >= 0.0", res1["sql"])
        self.assertIn("RS_LINE", res1["variables"])

        res2 = ScanExpressionEngine.validate("NORMALIZED_RS >= 0.0")
        self.assertTrue(res2["valid"], res2.get("error"))
        self.assertIn("b.normalized_rs >= 0.0", res2["sql"])
        self.assertIn("NORMALIZED_RS", res2["variables"])

    def test_colloquial_ema_and_financial_shorthand(self):
        # 10 EMA > 20 EMA > 50 EMA AND DOLLAR_VOL > 50M USD AND ADR >= 3.5
        expr = "10 EMA > 20 EMA > 50 EMA AND DOLLAR_VOL > 50M USD AND ADR >= 3.5"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"], res.get("error"))
        self.assertIn("b.ema_10 > b.ema_20", res["sql"])
        self.assertIn("b.ema_20 > b.ema_50", res["sql"])
        self.assertIn("50000000", res["sql"])
        self.assertIn("b.adr_20d >= 3.5", res["sql"])

    def test_projected_rvol_and_watchlist_screener(self):
        import datetime
        from zoneinfo import ZoneInfo
        from application.engine.expression import get_intraday_volume_fraction

        et = ZoneInfo("America/New_York")
        # 1. Exact open (09:30 ET on a Wednesday) -> clamped at minimum 0.03
        dt_open = datetime.datetime(2026, 4, 15, 9, 30, 0, tzinfo=et)
        self.assertEqual(get_intraday_volume_fraction(as_of=dt_open), 0.03)

        # 2. First hour (10:30 ET, x = 60/390 = 0.1538) -> U-shape gives higher fraction than linear (0.1538)
        dt_1030 = datetime.datetime(2026, 4, 15, 10, 30, 0, tzinfo=et)
        frac_1030 = get_intraday_volume_fraction(as_of=dt_1030)
        self.assertGreater(frac_1030, 60.0 / 390.0)
        self.assertLess(frac_1030, 0.30)

        # 3. Exact midpoint (12:45 ET, x = 195/390 = 0.5) -> symmetric U-shape equals 0.5
        dt_mid = datetime.datetime(2026, 4, 15, 12, 45, 0, tzinfo=et)
        self.assertAlmostEqual(get_intraday_volume_fraction(as_of=dt_mid), 0.5, places=4)

        # 4. After close (16:05 ET) -> 1.0
        dt_close = datetime.datetime(2026, 4, 15, 16, 5, 0, tzinfo=et)
        self.assertEqual(get_intraday_volume_fraction(as_of=dt_close), 1.0)

        # 5. Historical date during live market hours -> 1.0
        self.assertEqual(get_intraday_volume_fraction(as_of=dt_1030, target_date="2026-04-14"), 1.0)

        # 6. Validate Watchlist RVOL screener expression
        expr = "IN_WATCHLIST AND PROJ_RVOL >= 1.5 ORDER BY PROJ_RVOL DESC"
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"], res.get("error"))
        self.assertIn("IN_WATCHLIST", res["variables"])
        self.assertIn("PROJ_RVOL", res["variables"])
        self.assertIn("watchlist_items", res["sql"])
        self.assertIsNotNone(res["order_by_sql"])

    def test_zanger_fundamental_variables_and_chained_screeners(self):
        from application.services.setup_service import setup_service

        # 1. Native EPS & Sales YoY, Sequential QoQ, TTM, and Float variables
        expr = (
            "EPS_DILUTED > 0 AND EPS_GROWTH >= 40.0 AND SALES_GROWTH >= 40.0 "
            "AND EPS_QOQ > 0 AND SALES_QOQ > 0 "
            "AND EPS_TTM_GROWTH >= 25 AND SALES_TTM_GROWTH >= 25 "
            "AND FLOAT <= 100M ORDER BY SALES_GROWTH DESC"
        )
        res = ScanExpressionEngine.validate(expr)
        self.assertTrue(res["valid"], res.get("error"))
        self.assertIn("f.eps_diluted > 0", res["sql"])
        self.assertIn("f.eps_qoq_growth >= 40.0", res["sql"])
        self.assertIn("f.sales_yoy_growth >= 40.0", res["sql"])
        self.assertIn("f.eps_seq_qoq_growth > 0", res["sql"])
        self.assertIn("f.sales_seq_qoq_growth > 0", res["sql"])
        self.assertIn("s.float_shares <= 100000000", res["sql"])
        self.assertEqual(res["order_by_sql"], "f.sales_yoy_growth DESC")

        # 2. Validate all Dan Zanger screeners and chaining in screeners.yaml
        ScanExpressionEngine.clear_cache()
        cfg = setup_service.get_setups_config(visible_only=False)
        zanger_folder = next((f for f in cfg["folders"] if f["id"] in ("dan_zanger", "base")), None)
        self.assertIsNotNone(zanger_folder)
        screener_ids = [s["id"] for s in zanger_folder["screeners"]]
        self.assertTrue("monster_growth" in screener_ids or "zanger_monster_growth" in screener_ids)
        for sc in zanger_folder["screeners"]:
            val = ScanExpressionEngine.validate(sc["expression"])
            self.assertTrue(val["valid"], f"Screener {sc['id']} failed validation: {val.get('error')}")

        # 3. Chaining SCREENER_ZANGER_MONSTER_GROWTH with another technical screener
        chained = ScanExpressionEngine.validate("SCREENER_ZANGER_MONSTER_GROWTH AND SCREENER_POWER_PLAY")
        self.assertTrue(chained["valid"], chained.get("error"))
        self.assertIn("f.sales_yoy_growth >= 40.0", chained["sql"])
        self.assertIn("b.pp_runup_pct >= 100.0", chained["sql"])

if __name__ == "__main__":
    unittest.main()


