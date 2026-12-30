# Maximum Trading Gains With Anchored VWAP — Chapter-by-Chapter Summary

**Author:** Brian Shannon (Alphatrends)  
**Subtitle:** *The Perfect Combination of Price, Time & Volume*  
**Core Thesis:** Anchored VWAP (AVWAP) measures the **exact volume-weighted average price paid by all market participants since a specific event**. By objectively showing whether buyers or sellers are in control since key inflection points, AVWAP helps you spot high-probability, low-risk entries and manage risk with precision.

*(Note: Organized sequentially across the book's chapters and core playbook modules—from Foundations and Anchor Selection to Event Strategies, Execution, and Risk Management—for fast recall.)*

---

## Core Mantras (Quick Recall)

- **"Price, Time, and Volume are the only objective facts in the market."** AVWAP combines all three into a single line.
- **"Who is in control since [Event X]?"** If price is **above** an AVWAP, the average buyer since that anchor is in profit (buyers in control). If price is **below**, the average buyer is underwater (sellers in control).
- **"Do not blindly buy a declining AVWAP—buy strength after the dip."** Wait for price to stabilize at or reclaim AVWAP and break short-term structure higher.
- **"Avoid spaghetti charts."** Only anchor to meaningful, objective psychological events—typically 2 to 4 relevant AVWAPs per chart.
- **"Risk management is job one."** AVWAP is a tool to define where you are wrong and improve risk-to-reward, not a crystal ball.

---

## Chapter 1: Foundations of VWAP & Anchored VWAP

- **What VWAP Is:** Volume Weighted Average Price calculates the true average price paid per share over a period, weighted by how much volume traded at each price:
  $$\text{VWAP} = \frac{\sum (\text{Price} \times \text{Volume})}{\sum \text{Volume}}$$
- **Why Standard Moving Averages Fall Short:** Simple and exponential moving averages (SMA/EMA) only measure **price and time**—they ignore **volume**. A low-volume drift counts the same as a massive institutional volume surge.
- **Why Standard Intraday VWAP Is Limited:** Institutional algorithms use daily VWAP (which resets every morning at 9:30 AM ET) as an execution benchmark, making it great for day trading—but useless for multi-day swing or position trading because it resets daily.
- **The Breakthrough of Anchored VWAP (AVWAP):** Built on Paul Levine's MIDAS concept, **AVWAP** lets *you* choose the exact starting candle/event (an earnings release, swing high/low, IPO, gap, or year-to-date open) and calculates the cumulative volume-weighted average price from that exact moment forward.

---

## Chapter 2: The Psychology Behind Anchored VWAP

- **Market Memory & Breakeven Behavior:** Traders and institutions are emotionally anchored to their average entry price.
  - **Above AVWAP (Buyers Winning):** Pullbacks to a rising AVWAP attract dip-buyers adding to winners and missed buyers looking for fair value → **dynamic support**.
  - **Below AVWAP (Buyers Trapped):** Rallies back to a declining AVWAP trigger trapped longs to sell at breakeven ("just let me get out even") and shorts to press their advantage → **dynamic resistance**.
- **Objective Sentiment Gauge:** Instead of guessing whether a stock is "overbought" or "oversold," AVWAP objectively tells you whether participants from a major event are feeling **greed/confidence (in profit)** or **fear/regret (underwater)**.
- **Trend Reversal Signal:** When a stock trapped below a declining AVWAP finally reclaims it and holds above it, psychology flips—trapped longs stop selling, shorts get squeezed, and institutional demand takes over.

---

## Chapter 3: Where to Anchor (Selecting High-Conviction Points)

The power of AVWAP depends on choosing **objective, obvious events** where psychology shifted—not random candles.

| Anchor Type | What It Measures | Best Used For |
| :--- | :--- | :--- |
| **Major Swing Low** | Average cost of buyers who initiated the rally | Tracking Stage 2 uptrend support & pullback entries |
| **Major Swing High** | Average cost of buyers trapped since the top | Tracking Stage 4 downtrend resistance & trend-change breakouts |
| **Earnings / Major News** | Institutional positioning after new fundamental info | Post-earnings drift, gap support/resistance |
| **Gap Up / Gap Down** | Average cost of participants from the gap open | Determining if gap buyers/sellers are in control or trapped |
| **IPO Day (First Print)** | Average cost of all public market shareholders | Separating healthy IPO winners from trapped IPO bag-holders |
| **Breakout / Breakdown Day** | Average cost of participants who forced the range break | Retest entries and confirming whether a breakout is real |
| **Calendar Anchors (YTD, MTD, WTD)** | Institutional performance benchmarks for the year/month/week | Gauging broad institutional bias & portfolio positioning |

- **Avoid "Spaghetti Charts":** Too many AVWAP lines create analysis paralysis. Keep only the anchors relevant to your timeframe and current market structure, and remove old anchors once price moves far away or they lose relevance.
- **Anchor on the Exact Event Candle:** On intraday charts, anchor to the exact bar of the high/low or opening print of the event day; on daily charts, anchor to the event day candle.

---

## Chapter 4: Multiple Timeframes & Trend Alignment with AVWAP

- **Integrating AVWAP with Market Structure (The 4 Stages):**
  - **Stage 1 (Accumulation):** Price stops making lower lows, flattens out, and begins reclaiming the AVWAP from the prior swing high or breakdown.
  - **Stage 2 (Markup):** Price trends above rising AVWAPs anchored to the swing low, breakout, and YTD/MTD opens.
  - **Stage 3 (Distribution):** Price stalls, chops around recent AVWAPs, and loses the AVWAP from the most recent swing low.
  - **Stage 4 (Decline):** Price stays pinned below declining AVWAPs anchored to the swing high and breakdown levels.
- **Top-Down Alignment:**
  - Use **Daily / Weekly AVWAPs** (from major highs, lows, YTD, earnings) to define the primary trend and major institutional battlegrounds.
  - Use **Intraday AVWAPs + 5-Day SMA** (on 15-min / 30-min / 65-min charts) to time entries and place tight structural stops.
- **Confluence = Highest Edge:** The strongest support/resistance zones occur where an **AVWAP converges with horizontal price S/R and/or a key moving average** (such as the 5-day, 20-day, or 50-day SMA).

---

## Chapter 5: Signature AVWAP Patterns — The Pinch & The Handoff

### 1. The AVWAP Pinch
- **What It Is:** Price gets squeezed tightly between **two converging AVWAPs**—typically one anchored to a **swing high** (overhead resistance) and one anchored to a **swing low** (underlying support).
- **Why It Works:** Both buyers from the low and sellers/trapped longs from the high are sitting right near breakeven. Energy coils as volatility contracts.
- **How to Trade It:** Do not guess direction inside the pinch. Wait for price to **break decisively out of the pinch**—forcing one side underwater—and enter in the direction of the breakout (ideally aligned with the higher-timeframe trend).

### 2. The AVWAP Handoff
- **What It Is:** As a strong trend accelerates, the original AVWAP (from the major low) falls far behind price. You "hand off" trend tracking to a **new AVWAP anchored at the most recent higher low / pullback** (or major catalyst).
- **Why It Works:** It tracks the cost basis of the *newest* institutional buyers pushing the trend higher, giving you a relevant dynamic support level for **trailing stops** and **pyramid/add-on entries**.
- **Warning Sign:** When price breaks below the "handed-off" AVWAP from the most recent pullback, short-term momentum is shifting—often signaling a deeper pullback back toward the older, deeper AVWAP.

---

## Chapter 6: Trading Gaps with Anchored VWAP

- **Why Gaps Matter:** A gap represents a sudden, violent shift in supply/demand overnight. Anchoring VWAP to the **opening candle of the gap day** immediately tells you who is winning the post-gap battle.
- **Gap Up Scenarios:**
  - **Bullish (Gap & Go):** Price holds *above* the gap-day AVWAP → gap buyers are in profit and in control. Look for pullbacks to the rising gap AVWAP that bounce and make higher highs.
  - **Bearish (Gap & Crap / Trap):** Price drops *below* the gap-day AVWAP → everyone who chased the gap open is now trapped underwater. Rallies back to the declining gap AVWAP often fail and make great short setups.
- **Gap Down Scenarios:**
  - **Bearish Continuation:** Price stays *below* the gap-down AVWAP → sellers remain in total control.
  - **Bullish Reversal (Shakeout):** If price reclaims the gap-down AVWAP and holds above it, panic sellers are trapped out of their shares and shorts must cover.

---

## Chapter 7: Trading Earnings & Major News Catalysts

- **Resetting the Institutional Clock:** Earnings reports fundamentally change how institutions value a company. Anchoring VWAP to the **first candle after earnings** tracks the average price of all *post-news* institutional money.
- **Avoid Gambling Through Earnings:** Do not hold full risk into binary earnings announcements—wait for the report, anchor VWAP to the post-earnings open, and trade the **reaction** with defined risk.
- **Post-Earnings Drift:** Stocks that gap up on earnings and consistently hold above their post-earnings AVWAP (finding support on dips to it) often trend higher for weeks or months as large funds accumulate positions over time.
- **Failed Earnings Rallies:** A strong earnings beat that quickly breaks below its post-earnings AVWAP is a classic institutional distribution signal ("selling the news").

---

## Chapter 8: Trading IPOs with Anchored VWAP

- **The Problem with IPOs:** New stocks have no price history, no 50-day or 200-day moving averages, and heavy retail hype.
- **The Solution — IPO AVWAP:** Anchor VWAP to the **very first trade on IPO day**. This line represents the exact average cost basis of every public investor since the stock began trading.
- **Shannon's IPO Rules:**
  - **Never buy an IPO below a declining IPO AVWAP:** Most IPOs initially sell off as insiders, underwriters, and early buyers unload shares. Buying below IPO AVWAP means fighting overhead supply from every trapped buyer.
  - **Wait for the Reclaim:** The highest-probability IPO setup occurs when a stock bases, stops making lower lows, **reclaims the IPO AVWAP**, and begins making higher highs above a rising IPO AVWAP.
  - **Early Winners:** If an IPO stays *above* its IPO AVWAP from day one, use pullbacks to the IPO AVWAP (or a handed-off swing-low AVWAP) to manage risk.

---

## Chapter 9: Short Selling & Short Squeezes with AVWAP

### Short Selling with AVWAP
- **Short Weakness, Not Strength:** Never short a stock above rising AVWAPs just because it looks "extended."
- **Best Short Entries:**
  1. Higher timeframe is in Stage 4 (below declining AVWAPs from the high / breakdown / YTD).
  2. Price bounces into a **declining AVWAP** (especially where it converges with prior support-turned-resistance or a declining 5-day / 20-day / 50-day SMA).
  3. Price stalls and breaks short-term structure lower on the execution timeframe → enter short with a tight stop just above the AVWAP / recent lower high.

### Short Squeezes with AVWAP
- **Spotting Trapped Shorts:** Anchor AVWAP to the **swing high** or **breakdown day** where short sellers aggressively entered.
- **The Squeeze Trigger:** As long as price stays below that AVWAP, shorts are comfortable and profitable. The moment price **reclaims the AVWAP from the high/breakdown**, the average short seller is underwater—forcing panic covering that fuels an explosive rally.
- **Risk Warning for Shorts:** Respect stops immediately if price reclaims the declining AVWAP you shorted against.

---

## Chapter 10: Intraday & Day Trading with VWAP / AVWAP

- **Combine Session VWAP + Multi-Day AVWAPs:**
  - **Today's Session VWAP** shows intraday institutional control.
  - **Multi-day AVWAPs** (e.g., from the week's open, prior swing high/low, or recent gap/earnings) show where today's move sits inside the bigger picture.
- **Opening Volatility:** The first 15–30 minutes are dominated by emotional retail orders and overnight imbalances. Wait for initial structure to form and see whether price holds above or below session VWAP.
- **Trend Days vs. Chop Days:**
  - **Trend Day:** Price stays decisively on one side of a smoothly sloping session VWAP; pullbacks to VWAP offer continuation entries.
  - **Chop / Mean-Reversion Day:** Session VWAP is flat and price whipsaws repeatedly across it—stand aside or reduce size; do not treat flat VWAP as reliable support/resistance.
- **Avoid Chasing Extended Price:** Buying far above session VWAP (or shorting far below it) exposes you to sharp mean-reversion snaps back to VWAP.

---

## Chapter 11: Entries, Exits & Risk Management ("Risk Is Job One")

- **Never Catch a Falling Knife at AVWAP:** An AVWAP is an *area of interest*, not an automatic limit-buy line. Wait for price to test the rising AVWAP, hold, and **break a short-term lower-timeframe high** ("buy strength after the dip").
- **Logical Stop-Loss Placement:**
  - Place stops based on **market structure just beyond the AVWAP** (e.g., below the pullback low that tested AVWAP for longs; above the rally high that rejected AVWAP for shorts).
  - If price cleanly slices back through the AVWAP and breaks structure, your thesis is invalidated—exit immediately.
- **Profit Targets & Scaling Out:**
  - Use opposing AVWAPs (e.g., an overhead AVWAP from a prior swing high or gap) as **logical profit-taking / partial-exit zones**.
  - Take partial profits into strength (e.g., 1/3 to 1/2), move your stop to breakeven, and trail the remainder using a **handed-off AVWAP** or successive higher lows.
- **Handling Failed Setups (Traps):** A failed breakout above AVWAP (bull trap) or failed breakdown below AVWAP (bear trap) is valuable information—cut the losing trade fast, and recognize that trapped traders often fuel a sharp move in the opposite direction.

---

## Chapter 12: Putting It All Together (Execution Playbook)

1. **Check Broad Market Context:** Anchor AVWAPs on SPY, QQQ, and IWM (YTD, recent swing high/low, major FOMC/CPI events) to know whether the tide favors longs, shorts, or cash.
2. **Identify Clean Structure:** Find stocks in Stage 2 (longs) or Stage 4 (shorts) with clear institutional volume.
3. **Place 2–4 High-Conviction Anchors:** Anchor to the most relevant objective events (swing high, swing low, earnings/gap, YTD/IPO)—keep the chart clean.
4. **Look for Confluence & Alignment:** Best entries occur where an AVWAP aligns with horizontal S/R, a key moving average (e.g., 5-day / 20-day / 50-day SMA), or forms an **AVWAP Pinch**.
5. **Wait for the Trigger:** Drop to the lower timeframe and wait for price to prove the level held (higher low → higher high for longs; lower high → lower low for shorts).
6. **Size & Manage Risk:** Define your structural stop and minimum 2:1+ reward-to-risk *before* entering; scale out into opposing AVWAP resistance and trail winners with a **handed-off AVWAP**.

---

## Quick Pre-Trade AVWAP Checklist

- [ ] **Who is in control?** Price is above rising key AVWAPs (longs) or below declining key AVWAPs (shorts).
- [ ] **Clean anchors?** Anchored only to objective events (swing high/low, gap, earnings, IPO, YTD)—no spaghetti chart.
- [ ] **Confluence?** AVWAP aligns with horizontal S/R, moving averages, or a tight **AVWAP Pinch**.
- [ ] **Confirmation?** Price has tested/reclaimed AVWAP and broken short-term structure in my direction (not catching a falling knife).
- [ ] **Clear room to target?** Sufficient space before the next opposing overhead/underlying AVWAP or S/R for ≥ 2:1 R:R.
- [ ] **Risk defined?** Structural stop placed beyond AVWAP/swing point and position sized strictly to max dollar risk.
