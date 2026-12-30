// Martin Luk Complete Trading System Data (2026 Edition)
// Sources: U.S. Investing Championship (USIC) Official Records (+283.1% in 2024, +969.8% in 2025, +2,115% in 2026),
//          TraderLion / Deepvue In-Depth Interviews with Richard Moglen (2024, 2025, 2026),
//          Martin Luk 2025–2026 Live Trading Streams & Strategy Archives

export const MARTIN_LUK_CONTENT = {
  hero: {
    badge: "MARTIN LUK · 3× USIC CHAMPION PLAYBOOK (2026 EDITION)",
    title: "Pullbacks, Shorts & Stop-Loss Compression over Breakouts",
    subtitle: "How Martin Luk Compounded +283% (2024), +969% (2025), and +2,115% (2026) Trading Both Sides of Momentum",
    author: "By Martin Luk (@MartinLuk · 3-Year USIC Top Performer)",
    description: "Capital preservation over prediction—updated with Martin Luk's 2026 evolution. Learn why 80%+ of his trades are now pullbacks and shorts rather than breakouts, how he runs a $100M+ 4-tier watchlist system (Pillar / Leading / Mediocre / Lagging) with global theme leaders, how he nails Parabolic Shorts & Wyckoff UTAD Fakeouts (GLD, SLV, SNDK), and how he controls drawdowns with 0.3% risk, slower size-ups, manual withdrawals, and aggressive exposure when traction hits.",
    tags: [
      "+283% (24) · +969% (25) · +2,115% (26)",
      "80%+ Pullbacks & Shorts",
      "Stop-Loss Compression",
      "UTAD / Parabolic Fakeouts",
      "9/21/50/150 EMA Stack",
      "Anchored VWAP (AVWAP)",
      "$100M+ 4-Tier Watchlists",
      "0.3% Risk & Slow Size-Ups",
      "Manual Drawdowns & Equity Curve"
    ]
  },
  chapters: [
    {
      id: "ml_philosophy",
      number: "00",
      title: "From 50% Drawdown to +2,115% in 2026: Stop Compression & Market Adaptation",
      shortTitle: "0. Core Philosophy",
      icon: "🏆",
      summary: "How recovering from a 2021 meme-stock drawdown led to three consecutive triple/quadruple-digit years (+283% → +969% → +2,115%) through micro-stops, adaptability, and strict process discipline.",
      rules: [
        {
          title: "Capital Preservation Over Prediction",
          badge: "Zero Forecasting",
          desc: "The market is always right—like the referee in sports. Never fight the tape. You cannot predict where a stock goes next; you can only define your risk before entry and cut instantly when price proves you wrong."
        },
        {
          title: "The Math of Stop-Loss Compression",
          badge: "Exponential R-Edge",
          desc: "'The higher the return, the larger the absolute increase in R.' Compressing your stop from 5%–6% down to 1.0%–1.5% turns a normal +30% swing into a +20R windfall—and allows massive notional size on low-ADR macro moves."
        },
        {
          title: "Adapt as the Market Evolves (80%+ Pullbacks & Shorts)",
          badge: "2026 Evolution",
          desc: "Markets constantly evolve. By 2026, over 80% of Luk's trades shifted from breakouts to pullbacks and shorts for tighter risk and fewer shakeouts—while staying flexible in case breakouts regain dominance."
        },
        {
          title: "Process Over Account Size ('Treat $10K Like $100M')",
          badge: "Bruce Lee Principle",
          desc: "Stop asking how to flip a small account fast. Trade a small account with the exact same process as a $100M account, verify every rule on charts yourself, and 'absorb what is useful, discard what is not.'"
        }
      ],
      body: `
### The Genesis: Learning Through Real Market Pain
In 2020, at age 18 in Hong Kong, **Martin Luk** opened his first brokerage account. Chasing meme stocks (GME, AMC) and short-dated options without a framework led to a devastating **50%+ drawdown** in 2021.

Rather than quitting, Luk deeply studied **Kristjan Qullamaggie**, **Mark Minervini**, **William O'Neil**, and **Jesse Livermore**, verifying every concept across hundreds of historical charts. By rebuilding his system around **micro-stop precision (0.5%–2.0%)**, **Anchored VWAP confluence**, **orderly pullbacks**, and **two-sided (long + short) adaptability**, he delivered three straight historic years:
- **2024 USIC:** **+283.1%** (Top of Stock Division).
- **2025 USIC:** **+969.8%** (New Stock Division Record).
- **2026:** **+2,115%** (up +785% through September, then surging past +2,000% in October by shorting **SNDK** and the AI/memory reversal after an 8,000% run).

> *"The market really keeps evolving over time. You have to observe and adapt—don't blindly copy any trader. Verify everything on the charts yourself and build a style that fits your personality."* — **Martin Luk (2026)**

---

#### The Mathematical Engine: Why Stop-Loss Compression Dominates
Consider an identical market leader making a **+30% swing advance**:

| Metric | Conventional Swing Trader | Martin Luk Compressed Stop |
| :--- | :--- | :--- |
| **Stock Entry Price** | $100.00 | $100.00 |
| **Stop-Loss Price** | $94.00 (-6.0% stop) | **$98.50 (-1.5% stop)** |
| **Risk per Share ($1R)** | $6.00 | **$1.50 (4x Tighter)** |
| **Exit Price (+30%)** | $130.00 (+$30.00 gain) | $130.00 (+$30.00 gain) |
| **Realized R-Multiple** | **+5.0R** ($30.00 / $6.00) | **+20.0R** ($30.00 / $1.50) |
| **Account Impact (0.3% Risk)** | **+1.5% Portfolio Gain** | **+6.0% Portfolio Gain!** |

#### Two Core Mindset Pillars (2026)
1. **Price Leads Fundamentals:** Fundamentals always look the brightest at the exact top (e.g., universal bullishness on AI memory stocks right before the October crash). Let price action confirm—never argue with the tape.
2. **Expectation Management & Social Media Detox:** Assume every trade will stop out the moment you enter—this eliminates tilt on losses and turns +20R–36R winners into pure upside. Avoid X/Twitter during weekdays (only review on weekends when markets are closed) so other traders' P&L and opinions never distort your execution.
`
    },
    {
      id: "ml_selection",
      number: "01",
      title: "Stock Selection, $100M+ Liquidity & The 4-Tier Watchlist System",
      shortTitle: "1. Selection & Watchlists",
      icon: "🎯",
      summary: "Martin Luk's 2026 scanning and watchlist architecture: $100M+ daily dollar volume (split at $500M), Pillar/Leading/Mediocre/Lagging watchlists using the 50 & 150 EMAs, global theme leaders, and zero separate short scans.",
      matrix: [
        {
          dimension: "1. Strict Liquidity: $100M+ Daily Dollar Volume",
          badge: "2026 Standard",
          points: [
            "Scanner floor is $50M daily dollar volume, but Luk only adds stocks with ≥ $100M daily dollar volume to his watchlists (even for a small account).",
            "In 2026, each watchlist is split into two liquidity tiers: $100M–$500M and > $500M daily dollar volume.",
            "Avoids illiquid and low-market-cap stocks (< $2B cap carries 30%+ overnight gap-down risk; if traded, size down aggressively). High liquidity = institutional sponsorship, cleaner trends, and minimal slippage."
          ]
        },
        {
          dimension: "2. The 3 Core Scans (No Separate Short Scanner)",
          badge: "Daily & Weekend",
          points: [
            "Pre-Market Gappers Scan: Captures catalyst gaps and EPs before the bell ($50M+ floor).",
            "Potent Scan (Daily): Captures the strongest liquid daily movers (ADR% ≥ 4.0%–4.5%+, above 20 EMA, $50M+ dollar volume). Almost every stock on his watchlists originally entered as a leader via this scan.",
            "Leader Scan (Weekends): Broad multi-timeframe check to catch leading sectors/themes missed during the week. He does NOT use Relative Volume (RVOL) or a separate short scan—shorts come from former leaders that degrade down his watchlists."
          ]
        },
        {
          dimension: "3. The 4-Tier Watchlist System (Breadth Gauge)",
          badge: "50 & 150 EMA",
          points: [
            "Pillar: Mega-caps and key global/foreign theme leaders (e.g., SK Hynix in Korea, Samsung, Kioxia in Japan, Taiwan semis)—tracking foreign peers gave early warning of the Oct 2026 AI/memory top.",
            "Leading: Stocks trading ABOVE both the 50 EMA and 150 EMA.",
            "Mediocre: Stocks trading BETWEEN the 50 EMA and 150 EMA.",
            "Lagging: Stocks trading BELOW both the 50 EMA and 150 EMA. Watching stocks migrate from Leading → Mediocre → Lagging is his #1 internal market breadth indicator."
          ]
        },
        {
          dimension: "4. Index, Sector & Theme Confluence",
          badge: "Big Picture First",
          points: [
            "Setup is secondary to the big picture: sector strength, high ADR% velocity, multi-month/multi-year bases, and institutional theme clustering.",
            "Cross-checks QQQ, IWM (small-cap breadth canary—IWM topping in Aug 2026 warned of the Oct correction), and sector ETFs (e.g., SOXX for semis).",
            "Daily Focus List adapts dynamically to market health: 10–20 names in hot multi-sector markets, shrinking to < 5 names when the market is choppy or extended."
          ]
        }
      ],
      body: `
### The 2026 Scanning & Watchlist Pipeline
Martin Luk builds his universe bottom-up from former and current momentum leaders, then uses their moving-average health to read real-time market breadth:

\`\`\`
Entire US Equity Universe (10,000+ stocks)
   ↓  Pre-Market Gappers + Daily "Potent" Scan ($50M+ floor, ADR ≥ 4.0%–4.5%+)
   ↓  Watchlist Gate: ≥ $100M Daily Dollar Volume (Split: $100M–$500M | > $500M)
   ↓
4-Tier Master Watchlist (Classified by 50 EMA & 150 EMA):
   ├── 🏛️ PILLAR:   Mega-caps & Global/Foreign Theme Leaders (SK Hynix, Samsung, etc.)
   ├── 🚀 LEADING:  Price > 50 EMA AND > 150 EMA  (Long Pullback Candidates)
   ├── ⚖️ MEDIOCRE: Price BETWEEN 50 EMA & 150 EMA (Transition / Warning Zone)
   └── 🔻 LAGGING:  Price < 50 EMA AND < 150 EMA  (Pullback Short Candidates)
   ↓
Daily Focus List (Manually Screened Pre-Market):
   → < 5 names in choppy/extended markets | 10–20 names in broad bull waves
\`\`\`

#### Why ADR% & Liquidity Govern Everything
- **ADR% Velocity:** On a **6.0% ADR** leader, a **1.5% stop** is only **25% of a single day's range**, allowing +3R to +5R within 1–2 sessions. Slow movers (like Gold at ~1.5% ADR) require ultra-tight stops (<0.5%) and much larger notional sizing to achieve the same R-multiple.
- **Global Theme Confirmation:** In 2026, U.S. charts (**QQQ**, **SNDK**) still looked bullish while Korean/Japanese/Taiwanese memory leaders (**SK Hynix**, **Kioxia**) were already wedging under their all-time-high AVWAPs. Tracking global peers in the **Pillar** list provides an institutional edge most retail traders miss.
`
    },
    {
      id: "ml_indicators",
      number: "02",
      title: "Technical Arsenal: Clustered EMAs (9/21/50/150) & Anchored VWAP",
      shortTitle: "2. Technical Arsenal",
      icon: "📊",
      summary: "Luk's clean, oscillator-free chart template: daily/weekly 9, 21, 50, and 150 EMAs, intraday 1m/5m/15m/1h bridges, unfilled gaps, and Anchored VWAPs from major highs, lows, and earnings gaps.",
      indicators: [
        {
          name: "1. 9-Day & Weekly 9 EMA",
          users: "Fast Momentum & Climax Gauge",
          desc: "Tracks immediate velocity on daily charts and extreme parabolic stretch on weekly charts.",
          bullets: [
            "Daily 9 EMA: First pullback shelf for explosive leaders (e.g., DELL, MRVL, NBIS) and primary bounce-rejection line for active downtrend shorts.",
            "Weekly 9 EMA: Gauges multi-month trend health and climax stretch (e.g., Gold stretched +17% above its weekly 9 EMA—~10× ADR—signaled a generational parabolic short).",
            "Clustered EMAs Sweet Spot: Luk's highest-conviction long entries occur when the 9, 21, and 50 EMAs converge tightly together and just begin turning higher out of a big base."
          ]
        },
        {
          name: "2. 21-Day & Weekly 21 EMA",
          users: "Core Swing Trendline & Short Target",
          desc: "Primary intermediate support on longs and primary profit-taking target on parabolic/mean-reversion shorts.",
          bullets: [
            "Longs: Core swing support during 1st/2nd pullbacks and healthy corrections in early-stage uptrends.",
            "Parabolic Shorts & Mean-Reversion Longs: Daily 21 EMA (or weekly 9/21 EMA) serves as Luk's standard target zone to cover shorts into weakness or take profits on oversold bounces.",
            "Short Re-entries: As long as a broken leader stays under its declining 21 EMA / AVWAP resistance, Luk keeps probing short entries."
          ]
        },
        {
          name: "3. 50 EMA & 150 EMA",
          users: "Medium-Term Anchor & Watchlist Divider",
          desc: "Defines structural trend health and objectively sorts stocks into Leading, Mediocre, and Lagging.",
          bullets: [
            "50 EMA: Luk's medium-term trend anchor. Once a sector ETF (like SOXX) or leader loses its 50 EMA, the first bounce back into the declining 50 EMA is a prime trend-change short pivot.",
            "150 EMA: Secondary structural line separating Mediocre (between 50 and 150 EMA) from Lagging (below both 50 and 150 EMA); also acts as major support on deep flushes."
          ]
        },
        {
          name: "4. Intraday Bridges (1m, 5m, 15m & 1-Hour Charts)",
          users: "Micro-Stop Execution Layer",
          desc: "Daily/weekly charts define WHERE to trade; intraday charts define WHEN to pull the trigger.",
          bullets: [
            "Pre-market: Identify stocks gapping into daily/weekly EMA, unfilled gap, or AVWAP levels.",
            "Execution: Drop to 1m, 5m, or 15m charts to enter on intraday AVWAP breaks/reclaims, 5m/15m candle high/low breaks, or Opening Range Highs/Lows with tight bar-low/bar-high stops.",
            "1-Hour Chart: Used for deep-dive historical chart studies (since 15m data doesn't go back decades) and tracking converging hourly 9/21/50/150 EMAs."
          ]
        },
        {
          name: "5. Anchored VWAP (AVWAP) & Unfilled Gaps",
          users: "Institutional Cost Basis & Magnet Levels",
          desc: "Volume-weighted institutional breakeven anchored to key catalysts, swing highs, and major market lows.",
          bullets: [
            "Anchor #1 (All-Time / Swing High): Overhead resistance for UTAD fakeouts and pullback shorts (e.g., SLV & SK Hynix rejecting ATH AVWAP).",
            "Anchor #2 (Earnings EP / Major Market Low): Institutional support floor (e.g., QQQ/SOXX anchoring from Liberation Day low).",
            "Anchor #3 (Session Open 9:30 AM): Intraday 1m AVWAP from the opening bar triggers parabolic short breakdowns (e.g., Jan 2026 GLD/SLV 9:34 AM breakdown).",
            "Unfilled Gaps: Luk frequently combines daily EMAs with prior unfilled gap levels as high-precision support (longs) or resistance (shorts)."
          ]
        }
      ],
      body: `
### The Power of Confluence: Multi-Layer Alignment
Martin Luk uses zero oscillators (no RSI, MACD, or RVOL). His screen has only **price, volume/dollar volume, EMAs (9/21/50/150), unfilled gaps, and Anchored VWAP**.

The highest-probability trades combine **three layers of confluence**:
1. **Individual Stock Level:** Clustered EMAs turning up, or price pulling back into 9/21 EMA + AVWAP + unfilled gap / prior base high.
2. **Sector / Theme ETF Confluence:** The sector ETF (e.g., **SOXX**) is simultaneously testing key support (for longs) or bouncing into declining 9/21/50 EMA resistance (for shorts).
3. **Index Confluence:** **QQQ** / **IWM** aligning at a key EMA or AVWAP inflection point.

\`\`\`
Long Confluence (Gap-Down / Pullback into Support):
═════════════════●═══════════════════  ← Rising Daily 9 EMA (or Clustered 9/21/50)
-----------------●-------------------  ← Breakout / Swing-Low Anchored VWAP
─────────────────●───────────────────  ← Prior Base High / Unfilled Gap Support

Short Confluence (Gap-Up / Bounce into Resistance):
─────────────────●───────────────────  ← All-Time-High AVWAP / Unfilled Gap
═════════════════●═══════════════════  ← Declining 9 / 21 / 50 EMA
                 ↓  1m/5m Breakdown + Stop at High of Day / 5m Bar High
\`\`\`
`
    },
    {
      id: "ml_setups",
      number: "03",
      title: "The 6 Signature Setups: Pullbacks, UTAD Fakeouts, Parabolic Shorts & Mean Reversion",
      shortTitle: "3. Signature Setups",
      icon: "🎯",
      summary: "Martin Luk's complete 2026 two-sided playbook: 9/21 EMA & Clustered EMA Pullbacks, Undercut & Reclaims, Episodic Pivots, Parabolic Shorts, Wyckoff UTAD Fakeouts after Parabolic Moves, and Leveraged ETF Mean Reversion.",
      patterns: [
        {
          num: "ML-01",
          name: "9/21 EMA & Clustered EMA Pullback ('Handshake')",
          headline: "80%+ Core Playbook: Gap-Down / Pullback into Rising Clustered EMAs & AVWAP",
          badge: "Primary Long Setup",
          sentiment: "bullish",
          patternType: "ema_avwap_pullback",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "Over 80% of Luk's 2026 trades are pullbacks rather than breakouts. His favorite sweet spot is a leader emerging from a multi-month or multi-year VCP base where the 9, 21, and 50 EMAs are tightly clustered and just turning higher.",
            "He loves a morning gap-down or orderly 3–7 day pullback into the rising 9/21 EMA, unfilled gap, and Breakout/Swing-Low AVWAP—especially after a highest-volume-in-a-year earnings gap.",
            "Enter on intraday confirmation (5m/15m candle high breakout or morning flush undercut & reclaim) with stop at the 15m/5m bar low (1.0%–2.0% risk)."
          ],
          specs: "Multi-month/year base or post-EP leader with clustered rising 9/21/50 EMAs pulling back on dry volume into EMA + AVWAP + unfilled gap",
          pivot: "Intraday 5m or 15m candle breakout / morning flush reclaim off 9 or 21 EMA",
          volume: "Huge volume on prior EP/thrust (highest in 1Y); drying volume on pullback",
          rule: "Stop at 5m/15m bar low or LoD (≤ 50% ADR). Hold longer early in a cycle (21 EMA / reversal bar low); sell more into strength late in a cycle."
        },
        {
          num: "ML-02",
          name: "Undercut & Reclaim ('Morning Flush Shakeout')",
          headline: "Buying Trapped Sellers After Algorithmic Support Flushes",
          badge: "High-Precision Snipe",
          sentiment: "bullish",
          patternType: "undercut_reclaim",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "Strong leaders frequently gap down or flush at the open, briefly undercutting their rising 9 EMA, 21 EMA, or prior swing low to sweep retail stops before snapping right back.",
            "Entering as price reclaims the undercut level or breaks the first 5m/15m reversal candle gives the tightest stop possible (often 1.0%–1.5%) right beneath the flush structure.",
            "Case Study: DELL (March 2026) undercut its rising 9 EMA after a massive earnings gap while QQQ chopped, triggering a +36R winner."
          ],
          specs: "Relative-strength leader flushes below 9/21 EMA or prior swing low at the open and rapidly reclaims",
          pivot: "Intraday reclaim of the undercut EMA/level or break of the 5m/15m reversal candle high",
          volume: "Washout volume on the morning flush followed by strong institutional reclaim",
          rule: "Stop placed under the flush structure / 15m candle low. Instant invalidation if price breaks back below the low."
        },
        {
          num: "ML-03",
          name: "Parabolic Short (Climax Exhaustion)",
          headline: "Shorting Multi-Gap Climax Extensions into Morning Gap-Ups",
          badge: "2026 Flagship Short",
          sentiment: "bearish",
          patternType: "weak_ema_short_bounce",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "Look for a prolonged multi-month/year rally that accelerates into 3+ consecutive gap-ups, widening daily candles, surging dollar volume, and extreme stretch above the weekly 9 EMA (e.g., Gold +17% above weekly 9 EMA ≈ 10× ADR in Jan 2026).",
            "Shorting a GAP-UP is far superior to shorting a gap-down: it catches final buyer exhaustion and maximizes downside room.",
            "Anchor a 1m intraday VWAP from the 9:30 AM open; enter on the 1m AVWAP breakdown and prior 1m bar low (or subsequent AVWAP rejection) with a razor-tight stop (< 0.5%–1.5%). Cover into weakness at daily 21 EMA / weekly 9 EMA."
          ],
          specs: "Prolonged uptrend ending in 3+ consecutive gap-ups, widening range, surging dollar volume, extreme weekly 9 EMA extension",
          pivot: "Gap-up morning open followed by 1m/5m Opening AVWAP breakdown & prior bar low break",
          volume: "Climactic surge in daily dollar volume (2x+ recent average) signaling exhaustion",
          rule: "Stop tightly above opening high / rejection bar. Cover 15%–30% on initial intraday flush; cover remainder into weakness (2–3 day swing) at daily 21 EMA / weekly 9 EMA."
        },
        {
          num: "ML-04",
          name: "Fakeout After Parabolic Move (Wyckoff UTAD)",
          headline: "Shorting 'Textbook' Cup-and-Handles & VCPs That Trap Bulls After a Climax",
          badge: "2026 Breakthrough",
          sentiment: "bearish",
          patternType: "inside_day_compression",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "After a parabolic climax and sharp V-reversal, the asset often stabilizes above its 9/21 EMAs, prints higher lows, and forms a seductive 'textbook VCP / cup-and-handle' near highs that sucks breakout buyers in.",
            "In reality, breakouts immediately following a parabolic run have a terrible win rate (Wyckoff Upthrust After Distribution / UTAD)—seen in 1980 Gold, 2013 BTC, 2020 TSLA, 2024 MSTR, and 2026 GLD/SLV (March), OIL (April), MRVL (June), and SNDK (October after +8,000%).",
            "Even if you never short, recognizing UTAD saves you from buying catastrophic late-stage bull traps. When price rejects at the ATH AVWAP / unfilled gap and loses the 9 EMA, short the weak bounce."
          ],
          specs: "Prior parabolic climax + sharp V-drop, followed by a deceptive bounce/base above EMAs that fails at ATH AVWAP or prior highs",
          pivot: "Failed breakout / gap-up rejection into unfilled gap & ATH AVWAP, followed by 5m breakdown or declining 9 EMA bounce rejection",
          volume: "Heavy distribution volume on failed breakout candle or weekly reversal bar",
          rule: "Tight stop (~1.5%–1.7%) above rejection high. Keep probing shorts as long as price stays below ATH AVWAP / declining 21 EMA; cover into weakness at weekly 21 EMA / 150 EMA."
        },
        {
          num: "ML-05",
          name: "Pullback Short into Declining 9/21/50 EMA",
          headline: "Shorting Former Leaders & Sector ETFs on First Bounce into Declining EMAs",
          badge: "Core Bear Playbook",
          sentiment: "bearish",
          patternType: "episodic_pivot",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "Every short comes from former leaders that degraded from Leading → Mediocre → Lagging watchlists. Once a leader or sector ETF (like SOXX) loses the 50 EMA, the first bounce back into the declining 9, 21, or 50 EMA is a pivotal trend-change short.",
            "Prioritize gap-ups into declining EMAs + unfilled gaps + prior swing lows (break & retest), aligned with sector/index weakness and weak foreign peers (e.g., SK Hynix in Oct 2026).",
            "Enter on 5m candle breakdown with stop at High of Day. Cover into weakness in 2–3 days using QQQ/SOXX hitting daily/weekly 9 or 21 EMA as your exit guide."
          ],
          specs: "Former leader below declining 9/21/50 EMAs making a weak 1–3 day bounce (ideally gap-up) into EMA + unfilled gap + prior swing low",
          pivot: "5m candle breakdown after opening push stalls at daily/hourly declining EMA resistance",
          volume: "Weak bounce volume followed by expanding sell volume on breakdown",
          rule: "Stop at High of Day or intraday rejection bar high. Cover into weakness (do NOT trail EMAs on shorts—violent bear bounces will erase profits)."
        },
        {
          num: "ML-06",
          name: "Oversold Mean-Reversion Long & Leveraged ETF Edge",
          headline: "Sniping Deep Gap-Down Exhaustion (3x ETF Asymmetric Bounce Math)",
          badge: "Tactical Mean Reversion",
          sentiment: "bullish",
          patternType: "oversold_panic_bounce",
          quoteHeader: "Martin Luk's 2026 Playbook",
          originalText: [
            "When a leading sector ETF (e.g., SOXX) or stretched leader (e.g., SNDK) suffers a deep panic gap-down (-3% to -8%+) directly into major structural support (prior base highs, unfilled gap, or major AVWAP), Luk plays a tactical mean-reversion bounce targeting the daily 21 EMA.",
            "2026 Leveraged ETF Math Edge: If SOXX gaps down -8%, returning to breakeven is +8.7%. On 3x SOXL (down -24%), returning to breakeven is +31.6%—more than 3× the move from the low! (Double-edged sword: much higher overnight gap risk—only use on large ≥5% gaps with tight intraday risk.)",
            "Case Study: Nov 25, 2026 SOXL & SNDK mean-reversion longs—target was the daily 21 EMA (self-critique: exited slightly early near 9 EMA)."
          ],
          specs: "Stretched leader or sector ETF gapping down ≥ 3%–8% into major prior base high, unfilled gap, or Liberation Day / major swing AVWAP",
          pivot: "Intraday Wyckoff spring / double-bottom reclaim or 15m/30m reversal breakout",
          volume: "Panic capitulation washout volume on the morning flush",
          rule: "Stop under intraday flush low. Target daily 21 EMA (follow the plan—don't panic-exit at 9 EMA if structure holds). Never hold 3x ETFs overnight without strong close cushion."
        }
      ],
      matrix: [
        {
          dimension: "Setup 1: Clustered EMA / 9–21 EMA Pullback",
          badge: "80%+ Core Playbook",
          points: [
            "Sweet Spot: 9, 21, and 50 EMAs tightly clustered and turning higher out of a multi-month/year base.",
            "Catalyst Fuel: Highest-volume-in-1Y earnings EP that holds above the 9 EMA during market chop (e.g., DELL, MRVL, NBIS).",
            "Trigger: Morning gap-down / flush undercut & reclaim, or 5m/15m candle high breakout.",
            "Stop Loss: 15m/5m bar low or LoD (1.0%–2.0% risk, ≤ 50% ADR)."
          ]
        },
        {
          dimension: "Setup 2: Parabolic Short (Climax Exhaustion)",
          badge: "2026 Flagship",
          points: [
            "Climax Signs: Prolonged uptrend + 3+ consecutive gap-ups + widening candles + surging dollar volume + extreme stretch above weekly 9 EMA.",
            "Trigger: Short INTO a morning gap-up on 1m Opening AVWAP breakdown (e.g., Jan 2026 GLD & SLV).",
            "Sizing Edge: On slow, liquid macro ETFs with < 0.5% stops, Luk scaled up to 1% risk (>100% notional).",
            "Exit: Trim 15% on violent intraday flush; cover into weakness at daily 21 EMA / weekly 9 EMA."
          ]
        },
        {
          dimension: "Setup 3: UTAD / Fakeout After Parabolic Move",
          badge: "Bull Trap Killer",
          points: [
            "Context: After a parabolic climax + sharp V-drop, price builds a deceptive 'VCP / cup-and-handle' above EMAs.",
            "Trigger: Failed breakout / rejection at ATH AVWAP & unfilled gap, then short the weak bounce into declining 9 EMA (e.g., Oct 2026 SNDK, Mar 2026 GLD/SLV).",
            "Dual Benefit: Even for long-only traders, recognizing UTAD prevents devastating late-stage breakout losses."
          ]
        },
        {
          dimension: "Setup 4: Pullback Short & Leveraged ETF Mean Reversion",
          badge: "Two-Sided Mastery",
          points: [
            "Pullback Shorts: First bounce into declining 50 EMA or 9/21 EMA on degraded leaders & SOXX (cover into weakness in 2–3 days).",
            "Mean Reversion Longs: Deep gap-down (≥5%+) into prior base highs/gaps targeting daily 21 EMA.",
            "3x ETF Math: On an -8% SOXX drop, SOXL (-24%) gains +31.6% back to breakeven (>3× bounce), but demands strict intraday stops and close cushion."
          ]
        }
      ],
      body: `
### The 2026 Paradigm Shift: Why 80%+ of Luk's Trades Are Now Pullbacks & Shorts
In 2025–2026, horizontal breakouts repeatedly suffered late-day shakeouts and false signals. Luk shifted **80%+ of his execution to pullbacks and shorts**:

| Feature | Conventional Breakout Buying | Martin Luk Pullbacks & Shorts (2026) |
| :--- | :--- | :--- |
| **Gap Preference** | Chases gap-ups into extended resistance | **Loves gap-downs into support (Longs) & gap-ups into resistance (Shorts)** |
| **Stop Distance** | Typically 4.0% to 7.0% below base rim | **Ultra-tight: 0.5% to 2.0% below 5m/15m bar or LoD/HoD** |
| **Shakeout Risk** | High (crowded pivots, fakeout UTAD traps) | Low (entered *after* the flush or right at institutional rejection) |
| **R-Multiple Potential** | +3R to +5R on a standard swing | **+10R to +36R+ on the exact same move** |
| **Flexibility** | Stuck in cash or chopped during corrections | Profits on both sides—and short-side awareness protects long profits |

---

### Real 2024–2026 Championship Case Studies

#### 1. GLD & SLV — Textbook Parabolic Short (Jan 2026) & UTAD Re-Short (Mar 2026)
- **Jan Parabolic Short:** After a 2-year uptrend, Gold stretched **+17% above its weekly 9 EMA** (~10× its normal 1.5% ADR) with 3 consecutive gap-ups and 2× surging volume. After two early probes (breakeven/small scratch), Luk nailed the 3rd attempt on a morning gap-up via a **1m Opening AVWAP breakdown (9:34 AM)**. With a **< 0.5% stop** and low gap risk, he risked **1% per trade** (>100% notional on GLD alone), trimmed 15% on the initial -10% intraday SLV flush, and covered into weakness near the daily 21 EMA / weekly 9 EMA.
- **Mar UTAD Fakeout:** After the V-drop, GLD and SLV stabilized above EMAs looking "bullish." Recognizing the **Wyckoff UTAD** trap (like 1980 Gold and 2013 BTC), Luk shorted SLV gapping up into an unfilled gap + ATH AVWAP (0.5% risk) and covered at the weekly 21 EMA / 150 EMA.

#### 2. DELL (+36R) & MRVL / NBIS / ARM — Clustered EMA Big-Base Longs (Mar–Apr 2026)
- **Context:** While **QQQ** chopped under its 50 EMA in Feb–Mar, semis (**GLW**, **DELL**, **MRVL**, **ARM**) showed massive relative strength. **DELL** printed its **highest volume in over a year** on an earnings gap out of a 1.5-year VCP base and held above its 9 EMA.
- **Execution:** Bought the morning flush undercut & reclaim of the 9 EMA on a 15m breakout (stop at 15m candle low, 20%–25% position size). Held through a 15% pullback to the 21 EMA by raising his stop to the reversal bar low, then exited all into strength on April 27 when **QQQ** went a full month without touching its 9 EMA (**+36R outlier**).

#### 3. SNDK — Contrarian UTAD Short Against an +8,000% Run (Oct 2026 → +2,115% Year)
- **Context:** **SNDK** ran **+8,000% in one year** ($3B → $300B market cap). By October, **QQQ** was still at all-time highs and social media was euphoric on AI memory fundamentals—but **IWM** had topped in August, Luk's **Leading** watchlist was draining into **Mediocre/Lagging**, **WDC** and **STX** were failing, and Korean/Japanese memory peers (**SK Hynix**, **Kioxia**) were wedging under ATH AVWAP.
- **Execution:** Shorted the failed breakout & declining 9 EMA bounce on Oct 5 (~1.7% stop via inverse/proxy **SNDQ**), then doubled down on Oct 7 as price overshot back into the failed-breakout AVWAP. Covered into weakness near lows—catapulting his 2026 return from **+785% to > +2,000%**.

#### 4. GME (+54R EP, May 2024) & IONQ (+25R Handshake, Autumn 2024)
- **GME:** 1m/5m ORH entry on Day-1 Roaring Kitty catalyst with a 1.5% stop → scaled into strength for **+54R**.
- **IONQ:** 4-day dry-volume pullback to 21 EMA + Breakout AVWAP in the quantum cluster with a 1.4% stop → **+25R**.
`
    },
    {
      id: "ml_execution",
      number: "04",
      title: "Precision Execution: Intraday Timing, Re-Entries & The Half-ADR Rule",
      shortTitle: "4. Precision Execution",
      icon: "⚡",
      summary: "Daily/weekly levels set the trap; 1m, 5m, and 15m charts pull the trigger. Master Opening AVWAP breaks, 5m/15m bar stops, systematic re-entries, and the ≤50% ADR limit.",
      indicators: [
        {
          name: "1. Daily Level → Intraday Trigger Workflow",
          users: "Pre-Market to Open",
          desc: "Know the exact daily/weekly support or resistance level BEFORE the open, then zoom exclusively into 1m/5m/15m charts after 9:30 AM.",
          bullets: [
            "Longs: Buy 1m/5m/15m candle high breakouts, 5m ORH, or morning flush undercuts & reclaims of the 9/21 EMA or AVWAP.",
            "Shorts: Short 1m Opening AVWAP breakdowns (parabolic shorts) or 5m candle breakdowns after an opening bounce stalls at declining 9/21/50 EMA resistance.",
            "Stops are tucked strictly at the 5m/15m bar low/high or Low/High of Day—never loose 5%–8% stops."
          ]
        },
        {
          name: "2. The Half-ADR (≤ 50% ADR) Stop Rule",
          users: "Non-Negotiable Risk Limit",
          desc: "The dollar distance from entry to stop-loss should never exceed 50% of the stock's 20-day ADR.",
          bullets: [
            "Stop Distance % of ADR = (|Entry − Stop| ÷ Daily ADR ($)) × 100 ≤ 50%.",
            "If the structural stop exceeds 50% of ADR, the stock is too extended—wait for an intraday pullback/flag or pass completely."
          ]
        },
        {
          name: "3. Persistent Re-Entry Protocol ('Keep Probing Until Structure Breaks')",
          users: "2026 Execution Nuance",
          desc: "Micro-stops guarantee frequent 0.3% paper-cut stop-outs—re-entering cleanly is essential to catching the +20R move.",
          bullets: [
            "Luk often takes 2 to 3 attempts on A+ setups (e.g., 3rd try nailed Jan 2026 GLD/SLV; multiple probes on Nov QUBT/IONQ).",
            "Rule for Re-Entries: As long as the higher-timeframe structure remains intact (e.g., short stays below ATH AVWAP / declining 21 EMA; long holds rising 9/21 EMA), keep probing when a fresh intraday trigger appears.",
            "Stop re-entering immediately if the higher-timeframe level is decisively violated or if you lack profit cushion during chop."
          ]
        },
        {
          name: "4. Leveraged ETF Execution Rules (2x / 3x ETFs)",
          users: "Capital Efficiency & Mean Reversion",
          desc: "Uses 2x/3x ETFs (`TSLL`, `AMDL`, `DUST`, `SOXL`) selectively for buying-power efficiency and deep gap-down math.",
          bullets: [
            "Buying Power Efficiency: Trading 2x inverse `DUST` instead of shorting slow-moving `GDX` frees margin for simultaneous positions.",
            "Mean-Reversion Math: On ≥ 5% underlying gap-downs (`SOXX` -8% → `SOXL` -24%), a return to breakeven yields > 3× the bounce (+31.6% vs +8.7%).",
            "Strict Caveat: Triple-leveraged ETFs carry severe overnight gap-down risk—only hold overnight if the Day-1 close builds a strong profit cushion."
          ]
        }
      ],
      body: `
### The Half-ADR Rule: Mathematical Validation
Why is the **≤ 50% ADR rule** critical to Martin Luk's compounding?
- If your stop is **1.0× ADR**, normal daily noise stops you out constantly, and reaching **+3R** requires an extreme **3.0× ADR** move.
- If your stop is **≤ 0.25× to 0.50× ADR**, reaching **+3R to +5R** requires only a routine **1.0× to 1.5× ADR** expansion!

\`\`\`
Normal Daily Trading Range (1.0x ADR)
├─────────────────────────────────────────────────┤
▲                       ▲                         ▲
LoD                   Entry                     High
│  Stop Distance (Risk) │
└── ≤ 50% of ADR ───────┘  ──► Reaching +3R to +5R requires
                               only a standard daily expansion!
\`\`\`

#### Avoid Early-Exit Panic (The 2026 ARM Lesson)
In May 2026, Luk nailed a textbook 21 EMA + AVWAP entry on **ARM** with a strong close—then panicked and sold the next morning just because **QQQ** briefly touched its 9 EMA, missing a massive run. **Rule:** Once your stop is set, trust it—do not override a valid stop out of premature market fear.
`
    },
    {
      id: "ml_management",
      number: "05",
      title: "Trade Management & Selling: Cycle-Aware Longs vs. Short Covers into Weakness",
      shortTitle: "5. Trade Management",
      icon: "📈",
      summary: "How Martin Luk adapts his selling by market cycle and direction: holding longer early in uptrends, selling into strength late in extended rallies, and covering shorts into weakness in 2–3 days.",
      pyramid: [
        {
          tranche: "STEP 1: TACTICAL TRIM INTO STRENGTH",
          size: "Sell 15% to 35% of Position",
          trigger: "+3R to +5R Gain (or Violent +10% Intraday Flush on Shorts)",
          desc: "Lock in realized profit into the first impulsive push (or intraday volatility spike). Finances your risk, protects equity curve highs, and gives you the psychological calm to hold the core."
        },
        {
          tranche: "STEP 2: BREAKEVEN / REVERSAL-BAR STOP",
          size: "Risk Slashed to $0",
          trigger: "Immediately Following Initial Trim",
          desc: "Move stop on remaining shares to breakeven (or beneath the key pullback/reversal candle low during early-stage trends like DELL). Eliminates downside anxiety."
        },
        {
          tranche: "STEP 3: CYCLE-AWARE EXIT (LONGS vs. SHORTS)",
          size: "Core Runner (65%–85% Position)",
          trigger: "Early Cycle: Trail 9/21 EMA | Late Cycle: Sell into Strength | Shorts: Cover into Weakness",
          desc: "Early-cycle longs: trail 21 EMA / 9 EMA to capture +20R–36R runs. Late-cycle/extended longs: sell aggressively into strength and re-enter later rather than giving back 15%–20%. Shorts: cover into weakness (2–3 days) at daily 21 EMA / weekly 9–21 EMA."
        }
      ],
      body: `
### The 2026 Selling Matrix: Context Dictates Everything
One of the most common questions Luk receives is *"When do I sell into strength vs. trail with the EMAs?"* His 2026 framework splits selling cleanly by **market cycle stage** and **direction**:

| Trade Context | Selling Strategy | Why? |
| :--- | :--- | :--- |
| **Early-Stage Uptrend Long** *(e.g., Apr 2026 DELL)* | **Hold Longer / Trail 21 EMA or Reversal Bar Low** | Market & sector just started a fresh wave; tolerating a healthy 10%–15% pullback unlocks +20R to +36R outliers. |
| **Mid / Late-Stage Extended Long** *(e.g., May IONQ, Apr 27 QQQ extended)* | **Sell Aggressively into Strength** | When **QQQ** rallies weeks without touching its 9 EMA, a normal 5% index pullback can trigger a 15%–20% drawdown on high-beta longs. Book profits near highs and **re-enter** if it sets up again! |
| **All Shorts & Parabolic Shorts** *(GLD, SLV, SNDK, SOXX)* | **Cover into Weakness (2–3 Day Swings)** | **Never trail EMAs on shorts.** Bear markets produce violent rip-your-face-off bounces. Cover into capitulation flushes using daily 21 EMA, weekly 9/21 EMA, or **QQQ**/**SOXX** support as your guide. |
| **Mean-Reversion Longs** *(Nov SOXL, SNDK)* | **Fixed Target at Daily 21 EMA** | Treat counter-trend bounces strictly as swings back to the declining 21 EMA (don't overstay—and don't panic-exit early at the 9 EMA). |

#### Protecting Equity Curve Highs vs. Maximizing Every Tick
Luk explicitly accepts selling some runners early as a **deliberate trade-off**: because entry timing is his greatest strength, he prefers keeping his equity curve near highs and finding a fresh micro-stop re-entry rather than sitting through brutal 20% round-trips waiting for a 50 EMA break.
`
    },
    {
      id: "ml_equity_curve",
      number: "06",
      title: "2026 Risk & Drawdown Mastery: 0.3% Risk, Slow Size-Ups & Manual Drawdowns",
      shortTitle: "6. Risk & Psychology",
      icon: "🧭",
      summary: "Martin Luk's 2026 risk upgrades: cutting standard risk to 0.3%, sizing up slower than your account, creating 'manual drawdowns' by withdrawing profits, aggressive exposure when traction hits, and avoiding the 3 biggest mistakes.",
      rules: [
        {
          title: "0.3% Standard Risk & 20%–25% Position Sizing",
          badge: "2026 Upgrade",
          desc: "Lowered standard risk per trade from 0.5% (2025) → 0.4% → 0.3% (2026), with typical position sizes of ~21%–22% (max 25%) across 5–8 active positions. Only sizes up to 1.0% risk on rare, low-ADR macro A++ setups (like Jan GLD/SLV)."
        },
        {
          title: "Size Up Slower Than Your Account",
          badge: "Anti-Boom-Bust",
          desc: "The biggest drawdowns ALWAYS follow the biggest gains (when market cycles turn choppy and confidence peaks). If your account doubles ($10K → $20K), lag your sizing—do NOT immediately double your dollar risk!"
        },
        {
          title: "Create a 'Manual Drawdown' (Withdraw Profits)",
          badge: "Ego Reset",
          desc: "After a hot run, withdraw part of your gains from the brokerage account. Seeing a smaller account balance creates an artificial 'drawdown' that resets your ego and stops you from taking sloppy B-setups with 'house money.'"
        },
        {
          title: "Aggressive Exposure (Only When BOTH You & Market Are Ready)",
          badge: "Lockout Rallies",
          desc: "Modern lockout rallies and pullback short windows last only 1–3 days. Never ramp in a drawdown—but once you have initial traction (1–2 working trades / monthly cushion) AND improving breadth + index confluence, deploy 5–8 positions rapidly."
        }
      ],
      body: `
### The 2026 Equity Curve & Exposure Engine
Luk's goal is keeping **realized principal drawdowns** minimal (his ~25% max drawdown in 2026 was primarily unrealized open-profit giveback on high-beta runners, not principal loss):

\`\`\`
1. DRAWDOWN / CHOP STATE (No Traction · Losing Streak)
   → Risk: 0.20%–0.30% | Small test positions or Cash | ZERO aggressive ramping

2. TRACTION CONFIRMED ("Me + Market Both Ready")
   → 1–2 working trades + profit cushion + improving breadth (Leading list expanding)
   → AGGRESSIVE EXPOSURE: Deploy 5–8 positions (20%–22% each) within 1–3 days
     before lockout rally or short window closes!

3. POST-HOT-RUN PROTECTION ("Biggest Drawdowns Follow Biggest Gains")
   → SIZE UP SLOWER than account growth (lag risk behind new equity highs)
   → CREATE A MANUAL DRAWDOWN: Withdraw part of profits to reset ego & stay sharp
\`\`\`

---

### The 3 Biggest Mistakes Martin Luk Fixed in 2026 (And How You Can Avoid Them)
1. **Early Exits / Overriding Stops (ARM, May 2026):** Exiting a textbook entry one day later out of premature index anxiety instead of honoring the planned stop, missing a massive trend.
2. **Poor Situational Awareness After Climax Runs (Aug 2026):** Loading up **15 long positions** on a bounce right after a steep parabolic run (forgetting the UTAD / fakeout risk), suffering painful round-trips on the Aug 18 gap-down. *Fix: Stay light after climax moves and respect breadth warnings.*
3. **Behavioral Slippage After Good Runs (June 2026):** Getting relaxed after a great Apr–May run, taking B-setups, chasing entries, and widening stops. *Fix: Size up slower, withdraw profits ("manual drawdown"), and log every mistake in a private journal (e.g., private Discord channel) to stay accountable.*

---

### Daily Routine & Part-Time Viability
- **Don't need 100% screen time:** Luk notes that even with a 9–5 job (10%–20% of his screen time), triple-digit returns are achievable once your process is dialed in—focus on pre-market scanning, key daily/weekly levels, and disciplined hard stops.
- **Must enjoy the boring work:** Chart study (scrolling decades back on weekly/1h charts), private mistake journaling, and daily watchlist maintenance—not just clicking buttons—are what separate top performers from mediocre traders.
`
    },
    {
      id: "ml_checklist",
      number: "07",
      title: "Interactive Martin Luk Pre-Trade Checklist (2026)",
      shortTitle: "7. Pre-Trade Checklist",
      icon: "✅",
      summary: "Mandatory pre-flight checklist: verify all 10 non-negotiable 2026 Martin Luk rules ($100M+ liquidity, ADR%, clustered EMAs/AVWAP, UTAD check, ≤50% ADR stop, 0.3%–0.5% risk, and cycle-aware exit plan)."
    },
    {
      id: "ml_calculator",
      number: "08",
      title: "Interactive Stop Compression & Exponential R-Multiple Calculator",
      shortTitle: "8. Stop & R Calculator",
      icon: "🧮",
      summary: "Calculate exact share sizing at 0.3%–0.5% risk, verify the ≤50% ADR limit, compare compressed vs. conventional R-multiples, and generate your cycle-aware scaling plan."
    }
  ]
};
