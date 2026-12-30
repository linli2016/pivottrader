# 🛡️ PivotTrader - Trading & Execution Rules

## 🛡️ Risk Management & Execution Rules

1. **Maximum Risk Per Trade:**
   - Never risk more than **0.5% to 1.0%** of total portfolio equity on any single trade.

2. **Stop-Loss Discipline:**
   - Always place a hard stop-loss immediately upon entry.
   - Max allowable stop loss distance: **1% - 3%**.
   - The stop loss distance is less than 50% of ADR%

3. **Position Sizing Formula:**
   $$\text{Position Size (Shares)} = \frac{\text{Account Equity} \times \text{Risk \%}}{\text{Entry Price} - \text{Stop Loss Price}}$$

4. **Profit Taking & Trailing Stops:**
   - **Partial Gains:** Lock in 10%~30% position at $+3R$ to $+5R$ gain.
   - **Trailing:** Trail remaining position along the 10 EMA (for fast momentum) or 20 EMA (for core trend).
   - Exit full position if price closes below the 20 EMA.

5. **Global Liquidity & Dollar Volume Filter:**
   - **Minimum Price:** $\ge \$5.00$
   - **Minimum 50-day Volume:** $\ge 100,000$ shares/day
   - **Minimum Daily Dollar Volume:** $\ge \$50,000,000$ (\$50M) in 50-day average daily turnover ($\text{Price} \times \text{Volume}$). Ensures sufficient liquidity for institutional position sizing without severe slippage.

6. **Market Trend Environment Filter:**
   - **Green Light:** Market Monitor 10/20-day SMA ratio positive, S&P 500 above 21 EMA. Full size allowed. Qullamaggie: QQQ EMA10> EMA20, and both are up
   - **Yellow Light:** Distribution days accumulating, market below 21 EMA. Cut size to 50%.
   - **Red Light:** S&P 500 below 50 SMA and 200 SMA. Cash is king — no new breakout trades.

