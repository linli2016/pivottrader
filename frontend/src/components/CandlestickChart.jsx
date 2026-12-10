import React, { useEffect, useRef, useState, useCallback, useMemo, useImperativeHandle, forwardRef } from 'react';
import { createChart, CandlestickSeries, LineSeries, HistogramSeries, createSeriesMarkers, CrosshairMode, PriceScaleMode, LineStyle } from 'lightweight-charts';
import { getLocalDateStr } from '../utils/dateUtils';
import MansfieldYearlyThumbnail, { aggregateBarsToYearly, MANSFIELD_THUMBNAIL_HEIGHT } from './MansfieldYearlyThumbnail';

// Helper to calculate Simple Moving Average (SMA)
function calculateSMA(data, period, key = 'close') {
  if (!data || data.length < period) return [];
  const smaData = [];
  let sum = 0;
  for (let i = 0; i < data.length; i++) {
    const val = Number(data[i][key]) || 0;
    sum += val;
    if (i >= period) {
      sum -= Number(data[i - period][key]) || 0;
    }
    if (i >= period - 1) {
      smaData.push({
        time: data[i].time,
        value: sum / period
      });
    }
  }
  return smaData;
}

// Helper to calculate Exponential Moving Average (EMA)
function calculateEMA(data, period) {
  if (!data || data.length < period) return [];
  const emaData = [];
  const multiplier = 2 / (period + 1);

  let sum = 0;
  for (let i = 0; i < period; i++) {
    sum += data[i].close;
  }
  let prevEma = sum / period;
  emaData.push({ time: data[period - 1].time, value: prevEma });

  for (let i = period; i < data.length; i++) {
    const currentClose = data[i].close;
    const currentEma = (currentClose - prevEma) * multiplier + prevEma;
    emaData.push({ time: data[i].time, value: currentEma });
    prevEma = currentEma;
  }
  return emaData;
}

// Helper to calculate Anchored Volume Weighted Average Price (AVWAP) from an anchor date
export function computeAVWAP(bars, anchorTime) {
  if (!bars || bars.length === 0 || !anchorTime) return [];
  const anchorKey = typeof anchorTime === 'string'
    ? anchorTime
    : (anchorTime?.year ? `${anchorTime.year}-${String(anchorTime.month).padStart(2, '0')}-${String(anchorTime.day).padStart(2, '0')}` : String(anchorTime));

  let startIdx = bars.findIndex((b) => {
    const bKey = typeof b.time === 'string'
      ? b.time
      : (b.time?.year ? `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}` : String(b.time));
    return bKey >= anchorKey;
  });

  if (startIdx === -1) {
    startIdx = 0;
  }

  let cumVol = 0;
  let cumTypicalVol = 0;
  const result = [];

  for (let i = startIdx; i < bars.length; i++) {
    const bar = bars[i];
    const vol = Number(bar.volume ?? bar.vol ?? bar.value ?? 0);
    const high = Number(bar.high ?? bar.close);
    const low = Number(bar.low ?? bar.close);
    const close = Number(bar.close);
    const typical = (high + low + close) / 3;

    cumVol += vol;
    cumTypicalVol += typical * vol;

    const vwap = cumVol > 0 ? cumTypicalVol / cumVol : typical;
    result.push({
      time: bar.time,
      price: vwap,
      logical: i,
    });
  }

  return result;
}

/**
 * Computes volume bar styling with TradingView "Simple Volume with Pocket Pivots" rules.
 *
 * States (when isSmart is true):
 * 1. Pocket Pivot (Blue):
 *    Up-day where volume > highest down-day volume of the last 10 trading sessions (4 on weekly, 3 on monthly).
 * 2. Volume Dry-Up / VDU (Amber/Orange):
 *    Volume <= 20% of 50-day average volume (or <= 25% on weekly/monthly).
 * 3. High Up Volume / Institutional Buying (Vivid Green):
 *    Up-day where volume > 50-period SMA volume (10 on weekly/monthly).
 * 4. High Down Volume / Institutional Distribution (Vivid Red):
 *    Down-day where volume > 50-period SMA volume.
 * 5. Low / Below-Average Volume Noise (Gray #797b86):
 *    Volume <= 50-period SMA volume, non-actionable churning.
 *
 * Classic Mode (when isSmart is false):
 * - Up-day: TradingView green rgba(8, 153, 129, 0.45)
 * - Down-day: TradingView red rgba(242, 54, 69, 0.45)
 */
export function computeVolumeBars(chartData, timeframe = 'daily', isSmart = true) {
  if (!chartData || chartData.length === 0) return [];

  const isWeekly = timeframe === 'weekly';
  const isMonthly = timeframe === 'monthly';
  const volPeriod = (isWeekly || isMonthly) ? 10 : 50;
  const ppLookback = isWeekly ? 4 : (isMonthly ? 3 : 10);

  const n = chartData.length;
  const smaValues = new Float64Array(n);
  let runningSum = 0;

  for (let i = 0; i < n; i++) {
    const v = Number(chartData[i].volume) || 0;
    runningSum += v;
    if (i >= volPeriod) {
      runningSum -= (Number(chartData[i - volPeriod].volume) || 0);
      smaValues[i] = runningSum / volPeriod;
    } else {
      smaValues[i] = runningSum / (i + 1);
    }
  }

  // Pre-calculate up/down status with zero lookahead bias
  const isUpArr = new Uint8Array(n);
  const isDownArr = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const curr = chartData[i];
    const prev = i > 0 ? chartData[i - 1] : null;
    const prevClose = prev ? Number(prev.close) : Number(curr.open);
    const c = Number(curr.close);
    const o = Number(curr.open);
    if (c > prevClose || (c === prevClose && c >= o)) {
      isUpArr[i] = 1;
    } else if (c < prevClose || (c === prevClose && c < o)) {
      isDownArr[i] = 1;
    }
  }

  const result = new Array(n);

  for (let i = 0; i < n; i++) {
    const d = chartData[i];
    const vol = Number(d.volume) || 0;
    const isUp = isUpArr[i] === 1;
    const isDown = isDownArr[i] === 1;
    const smaVol = smaValues[i];

    // Pocket Pivot: up-day with volume > highest down-day volume of strictly prior ppLookback sessions
    let maxDownVol = 0;
    let hasPriorDown = false;
    const lookbackStart = Math.max(0, i - ppLookback);
    for (let j = lookbackStart; j < i; j++) {
      if (isDownArr[j] === 1) {
        const vJ = Number(chartData[j].volume) || 0;
        if (vJ > maxDownVol) maxDownVol = vJ;
        hasPriorDown = true;
      }
    }

    const isPP = isUp && ((hasPriorDown && vol > maxDownVol) || (!hasPriorDown && vol > smaVol));
    const isVDU = smaVol > 0 && (vol <= smaVol * 0.20);
    const isAboveAvg = smaVol > 0 && vol > smaVol;

    // Rolling 20-bar Up/Down volume ratio (CAN SLIM accumulation/distribution metric)
    let upVol20 = 0;
    let downVol20 = 0;
    const udStart = Math.max(0, i - 19);
    for (let k = udStart; k <= i; k++) {
      const vk = Number(chartData[k].volume) || 0;
      if (isUpArr[k] === 1) upVol20 += vk;
      else if (isDownArr[k] === 1) downVol20 += vk;
    }
    const udRatio = downVol20 > 0 ? (upVol20 / downVol20) : (upVol20 > 0 ? 9.9 : 1.0);
    const rvol = smaVol > 0 ? (vol / smaVol) : 1.0;

    // Volume Extremes Detection (strictly prior lookback — zero lookahead bias)
    const lookbackYear = isWeekly ? 52 : (isMonthly ? 12 : 252);
    const lookbackQuarter = isWeekly ? 13 : (isMonthly ? 3 : 63);

    let isHVE = false;
    let isHVY = false;
    let isHVQ = false;
    let isLVQ = false;

    if (!isWeekly && !isMonthly && i >= 10 && vol > 0) {
      // 1. Highest Volume Ever (requires at least 60 historical bars)
      if (i >= 60) {
        let maxPriorEver = 0;
        for (let j = 0; j < i; j++) {
          const vJ = Number(chartData[j].volume) || 0;
          if (vJ > maxPriorEver) maxPriorEver = vJ;
        }
        if (maxPriorEver > 0 && vol > maxPriorEver) {
          isHVE = true;
        }
      }

      // 2. Highest Volume in a Year (HVY)
      if (!isHVE && i >= Math.min(30, lookbackQuarter)) {
        const yStart = Math.max(0, i - lookbackYear);
        let maxY = 0;
        for (let j = yStart; j < i; j++) {
          const vJ = Number(chartData[j].volume) || 0;
          if (vJ > maxY) maxY = vJ;
        }
        if (maxY > 0 && vol > maxY) {
          isHVY = true;
        }
      }

      // 3. Highest Volume in a Quarter (HVQ - daily timeframe only)
      if (!isHVE && !isHVY && i >= Math.min(20, lookbackQuarter)) {
        const qStart = Math.max(0, i - lookbackQuarter);
        let maxQ = 0;
        for (let j = qStart; j < i; j++) {
          const vJ = Number(chartData[j].volume) || 0;
          if (vJ > maxQ) maxQ = vJ;
        }
        if (maxQ > 0 && vol > maxQ) {
          isHVQ = true;
        }
      }

      // 4. Lowest Volume in a Quarter (LVQ - supply dry-up, daily timeframe only)
      if (i >= Math.min(20, lookbackQuarter)) {
        const qStart = Math.max(0, i - lookbackQuarter);
        let minQ = Infinity;
        for (let j = qStart; j < i; j++) {
          const vJ = Number(chartData[j].volume) || 0;
          if (vJ > 0 && vJ < minQ) minQ = vJ;
        }
        if (minQ < Infinity && vol < minQ) {
          isLVQ = true;
        }
      }
    }

    // Attach computed telemetry to bar object for legend, tooltip, and screenshots
    d.vol_sma = smaVol;
    d.rvol = rvol;
    d.ud_ratio = udRatio;
    d.is_pocket_pivot = isPP;
    d.is_dry_volume = isVDU;
    d.is_hve = isHVE;
    d.is_hvy = isHVY;
    d.is_hvq = isHVQ;
    d.is_lvq = isLVQ;

    let barColor;
    if (isSmart) {
      if (isPP) {
        // Pocket Pivot: Electric / Vibrant Blue
        barColor = 'rgba(14, 165, 233, 0.95)';
      } else if (isVDU) {
        // Volume Dry-Up (VDU): Amber / Warm Orange
        barColor = 'rgba(245, 158, 11, 0.90)';
      } else if (isAboveAvg && isUp) {
        // Above-average demand: TradingView Green
        barColor = 'rgba(8, 153, 129, 0.85)';
      } else if (isAboveAvg && isDown) {
        // Above-average distribution: TradingView Red
        barColor = 'rgba(242, 54, 69, 0.85)';
      } else {
        // Routine below-average volume: Gray (#797b86)
        barColor = '#797b86';
      }
    } else {
      // Classic Mode: binary green/red
      barColor = (d.close >= d.open) ? 'rgba(8, 153, 129, 0.45)' : 'rgba(242, 54, 69, 0.45)';
    }

    result[i] = {
      time: d.time,
      value: vol,
      color: barColor,
    };
  }

  return result;
}

/**
 * Returns series markers for volume extremes (HVE, HVY, HVQ, LVQ) to render on volumeSeries.
 * Note: Volume extreme markers are only shown on the daily chart (omitted on weekly & monthly charts).
 */
export function getVolumeExtremeMarkers(chartData, timeframe = 'daily', isSmart = true) {
  if (!isSmart || !Array.isArray(chartData) || chartData.length === 0) return [];
  if (timeframe !== 'daily') return [];

  const markers = [];
  for (let i = 0; i < chartData.length; i++) {
    const d = chartData[i];
    if (d.is_hve) {
      markers.push({
        time: d.time,
        position: 'aboveBar',
        color: '#ec4899',
        shape: 'arrowDown',
        text: 'HVE',
        size: 1,
      });
    } else if (d.is_hvy) {
      markers.push({
        time: d.time,
        position: 'aboveBar',
        color: '#38bdf8',
        shape: 'arrowDown',
        text: 'HVY',
        size: 0.9,
      });
    } else if (d.is_hvq) {
      markers.push({
        time: d.time,
        position: 'aboveBar',
        color: '#34d399',
        shape: 'arrowDown',
        text: 'HVQ',
        size: 0.8,
      });
    } else if (d.is_lvq) {
      markers.push({
        time: d.time,
        position: 'aboveBar',
        color: '#fbbf24',
        shape: 'circle',
        text: 'LVQ',
        size: 0.6,
      });
    }
  }

  markers.sort((a, b) => {
    const ta = typeof a.time === 'string' ? a.time : `${a.time.year}-${String(a.time.month).padStart(2, '0')}-${String(a.time.day).padStart(2, '0')}`;
    const tb = typeof b.time === 'string' ? b.time : `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}`;
    return ta.localeCompare(tb);
  });

  return markers;
}

// Helper to resolve Monday date string (YYYY-MM-DD) for a given date
export function getMondayOfWeek(dateStr) {
  if (!dateStr) return null;
  let y, m, d;
  if (typeof dateStr === 'string') {
    const parts = dateStr.slice(0, 10).split('-');
    if (parts.length < 3) return dateStr;
    y = parseInt(parts[0], 10);
    m = parseInt(parts[1], 10);
    d = parseInt(parts[2], 10);
  } else if (dateStr.year) {
    y = dateStr.year;
    m = dateStr.month;
    d = dateStr.day;
  } else {
    return String(dateStr);
  }

  const dt = new Date(Date.UTC(y, m - 1, d));
  const day = dt.getUTCDay(); // 0 is Sun, 1 is Mon, ... 6 is Sat
  const diffToMonday = day === 0 ? -6 : 1 - day;
  const monday = new Date(dt);
  monday.setUTCDate(dt.getUTCDate() + diffToMonday);

  const my = monday.getUTCFullYear();
  const mm = String(monday.getUTCMonth() + 1).padStart(2, '0');
  const md = String(monday.getUTCDate()).padStart(2, '0');
  return `${my}-${mm}-${md}`;
}

// Helper to aggregate daily OHLCV bars into weekly bars (aligned to Monday of each week)
export function aggregateDailyBarsToWeekly(dailyBars) {
  if (!dailyBars || dailyBars.length === 0) return [];

  const weeklyMap = new Map();
  for (let i = 0; i < dailyBars.length; i++) {
    const bar = dailyBars[i];
    const timeStr = typeof bar.time === 'string'
      ? bar.time
      : (bar.time?.year ? `${bar.time.year}-${String(bar.time.month).padStart(2, '0')}-${String(bar.time.day).padStart(2, '0')}` : String(bar.time));

    const weekKey = getMondayOfWeek(timeStr);
    if (!weeklyMap.has(weekKey)) {
      weeklyMap.set(weekKey, {
        time: weekKey,
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
        volume: bar.volume || 0,
        rs_line: bar.rs_line ?? null,
        is_rs_blue_dot: Boolean(bar.is_rs_blue_dot),
        dailyDates: [timeStr],
      });
    } else {
      const wBar = weeklyMap.get(weekKey);
      wBar.high = Math.max(wBar.high, bar.high);
      wBar.low = Math.min(wBar.low, bar.low);
      wBar.close = bar.close;
      wBar.volume += (bar.volume || 0);
      if (bar.rs_line !== undefined && bar.rs_line !== null) {
        wBar.rs_line = bar.rs_line;
      }
      if (bar.is_rs_blue_dot) {
        wBar.is_rs_blue_dot = true;
      }
      wBar.dailyDates.push(timeStr);
    }
  }

  const weeklyBars = Array.from(weeklyMap.values());
  weeklyBars.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));

  // Compute 52-week rolling RS Blue Dot on weekly closes if not already flagged
  for (let i = 0; i < weeklyBars.length; i++) {
    const startIdx = Math.max(0, i - 52);
    let maxRs = -Infinity;
    let maxClose = -Infinity;
    for (let j = startIdx; j < i; j++) {
      if (weeklyBars[j].rs_line !== null && weeklyBars[j].rs_line > maxRs) maxRs = weeklyBars[j].rs_line;
      if (weeklyBars[j].close > maxClose) maxClose = weeklyBars[j].close;
    }
    if (i > 5 && weeklyBars[i].rs_line !== null && maxRs > -Infinity) {
      if (weeklyBars[i].rs_line >= maxRs && weeklyBars[i].close < maxClose) {
        weeklyBars[i].is_rs_blue_dot = true;
      }
    }
  }

  return weeklyBars;
}

// Helper to aggregate daily OHLCV bars into monthly bars (aligned to the 1st of each month)
export function aggregateDailyBarsToMonthly(dailyBars) {
  if (!dailyBars || dailyBars.length === 0) return [];

  const monthlyMap = new Map();
  for (let i = 0; i < dailyBars.length; i++) {
    const bar = dailyBars[i];
    if (!bar) continue;
    const timeStr = typeof bar.time === 'string'
      ? bar.time
      : (bar.time?.year ? `${bar.time.year}-${String(bar.time.month).padStart(2, '0')}-${String(bar.time.day).padStart(2, '0')}` : String(bar.time));

    const monthKey = `${timeStr.slice(0, 7)}-01`;
    if (!monthlyMap.has(monthKey)) {
      monthlyMap.set(monthKey, {
        time: monthKey,
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
        volume: bar.volume || 0,
        rs_line: bar.rs_line ?? null,
        is_rs_blue_dot: Boolean(bar.is_rs_blue_dot),
        dailyDates: [timeStr],
      });
    } else {
      const mBar = monthlyMap.get(monthKey);
      mBar.high = Math.max(mBar.high, bar.high);
      mBar.low = Math.min(mBar.low, bar.low);
      mBar.close = bar.close;
      mBar.volume += (bar.volume || 0);
      if (bar.rs_line !== undefined && bar.rs_line !== null) {
        mBar.rs_line = bar.rs_line;
      }
      if (bar.is_rs_blue_dot) {
        mBar.is_rs_blue_dot = true;
      }
      mBar.dailyDates.push(timeStr);
    }
  }

  const monthlyBars = Array.from(monthlyMap.values());
  monthlyBars.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));

  // Compute 12-month rolling RS Blue Dot on monthly closes if not already flagged
  for (let i = 0; i < monthlyBars.length; i++) {
    const startIdx = Math.max(0, i - 12);
    let maxRs = -Infinity;
    let maxClose = -Infinity;
    for (let j = startIdx; j < i; j++) {
      if (monthlyBars[j].rs_line !== null && monthlyBars[j].rs_line > maxRs) maxRs = monthlyBars[j].rs_line;
      if (monthlyBars[j].close > maxClose) maxClose = monthlyBars[j].close;
    }
    if (i > 2 && monthlyBars[i].rs_line !== null && maxRs > -Infinity) {
      if (monthlyBars[i].rs_line >= maxRs && monthlyBars[i].close < maxClose) {
        monthlyBars[i].is_rs_blue_dot = true;
      }
    }
  }

  return monthlyBars;
}

// Helper to calculate ATR% multiple from 50-SMA (TradingView jfsrev / Fred6724 Parity)
// A = ATR% = atr_20d (which is daily ATR / close * 100)
// B = % Gain from 50-MA = (close - sma_50) / sma_50 * 100
// Multiple = B / A
export function calculateAtrMultiple50(bar) {
  if (!bar) return null;
  const close = Number(bar.close);
  const sma50 = Number(bar.sma_50);
  const atr20 = Number(bar.atr_20d);

  if (close && sma50 && sma50 > 0 && atr20 && atr20 > 0) {
    const pctGain = ((close - sma50) / sma50) * 100;
    return Number((pctGain / atr20).toFixed(2));
  }

  if (bar.ext_atr_50 !== undefined && bar.ext_atr_50 !== null) {
    return Number(bar.ext_atr_50);
  }

  return null;
}

export function getCombinedTradeMarkers(chartData, showRsLine, tradeExecutions, showAtrDots = true) {
  const markers = [];

  // Trade Executions (Buys/Sells from Journal)
  if (Array.isArray(tradeExecutions) && tradeExecutions.length > 0 && Array.isArray(chartData) && chartData.length > 0) {
    const barTimes = chartData.map((d) => (typeof d.time === 'string' ? d.time : (d.time?.year ? `${d.time.year}-${String(d.time.month).padStart(2, '0')}-${String(d.time.day).padStart(2, '0')}` : String(d.time))));
    tradeExecutions.forEach((e) => {
      const rawDate = (e.date_time ? e.date_time.slice(0, 10) : e.trade_date) || '';
      if (!rawDate) return;
      let barTime = barTimes.find((t) => t === rawDate);
      if (!barTime) {
        let closest = barTimes[0];
        let minDiff = Math.abs(new Date(rawDate).getTime() - new Date(closest).getTime());
        for (let i = 1; i < barTimes.length; i++) {
          const diff = Math.abs(new Date(rawDate).getTime() - new Date(barTimes[i]).getTime());
          if (diff < minDiff) { minDiff = diff; closest = barTimes[i]; }
        }
        barTime = closest;
      }
      if (!barTime) return;
      const isBuy = e.side === 'BUY';
      markers.push({
        time: barTime,
        position: isBuy ? 'belowBar' : 'aboveBar',
        color: isBuy ? '#00f0ff' : '#d946ef',
        shape: isBuy ? 'arrowUp' : 'arrowDown',
        size: 1.5,
      });
    });
  }

  markers.sort((a, b) => {
    const ta = typeof a.time === 'string' ? a.time : `${a.time.year}-${String(a.time.month).padStart(2, '0')}-${String(a.time.day).padStart(2, '0')}`;
    const tb = typeof b.time === 'string' ? b.time : `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}`;
    return ta.localeCompare(tb);
  });
  return markers;
}

/**
 * Normalizes the Relative Strength (Stock / SPY) line to between -1.0 and +1.0.
 *
 * Formula:
 * Maps the minimum RS value across the series to -1.0 and the maximum RS value to +1.0,
 * with 0.0 being the exact neutral midpoint of the relative strength range.
 *
 * This allows traders to easily judge the relative strength of any stock:
 * - Values near +1.0: Stock is trading at/near its peak relative strength vs SPY (market leader).
 * - Values near 0.0: Stock is in the middle of its relative strength range (neutral).
 * - Values near -1.0: Stock is near its relative strength trough (market laggard).
 */
export function attachNormalizedRs(bars) {
  if (!bars || bars.length === 0) return [];

  let minRs = Infinity;
  let maxRs = -Infinity;
  let count = 0;

  for (let i = 0; i < bars.length; i++) {
    const raw = bars[i]?.rs_line;
    if (raw !== undefined && raw !== null && !isNaN(raw)) {
      const num = Number(raw);
      if (num < minRs) minRs = num;
      if (num > maxRs) maxRs = num;
      count++;
    }
  }

  const range = maxRs - minRs;

  return bars.map((bar) => {
    const raw = bar?.rs_line;
    let normVal = null;
    if (raw !== undefined && raw !== null && !isNaN(raw) && count > 0) {
      if (range > 0.00001) {
        normVal = ((Number(raw) - minRs) / range) * 2.0 - 1.0;
        normVal = Math.max(-1.0, Math.min(1.0, normVal));
        normVal = Number(normVal.toFixed(4));
      } else {
        normVal = 0.0;
      }
    }

    return {
      ...bar,
      normalized_rs: normVal,
    };
  });
}


/**
 * Computes responsive scale margins for Price, Volume, and RS panels so that:
 * 1. Volume bars are prominent (~28% height) and share space with price bars like TradingView.
 * 2. Candlesticks have full vertical range and can overlap gracefully with volume during pullbacks/lows.
 * 3. When enabled, RS panel and Mansfield Yearly Thumbnail sit cleanly at the bottom (58px).
 */
export function getPanelMargins(containerHeight, showRs = true, isCompact = false) {
  const H = typeof containerHeight === 'number' && containerHeight > 60 ? containerHeight : 300;
  const timeScaleH = isCompact ? 0 : 26; // standard time scale height in px
  const plotH = Math.max(50, H - timeScaleH);

  // Exact outer height of MansfieldYearlyThumbnail: 58px
  const THUMBNAIL_HEIGHT = MANSFIELD_THUMBNAIL_HEIGHT || 58;

  // Leave comfortable top clearance so the toolbar overlay (~32-36px) never covers candlestick bars
  const topClearancePx = isCompact ? 24 : (showRs ? 54 : 30);
  const priceTop = Math.min(0.22, Math.max(0.06, topClearancePx / plotH));

  if (isCompact) {
    return {
      price: { top: priceTop, bottom: 0.04 },
      volume: { top: 0.98, bottom: 0.0 },
      rs: { top: 0.98, bottom: 0.0 },
    };
  }

  // TradingView volume layout: volume bars occupy the bottom ~16-18% of the plot area,
  // creating a clean, aesthetically balanced space between normal volume bars and price candles.
  if (!showRs) {
    return {
      price: { top: priceTop, bottom: 0.16 },
      volume: { top: 0.84, bottom: 0.0 },
      rs: { top: 0.95, bottom: 0.0 },
    };
  }

  // Fraction of plot height occupied by RS panel to equal THUMBNAIL_HEIGHT (58px)
  const rsFraction = Math.min(0.25, Math.max(0.06, THUMBNAIL_HEIGHT / plotH));
  const rsBottom = 0.005;
  const rsTop = 1.0 - rsFraction;

  // Volume sits on the baseline immediately above the RS panel and reaches upward ~18%
  const volFraction = 0.18;
  const volBottom = rsFraction + 0.005;
  const volTop = Math.max(0.30, 1.0 - (volBottom + volFraction));

  // Price panel sits with comfortable spacing above the volume baseline (rsFraction + 0.18),
  // providing a clean gap like TradingView so normal candles don't collide with volume bars,
  // while extreme volume spikes can still gracefully reach near lows.
  const priceBottom = rsFraction + 0.18;

  return {
    price: { top: priceTop, bottom: priceBottom },
    volume: { top: volTop, bottom: volBottom },
    rs: { top: rsTop, bottom: rsBottom },
  };
}

// Calculate responsive visible bars based on container width and total data available
// For daily: ~147 bars (7 months) up to ~252 bars (>9-12 months).
// For weekly: ~75-180 bars (1.5-3.5 years of base structure).
// For monthly: full history (all available bars, at least 60 bars / 5 years).
function getResponsiveVisibleBars(containerWidth, timeframe = 'daily', totalBars = 0) {
  const w = containerWidth || (typeof window !== 'undefined' ? window.innerWidth : 800);
  if (timeframe === 'monthly') {
    if (totalBars > 0) {
      return Math.max(60, totalBars + 4);
    }
    const bars = Math.round(w / 8);
    return Math.max(60, Math.min(240, bars));
  }
  if (timeframe === 'weekly') {
    const bars = Math.round(w / 5.5);
    return Math.max(75, Math.min(180, bars));
  }
  const bars = Math.round(w / 5.4);
  return Math.max(147, Math.min(252, bars));
}

// Module-level in-memory cache for stock earnings to avoid repeated network queries
const earningsCache = new Map();

// Module-level in-memory cache for user chart drawings (lines, text) to avoid repeated network queries
const chartDrawingsCache = new Map();

// Custom Primitive to draw a vertical dashed line for As-of Date
class VerticalLinePrimitive {
  constructor(time, options = {}) {
    this._time = time;
    this._options = options;
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
    this._paneView = {
      renderer: () => ({
        draw: (target) => this._draw(target),
        drawBackground: (target) => this._draw(target),
      }),
      zOrder: () => 'top',
    };
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
  }

  updateTime(time) {
    this._time = time;
    if (this._requestUpdate) {
      this._requestUpdate();
    }
  }

  paneViews() {
    return [this._paneView];
  }

  _draw(target) {
    if (!this._chart || !this._series || !this._time) return;
    const timeScale = this._chart.timeScale();
    const x = timeScale.timeToCoordinate(this._time);
    if (x === null || x < 0) return;

    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio, verticalPixelRatio, bitmapSize }) => {
      const pixelX = Math.round(x * horizontalPixelRatio);
      if (pixelX < 0 || pixelX > bitmapSize.width) return;

      const vRatio = verticalPixelRatio || horizontalPixelRatio || 1;
      const hRatio = horizontalPixelRatio || 1;

      ctx.save();
      ctx.beginPath();
      ctx.setLineDash([3 * vRatio, 3 * vRatio]);
      ctx.strokeStyle = this._options.color || 'rgba(56, 189, 248, 0.45)';
      ctx.lineWidth = Math.max(1, Math.round(1 * hRatio));
      ctx.moveTo(pixelX, 0);
      ctx.lineTo(pixelX, bitmapSize.height);
      ctx.stroke();
      ctx.restore();
    });
  }
}

// Volume Profile (Volume by Price) Primitive — computes VBP from OHLCV bars client-side
class VolumeProfilePrimitive {
  constructor() {
    this._bars = null;   // full OHLCV array
    this._visible = false;
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
    this._paneView = {
      renderer: () => ({
        draw: (target) => this._draw(target),
        drawBackground: () => {},
      }),
      zOrder: () => 'normal',
    };
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
  }

  update(bars, visible) {
    this._bars = bars;
    this._visible = Boolean(visible);
    if (this._requestUpdate) this._requestUpdate();
  }

  paneViews() {
    return [this._paneView];
  }

  _computeBins(bars, numBins) {
    if (!bars || bars.length === 0) return null;
    let priceMin = Infinity, priceMax = -Infinity;
    for (const b of bars) {
      if (b.low  < priceMin) priceMin = b.low;
      if (b.high > priceMax) priceMax = b.high;
    }
    if (priceMin >= priceMax) return null;

    const binSize = (priceMax - priceMin) / numBins;
    const bins = new Float64Array(numBins);

    for (const b of bars) {
      const vol = Number(b.volume) || 0;
      if (vol <= 0) continue;
      const barRange = b.high - b.low;
      if (barRange <= 0) {
        const bi = Math.min(numBins - 1, Math.floor((b.close - priceMin) / binSize));
        bins[bi] += vol;
        continue;
      }
      const firstBin = Math.floor((b.low  - priceMin) / binSize);
      const lastBin  = Math.min(numBins - 1, Math.floor((b.high - priceMin) / binSize));
      for (let bi = firstBin; bi <= lastBin; bi++) {
        const binLow  = priceMin + bi * binSize;
        const binHigh = binLow + binSize;
        const overlap = Math.min(b.high, binHigh) - Math.max(b.low, binLow);
        bins[bi] += vol * (overlap / barRange);
      }
    }

    let maxVol = 0, pocIdx = 0;
    for (let i = 0; i < numBins; i++) {
      if (bins[i] > maxVol) { maxVol = bins[i]; pocIdx = i; }
    }

    return { bins, binSize, priceMin, maxVol, pocIdx, numBins };
  }

  _draw(target) {
    if (!this._visible || !this._bars || this._bars.length === 0 || !this._series || !this._chart) return;

    // Use only bars visible in the current time range for a responsive profile
    let barsToUse = this._bars;
    try {
      const range = this._chart.timeScale().getVisibleLogicalRange();
      if (range) {
        const from = Math.max(0, Math.floor(range.from));
        const to   = Math.min(this._bars.length - 1, Math.ceil(range.to));
        if (to > from) barsToUse = this._bars.slice(from, to + 1);
      }
    } catch (_) {}

    const NUM_BINS = 80;
    const computed = this._computeBins(barsToUse, NUM_BINS);
    if (!computed) return;
    const { bins, binSize, priceMin, maxVol, pocIdx, numBins } = computed;

    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio, verticalPixelRatio, bitmapSize }) => {
      const vRatio = verticalPixelRatio || horizontalPixelRatio || 1;
      const hRatio = horizontalPixelRatio || 1;
      const rightX = bitmapSize.width;
      const maxBarWidth = Math.min(160 * hRatio, bitmapSize.width * 0.20);

      ctx.save();
      for (let i = 0; i < numBins; i++) {
        if (bins[i] <= 0) continue;

        const binTopPrice    = priceMin + i * binSize;
        const binBottomPrice = binTopPrice + binSize;
        const yTop    = this._series.priceToCoordinate(binTopPrice);
        const yBottom = this._series.priceToCoordinate(binBottomPrice);
        if (yTop === null || yBottom === null || isNaN(yTop) || isNaN(yBottom)) continue;

        const barH = Math.max(1.5 * vRatio, Math.abs((yBottom - yTop) * vRatio) - 1);
        const barY = Math.min(yTop, yBottom) * vRatio;
        if (barY > bitmapSize.height || barY + barH < 0) continue;

        const barW = Math.max(2 * hRatio, (bins[i] / maxVol) * maxBarWidth);
        ctx.fillStyle = 'rgba(56, 189, 248, 0.20)';  // uniform light sky-blue for all bars
        ctx.fillRect(rightX - barW, barY, barW, barH);
      }
      ctx.restore();
    });
  }
}

// Custom Primitive to draw delicate TradingView-style pinhead dots for 50-SMA ATR Climax Extension and RS Blue Dots
class ClimaxDotsPrimitive {
  constructor() {
    this._data = [];
    this._showRsLine = false;
    this._showAtrDots = true;
    this._isDaily = true;
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
    this._paneView = {
      renderer: () => ({
        draw: (target) => this._draw(target),
        drawBackground: () => {},
      }),
      zOrder: () => 'top',
    };
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = () => {};
  }

  update(chartData, showRsLine, showAtrDots, isDaily = true) {
    this._data = chartData || [];
    this._showRsLine = Boolean(showRsLine);
    this._showAtrDots = Boolean(showAtrDots);
    this._isDaily = Boolean(isDaily);
    if (this._requestUpdate) {
      this._requestUpdate();
    }
  }

  paneViews() {
    return [this._paneView];
  }

  _draw(target) {
    if (!this._chart || !this._series || !this._data || this._data.length === 0) return;
    if (!this._showRsLine && !this._showAtrDots) return;

    let from = 0;
    let to = this._data.length - 1;
    try {
      const range = this._chart.timeScale().getVisibleLogicalRange();
      if (range) {
        from = Math.max(0, Math.floor(range.from) - 2);
        to = Math.min(this._data.length - 1, Math.ceil(range.to) + 2);
      }
    } catch (_) {}

    if (from > to) return;

    const timeScale = this._chart.timeScale();

    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio, verticalPixelRatio, bitmapSize }) => {
      const hRatio = horizontalPixelRatio || 1;
      const vRatio = verticalPixelRatio || horizontalPixelRatio || 1;

      ctx.save();
      for (let i = from; i <= to; i++) {
        const d = this._data[i];
        if (!d) continue;

        const hasRsDot = Boolean(this._showRsLine && d.is_rs_blue_dot);
        const mult = (this._showAtrDots && this._isDaily) ? calculateAtrMultiple50(d) : null;
        const hasAtrDot = mult !== null && mult >= 7.0;

        if (!hasRsDot && !hasAtrDot) continue;

        let xCoord = timeScale.logicalToCoordinate(i);
        if (xCoord === null || isNaN(xCoord)) {
          xCoord = timeScale.timeToCoordinate(d.time);
        }
        if (xCoord === null || isNaN(xCoord)) continue;

        const pixelX = Math.round(xCoord * hRatio);
        if (pixelX < 0 || pixelX > bitmapSize.width) continue;

        const highPrice = Number(d.high) || Number(d.close) || 0;
        if (highPrice <= 0) continue;
        const highYCoord = this._series.priceToCoordinate(highPrice);
        if (highYCoord === null || isNaN(highYCoord)) continue;

        // Base floating clearance above high wick in CSS pixels (~28px matching TradingView)
        const baseClearance = 28;

        // 1. RS Blue Dot (clean visible pinhead, radius ~2.7px)
        if (hasRsDot) {
          const rsCssY = hasAtrDot ? (highYCoord - baseClearance * 0.75) : (highYCoord - baseClearance);
          const pixelY = Math.round(rsCssY * vRatio);
          if (pixelY >= 0 && pixelY <= bitmapSize.height) {
            ctx.beginPath();
            ctx.arc(pixelX, pixelY, 2.7 * hRatio, 0, 2 * Math.PI, false);
            ctx.fillStyle = '#38bdf8';
            ctx.fill();
          }
        }

        // 2. 50-SMA ATR Climax Extension Dot (balanced pinhead matching TradingView)
        if (hasAtrDot) {
          let color = '#fbbf24'; // Yellow (7.0x - 8.5x)
          let radiusCss = 2.7;   // Balanced pinhead radius (~5.4px diameter)
          if (mult >= 10.0) {
            color = '#ef4444';   // Red (>= 10.0x)
            radiusCss = 3.5;
          } else if (mult >= 8.5) {
            color = '#f97316';   // Orange (8.5x - 10.0x)
            radiusCss = 3.1;
          }

          const atrCssY = hasRsDot ? (highYCoord - baseClearance * 1.35) : (highYCoord - baseClearance);
          const pixelY = Math.round(atrCssY * vRatio);
          if (pixelY >= 0 && pixelY <= bitmapSize.height) {
            ctx.beginPath();
            ctx.arc(pixelX, pixelY, radiusCss * hRatio, 0, 2 * Math.PI, false);
            ctx.fillStyle = color;
            ctx.fill();
          }
        }
      }
      ctx.restore();
    });
  }
}

// Helper to resolve the matching time bar index in data
function resolveAsOfIndex(data, targetDate) {
  if (!data || data.length === 0 || !targetDate || targetDate === 'latest') return -1;
  const targetStr = typeof targetDate === 'string'
    ? targetDate.trim()
    : (targetDate?.year ? `${targetDate.year}-${String(targetDate.month).padStart(2, '0')}-${String(targetDate.day).padStart(2, '0')}` : String(targetDate).slice(0, 10));

  const exact = data.findIndex(d => {
    const t = typeof d.time === 'string' ? d.time : (d.time?.year ? `${d.time.year}-${String(d.time.month).padStart(2, '0')}-${String(d.time.day).padStart(2, '0')}` : String(d.time));
    return t === targetStr;
  });
  if (exact !== -1) return exact;

  let best = -1;
  for (let i = 0; i < data.length; i++) {
    const t = typeof data[i].time === 'string' ? data[i].time : (data[i].time?.year ? `${data[i].time.year}-${String(data[i].time.month).padStart(2, '0')}-${String(data[i].time.day).padStart(2, '0')}` : String(data[i].time));
    if (t <= targetStr) {
      best = i;
    } else {
      break;
    }
  }
  return best;
}

function formatVolume(vol) {
  if (vol === null || vol === undefined || isNaN(vol)) return '0';
  const num = Number(vol);
  if (num >= 1_000_000_000) {
    return (num / 1_000_000_000).toFixed(2) + 'B';
  }
  if (num >= 1_000_000) {
    return (num / 1_000_000).toFixed(2) + 'M';
  }
  if (num >= 1_000) {
    return (num / 1_000).toFixed(1) + 'K';
  }
  return num.toLocaleString();
}

function drawCanvasRoundRect(ctx, x, y, width, height, radius) {
  if (typeof ctx.roundRect === 'function') {
    ctx.beginPath();
    ctx.roundRect(x, y, width, height, radius);
    return;
  }
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + width - radius, y);
  ctx.quadraticCurveTo(x + width, y, x + width, y + radius);
  ctx.lineTo(x + width, y + height - radius);
  ctx.quadraticCurveTo(x + width, y + height, x + width - radius, y + height);
  ctx.lineTo(x + radius, y + height);
  ctx.quadraticCurveTo(x, y + height, x, y + height - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

function measureTextWidth(text, font = '600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif') {
  if (!text) return 0;
  if (typeof document === 'undefined') return text.length * 7.5;
  if (!measureTextWidth._canvas) {
    measureTextWidth._canvas = document.createElement('canvas');
  }
  const ctx = measureTextWidth._canvas.getContext('2d');
  ctx.font = font;
  return ctx.measureText(text).width;
}

const API_BASE = typeof window !== 'undefined' && window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

function compositeChartScreenshot(rawChartCanvas, {
  symbol,
  setupName: _setupName,
  date,
  bar,
  prevBar,
  companyName: _companyName,
  drawings = [],
  earnings = [],
  showEarnings = true,
  containerWidth = 700,
  containerHeight = 400,
  timeScale = null,
  series = null,
  dataLookup = null,
  showMansfieldYearly = false,
  yearlyBars = [],
}) {
  // Target native balanced resolution (~1100px width) for ultra-compact file size (~50-80KB) while preserving sharp detail
  const maxTargetWidth = 1100;
  const srcWidth = rawChartCanvas.width || 1100;
  const srcHeight = rawChartCanvas.height || 600;
  let outWidth = srcWidth;
  let outHeight = srcHeight;

  if (srcWidth > maxTargetWidth) {
    outWidth = maxTargetWidth;
    outHeight = Math.round(srcHeight * (maxTargetWidth / srcWidth));
  }

  const exportCanvas = document.createElement('canvas');
  exportCanvas.width = outWidth;
  exportCanvas.height = outHeight;
  const ctx = exportCanvas.getContext('2d');
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';

  // 1. Draw raw lightweight-chart canvas scaled cleanly
  ctx.drawImage(rawChartCanvas, 0, 0, outWidth, outHeight);

  // Compute scale based on rendered width vs display container width
  const cWidth = containerWidth > 0 ? containerWidth : (rawChartCanvas.clientWidth || 700);
  const cHeight = containerHeight > 0 ? containerHeight : (rawChartCanvas.clientHeight || 400);
  const scaleX = outWidth / cWidth;
  const scaleY = outHeight / cHeight;
  const scale = outWidth / (cWidth || 700) || 1;
  const padX = 14 * scale;
  const padY = 0;

  // 2. Draw user drawings (straight lines in white color, 1 pixel thin, and text annotations)
  if (drawings && drawings.length > 0 && timeScale && series) {
    for (const item of drawings) {
      if (item.type === 'line' && item.p1 && item.p2) {
        let log1 = item.p1.logical;
        if (typeof log1 !== 'number' && item.p1.time && dataLookup?.timeMap) {
          const tKey = typeof item.p1.time === 'string' ? item.p1.time : (item.p1.time?.year ? `${item.p1.time.year}-${String(item.p1.time.month).padStart(2, '0')}-${String(item.p1.time.day).padStart(2, '0')}` : String(item.p1.time));
          const idx = dataLookup.timeMap.get(tKey);
          if (idx !== undefined) log1 = idx + (item.p1.offsetFromBar || 0);
        }
        let log2 = item.p2.logical;
        if (typeof log2 !== 'number' && item.p2.time && dataLookup?.timeMap) {
          const tKey = typeof item.p2.time === 'string' ? item.p2.time : (item.p2.time?.year ? `${item.p2.time.year}-${String(item.p2.time.month).padStart(2, '0')}-${String(item.p2.time.day).padStart(2, '0')}` : String(item.p2.time));
          const idx = dataLookup.timeMap.get(tKey);
          if (idx !== undefined) log2 = idx + (item.p2.offsetFromBar || 0);
        }

        let x1 = typeof log1 === 'number' ? timeScale.logicalToCoordinate(log1) : null;
        if ((x1 === null || isNaN(x1)) && item.p1.time) x1 = timeScale.timeToCoordinate(item.p1.time);
        const y1 = series.priceToCoordinate(item.p1.price);

        let x2 = typeof log2 === 'number' ? timeScale.logicalToCoordinate(log2) : null;
        if ((x2 === null || isNaN(x2)) && item.p2.time) x2 = timeScale.timeToCoordinate(item.p2.time);
        const y2 = series.priceToCoordinate(item.p2.price);

        if (x1 !== null && y1 !== null && x2 !== null && y2 !== null) {
          ctx.save();
          ctx.beginPath();
          ctx.strokeStyle = '#ffffff';
          // 1 pixel thin straight line
          ctx.lineWidth = 1;
          ctx.lineCap = 'round';
          ctx.moveTo(Math.round(x1 * scaleX) + 0.5, Math.round(y1 * scaleY) + 0.5);
          ctx.lineTo(Math.round(x2 * scaleX) + 0.5, Math.round(y2 * scaleY) + 0.5);
          ctx.stroke();
          ctx.restore();
        }
      } else if (item.type === 'text' && item.p && item.text) {
        let log = item.p.logical;
        if (typeof log !== 'number' && item.p.time && dataLookup?.timeMap) {
          const tKey = typeof item.p.time === 'string' ? item.p.time : (item.p.time?.year ? `${item.p.time.year}-${String(item.p.time.month).padStart(2, '0')}-${String(item.p.time.day).padStart(2, '0')}` : String(item.p.time));
          const idx = dataLookup.timeMap.get(tKey);
          if (idx !== undefined) log = idx + (item.p.offsetFromBar || 0);
        }

        let x = typeof log === 'number' ? timeScale.logicalToCoordinate(log) : null;
        if ((x === null || isNaN(x)) && item.p.time) x = timeScale.timeToCoordinate(item.p.time);
        const y = series.priceToCoordinate(item.p.price);

        if (x !== null && y !== null) {
          ctx.save();
          const fontSize = Math.max(11, Math.round((item.fontSize || 12) * scale));
          ctx.font = `600 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
          const textMetrics = ctx.measureText(item.text);
          const pX = 6 * scale;
          const pY = 3 * scale;
          const badgeW = textMetrics.width + pX * 2;
          const badgeH = fontSize + pY * 2;
          const badgeX = x * scaleX;
          const badgeY = y * scaleY - (fontSize + pY);

          drawCanvasRoundRect(ctx, badgeX, badgeY, badgeW, badgeH, 4 * scale);
          ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
          ctx.fill();

          ctx.fillStyle = '#ffffff';
          ctx.fillText(item.text, badgeX + pX, badgeY + pY + fontSize - 1);
          ctx.restore();
        }
      } else if (item.type === 'avwap' && item.anchorTime) {
        const curData = dataLookup?.data || [];
        const avwapPoints = computeAVWAP(curData, item.anchorTime);
        if (avwapPoints.length >= 2) {
          ctx.save();
          ctx.beginPath();
          ctx.strokeStyle = item.color || '#f59e0b';
          ctx.lineWidth = Math.max(1.5, (item.width || 2) * scale);
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';

          let started = false;
          let lastX = 0;
          let lastY = 0;
          let lastPrice = 0;

          for (const pt of avwapPoints) {
            let log = pt.logical;
            let x = typeof log === 'number' ? timeScale.logicalToCoordinate(log) : null;
            if ((x === null || isNaN(x)) && pt.time) x = timeScale.timeToCoordinate(pt.time);
            const y = series.priceToCoordinate(pt.price);

            if (x !== null && y !== null && !isNaN(x) && !isNaN(y)) {
              const px = Math.round(x * scaleX) + 0.5;
              const py = Math.round(y * scaleY) + 0.5;
              if (!started) {
                ctx.moveTo(px, py);
                started = true;
              } else {
                ctx.lineTo(px, py);
              }
              lastX = px;
              lastY = py;
              lastPrice = pt.price;
            }
          }
          if (started) {
            ctx.stroke();

            // Draw AVWAP tag at end of curve
            if (lastX > 0 && lastY > 0 && lastPrice > 0) {
              const tagText = `VWAP $${lastPrice.toFixed(2)}`;
              const tagFont = Math.max(9, Math.round(10 * scale));
              ctx.font = `700 ${tagFont}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
              const tagMetrics = ctx.measureText(tagText);
              const tagW = tagMetrics.width + 8 * scale;
              const tagH = tagFont + 6 * scale;
              const tagX = Math.min(outWidth - tagW - 4, lastX + 6);
              const tagY = Math.max(4, lastY - tagH / 2);

              drawCanvasRoundRect(ctx, tagX, tagY, tagW, tagH, 3 * scale);
              ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
              ctx.fill();
              ctx.strokeStyle = item.color || '#f59e0b';
              ctx.lineWidth = 1;
              ctx.stroke();

              ctx.fillStyle = item.color || '#f59e0b';
              ctx.fillText(tagText, tagX + 4 * scale, tagY + tagFont + 1);
            }
          }
          ctx.restore();
        }
      }
    }
  }

  // 2.5 Draw Earnings Date [E] icons at bottom of chart
  if (showEarnings && earnings && earnings.length > 0 && timeScale) {
    const badgeRadius = 7.5 * scale;
    const badgeY = outHeight - (28 * scaleY);
    for (const item of earnings) {
      const targetDate = item.date;
      let idx = dataLookup?.timeMap?.get(targetDate);
      if (idx === undefined && dataLookup?.timeframe === 'weekly') {
        idx = dataLookup?.timeMap?.get(getMondayOfWeek(targetDate));
      } else if (idx === undefined && dataLookup?.timeframe === 'monthly') {
        idx = dataLookup?.timeMap?.get(`${targetDate.slice(0, 7)}-01`);
      }
      const curData = dataLookup?.data || [];
      if (item.time_of_day === 'amc' && idx !== undefined && idx + 1 < curData.length) {
        idx = idx + 1;
      }
      if (idx === undefined && curData.length > 0) {
        const firstBar = curData[0];
        const firstDateStr = typeof firstBar?.time === 'string' ? firstBar.time : (firstBar?.time?.year ? `${firstBar.time.year}-${String(firstBar.time.month).padStart(2, '0')}-${String(firstBar.time.day).padStart(2, '0')}` : null);
        if (firstDateStr && targetDate < firstDateStr) continue;
        const found = curData.findIndex((b) => {
          const bDate = typeof b.time === 'string' ? b.time : `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}`;
          return bDate >= targetDate;
        });
        if (found !== -1) idx = found;
      }
      if (typeof idx !== 'number') continue;
      const rawX = timeScale.logicalToCoordinate(idx);
      if (rawX === null || isNaN(rawX)) continue;
      const x = rawX * scaleX;
      if (x < 0 || x > outWidth) continue;

      const isBeat = item.surprise_pct > 0;
      const isMiss = item.surprise_pct < 0;

      // Draw [E] circle badge
      ctx.save();
      ctx.beginPath();
      ctx.arc(x, badgeY, badgeRadius, 0, Math.PI * 2);
      ctx.fillStyle = isBeat ? 'rgba(6, 78, 59, 0.95)' : (isMiss ? 'rgba(127, 29, 29, 0.95)' : 'rgba(13, 148, 136, 0.95)');
      ctx.fill();
      ctx.strokeStyle = isBeat ? '#10b981' : (isMiss ? '#ef4444' : '#14b8a6');
      ctx.lineWidth = 1.5 * scale;
      ctx.stroke();

      // Draw 'E' text
      ctx.font = `800 ${Math.round(9 * scale)}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
      ctx.fillStyle = isBeat ? '#34d399' : (isMiss ? '#fca5a5' : '#2dd4bf');
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('E', x, badgeY);
      ctx.restore();
    }
  }

  // 3. Draw Top-Left OHLC Header Badge
  const open = Number(bar?.open ?? 0);
  const high = Number(bar?.high ?? 0);
  const low = Number(bar?.low ?? 0);
  const close = Number(bar?.close ?? 0);
  const volume = bar?.volume ?? bar?.value ?? 0;
  const prevClose = prevBar ? Number(prevBar.close) : open;
  const change = close - prevClose;
  const changePct = prevClose > 0 ? (change / prevClose) * 100 : 0;
  const isUp = change >= 0;
  const isCandleGreen = close >= open;

  const ohlcColor = isCandleGreen ? '#089981' : '#f23645';
  const changeColor = isUp ? '#089981' : '#f23645';
  const changeSign = isUp ? '+' : '';
  const volFormatted = formatVolume(volume);
  const isW = dataLookup?.timeframe === 'weekly';
  const isM = dataLookup?.timeframe === 'monthly';

  const fontSize = Math.max(11 * scale, 12);
  ctx.font = `600 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;

  const extAtr = (!isM && !isW && bar) ? calculateAtrMultiple50(bar) : null;
  let extColor = '#94a3b8';
  let extBadge = '';
  if (extAtr !== null) {
    if (extAtr >= 10.0) { extColor = '#ef4444'; extBadge = ' 🔥'; }
    else if (extAtr >= 8.5) { extColor = '#f97316'; extBadge = ' ⚠️'; }
    else if (extAtr >= 7.0) { extColor = '#fbbf24'; extBadge = ' ⚠️'; }
    else if (extAtr > 4.0) { extColor = '#eab308'; }
    else if (extAtr >= 0) { extColor = '#10b981'; }
    else { extColor = '#38bdf8'; }
  }

  const bannerTextParts = [
    ...((!isM && !isW) && symbol ? [{ text: `${symbol}`, color: '#f8fafc', bold: true }] : []),
    ...(isM ? [{ text: '[1M]', color: '#fbbf24', bold: true }] : (isW ? [{ text: '[1W]', color: '#c084fc', bold: true }] : [])),
    { text: date ? `(${date})` : '', color: '#94a3b8' },
    { text: ' O', color: '#94a3b8' },
    { text: open.toFixed(2), color: ohlcColor },
    { text: 'H', color: '#94a3b8' },
    { text: high.toFixed(2), color: ohlcColor },
    { text: 'L', color: '#94a3b8' },
    { text: low.toFixed(2), color: ohlcColor },
    { text: 'C', color: '#94a3b8' },
    { text: close.toFixed(2), color: ohlcColor },
    { text: `${changeSign}${change.toFixed(2)} (${changeSign}${changePct.toFixed(2)}%)`, color: changeColor, bold: true },
    { text: 'Vol', color: '#94a3b8' },
    { text: volFormatted, color: '#38bdf8', bold: true },
    ...(extAtr !== null ? [
      { text: '50-ATR', color: '#94a3b8' },
      { text: `${extAtr > 0 ? '+' : ''}${extAtr.toFixed(1)}x${extBadge}`, color: extColor, bold: true },
    ] : []),
  ].filter(p => p.text);

  let bannerWidth = 16 * scale;
  for (const part of bannerTextParts) {
    if (part.bold) ctx.font = `700 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    else ctx.font = `600 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    bannerWidth += ctx.measureText(part.text + ' ').width;
  }

  const bannerHeight = 28 * scale;
  drawCanvasRoundRect(ctx, padX, padY, bannerWidth, bannerHeight, 6 * scale);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.85)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.15)';
  ctx.lineWidth = 1 * scale;
  ctx.stroke();

  let curX = padX + 10 * scale;
  const textY = padY + (bannerHeight / 2) + (fontSize * 0.35);

  for (const part of bannerTextParts) {
    if (part.bold) ctx.font = `700 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    else ctx.font = `600 ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    ctx.fillStyle = part.color;
    ctx.fillText(part.text, curX, textY);
    curX += ctx.measureText(part.text + ' ').width;
  }

  // 4. Draw ultra-compact Mansfield Yearly Bar Chart Thumbnail on Screenshot if enabled
  if (showMansfieldYearly && yearlyBars && yearlyBars.length > 0) {
    const displayBars = yearlyBars.length > 9 ? yearlyBars.slice(-9) : yearlyBars;
    const tWidth = 110 * scale;
    const tHeight = 56 * scale;
    const tX = padX;
    const tY = outHeight - tHeight - (32 * scaleY);

    ctx.save();
    // Card Background
    drawCanvasRoundRect(ctx, tX, tY, tWidth, tHeight, 4 * scale);
    ctx.fillStyle = 'rgba(15, 23, 42, 0.96)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.16)';
    ctx.lineWidth = 1 * scale;
    ctx.stroke();

    // Top text: YEARLY and ATH / Blue Sky
    let ath = -Infinity;
    for (const b of yearlyBars) {
      if (b.high > ath) ath = b.high;
    }
    const currentPriceVal = close;
    const isBlueSky = currentPriceVal >= ath - 0.005;

    ctx.font = `800 ${Math.max(7 * scale, 7.5)}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    ctx.fillStyle = '#38bdf8';
    ctx.fillText('YEARLY', tX + 4 * scale, tY + 8 * scale);

    if (isBlueSky) {
      ctx.fillStyle = '#34d399';
      ctx.textAlign = 'right';
      ctx.fillText('★ BLUE SKY', tX + tWidth - 4 * scale, tY + 8 * scale);
    } else {
      const distPct = ath > 0 ? ((currentPriceVal - ath) / ath) * 100 : 0;
      ctx.fillStyle = '#fbbf24';
      ctx.textAlign = 'right';
      ctx.fillText(`ATH $${Math.round(ath)} (${distPct.toFixed(0)}%)`, tX + tWidth - 4 * scale, tY + 8 * scale);
    }
    ctx.textAlign = 'left';

    // Mini Chart Plot Area
    const plotX = tX + 4 * scale;
    const plotY = tY + 11 * scale;
    const plotW = tWidth - 26 * scale;
    const plotH = tHeight - 19 * scale;

    let minP = currentPriceVal;
    let maxP = currentPriceVal;
    for (const b of displayBars) {
      if (b.low < minP) minP = b.low;
      if (b.high > maxP) maxP = b.high;
    }
    const range = (maxP - minP) || 1;
    const bMin = Math.max(0, minP - range * 0.06);
    const bMax = maxP + range * 0.06;
    const effRange = bMax - bMin || 1;

    const getYCoord = (p) => plotY + plotH - ((p - bMin) / effRange) * plotH;
    const activeY = getYCoord(currentPriceVal);

    // Current price dashed line
    ctx.beginPath();
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 0.9 * scale;
    ctx.setLineDash([2 * scale, 2 * scale]);
    ctx.moveTo(plotX, activeY);
    ctx.lineTo(plotX + plotW, activeY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Yearly OHLC Bars
    const slotWidth = plotW / Math.max(1, displayBars.length);
    const tickLen = Math.max(1.8 * scale, slotWidth * 0.32);

    for (let i = 0; i < displayBars.length; i++) {
      const b = displayBars[i];
      const bx = plotX + i * slotWidth + slotWidth / 2;
      const yH = getYCoord(b.high);
      const yL = getYCoord(b.low);
      const yO = getYCoord(b.open);
      const yC = getYCoord(b.close);

      const isUpYear = b.close >= b.open;
      const bColor = isUpYear ? '#089981' : '#f23645';
      ctx.strokeStyle = bColor;
      ctx.lineWidth = 1 * scale;

      // Stem (Low to High)
      ctx.beginPath();
      ctx.moveTo(bx, yH);
      ctx.lineTo(bx, yL);
      ctx.stroke();

      // Open tick (left)
      ctx.beginPath();
      ctx.moveTo(bx - tickLen, yO);
      ctx.lineTo(bx, yO);
      ctx.stroke();

      // Close tick (right)
      ctx.beginPath();
      ctx.moveTo(bx, yC);
      ctx.lineTo(bx + tickLen, yC);
      ctx.stroke();

      // Overhead highlight if peaks above active breakout price
      if (b.high > currentPriceVal) {
        ctx.strokeStyle = '#f87171';
        ctx.lineWidth = 1.3 * scale;
        ctx.beginPath();
        ctx.moveTo(bx, yH);
        ctx.lineTo(bx, Math.min(activeY, yL));
        ctx.stroke();
      }

      // Year text label
      ctx.font = `600 ${Math.max(6 * scale, 6.5)}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
      ctx.fillStyle = b.high > currentPriceVal ? '#fca5a5' : 'rgba(255, 255, 255, 0.5)';
      ctx.textAlign = 'center';
      ctx.fillText(`'${String(b.year).slice(2)}`, bx, tY + tHeight - 2 * scale);
    }
    ctx.textAlign = 'left';

    // Price tag on right
    drawCanvasRoundRect(ctx, plotX + plotW + 2 * scale, Math.max(plotY, activeY - 5 * scale), 19 * scale, 10 * scale, 2 * scale);
    ctx.fillStyle = '#0284c7';
    ctx.fill();
    ctx.font = `700 ${Math.max(6 * scale, 6.5)}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`;
    ctx.fillStyle = '#ffffff';
    ctx.fillText(`$${Math.round(currentPriceVal)}`, plotX + plotW + 3 * scale, Math.max(plotY, activeY - 5 * scale) + 7.5 * scale);

    ctx.restore();
  }

  return exportCanvas;
}



const CandlestickChart = forwardRef(function CandlestickChart({
  data,
  height = 280,
  asOfDate = null,
  asOfPositionRatio = null, // Optional ratio (e.g. 2/3) to position the asOfDate bar across chart width
  defaultVisibleBars = null, // Optional fixed initial visible bar count (overrides responsive bar count)
  symbol = null,
  setupName = null,
  companyName = null,
  showScreenshotButton = false,
  onScreenshotSaved = null,
  earnings = null,
  showPriceLine = true,
  timeframe = null, // 'daily' | 'weekly' | 'monthly' | null (controlled or uncontrolled)
  onTimeframeChange = null,
  tradeExecutions = null,
  tradePriceLines = null,
  hideTools = false,
  showVolumeProfile: showVolumeProfileProp = null, // boolean | null (controls Volume by Price bars)
  showSmartVolume: showSmartVolumeProp = null, // boolean | null (controls TradingView 5-color volume & Pocket Pivots)
  showYearlyThumbnail: showYearlyThumbnailProp = null, // boolean | null (controls Mansfield Yearly Thumbnail)
  showRsLine: showRsLineProp = null, // boolean | null (controls Relative Strength line)
  showAtrDots: showAtrDotsProp = null, // boolean | null (controls 50-SMA ATR climax extension dots)
  showEarnings: showEarningsProp = null, // boolean | null (controls Earnings icons)
  showSymbol: showSymbolProp = null, // boolean | null (controls symbol visibility in legend)
  drawings: externalDrawings = null, // Optional external drawings array
  onDrawingsChange = null, // Optional callback when drawings are created/modified/deleted
  hideTimeScale = false, // Optional: hide bottom time axis (e.g. for SPY top overlay panel)
  isCompact = false, // Optional: compact vertical margins & date in legend
  isSyncedFollower = false, // Optional: let primary chart drive initial visible range
  onVisibleLogicalRangeChange = null, // Optional callback (range, dataLookup) => void
  onCrosshairMove = null, // Optional callback (param, dataLookup) => void
}, ref) {
  const rootContainerRef = useRef(null);
  const chartContainerRef = useRef();
  const chartRef = useRef(null);
  const seriesRef = useRef(null);
  const markersPluginRef = useRef(null);
  const volumeMarkersPluginRef = useRef(null);
  const verticalLineRef = useRef(null);
  const volumeProfilePrimitiveRef = useRef(null);
  const climaxDotsPrimitiveRef = useRef(null);
  const legendRef = useRef(null);
  const showSymbolRef = useRef(showSymbolProp);
  showSymbolRef.current = showSymbolProp;
  const isCompactRef = useRef(isCompact);
  isCompactRef.current = isCompact;
  const isSyncedFollowerRef = useRef(isSyncedFollower);
  isSyncedFollowerRef.current = isSyncedFollower;
  const onVisibleLogicalRangeChangeRef = useRef(onVisibleLogicalRangeChange);
  onVisibleLogicalRangeChangeRef.current = onVisibleLogicalRangeChange;
  const onCrosshairMoveRef = useRef(onCrosshairMove);
  onCrosshairMoveRef.current = onCrosshairMove;
  const prevWidthRef = useRef(0);
  const dataLookupRef = useRef({ timeMap: new Map(), data: [], defaultBar: null, defaultPrevBar: null, symbol: null, timeframe: 'daily' });
  const tradePriceLinesRef = useRef([]);
  const lastCancelTimestampRef = useRef(0);
  const asOfIdxRef = useRef(-1);
  const asOfPositionRatioRef = useRef(asOfPositionRatio);
  asOfPositionRatioRef.current = asOfPositionRatio;
  const defaultVisibleBarsRef = useRef(defaultVisibleBars);
  defaultVisibleBarsRef.current = defaultVisibleBars;
  const isUserPannedRef = useRef(false);
  const userPanCheckTimeoutRef = useRef(null);
  const prevSymbolRef = useRef(null);
  const prevDataRef = useRef(null);
  const prevTimeframeRef = useRef('daily');

  // Timeframe state: 'daily' vs 'weekly' vs 'monthly'
  const [chartTimeframe, setChartTimeframe] = useState(() => {
    if (timeframe) return timeframe;
    try {
      return localStorage.getItem('pt_chart_timeframe') || 'daily';
    } catch {
      return 'daily';
    }
  });

  const chartTimeframeRef = useRef(chartTimeframe);
  chartTimeframeRef.current = chartTimeframe;

  useEffect(() => {
    if (timeframe && (timeframe === 'daily' || timeframe === 'weekly' || timeframe === 'monthly')) {
      setChartTimeframe(timeframe);
    }
  }, [timeframe]);

  const handleTimeframeChange = (newTf) => {
    if (newTf !== 'daily' && newTf !== 'weekly' && newTf !== 'monthly') return;
    if (timeframe && !onTimeframeChange) return;
    setChartTimeframe(newTf);
    try {
      localStorage.setItem('pt_chart_timeframe', newTf);
    } catch {}
    if (onTimeframeChange) {
      onTimeframeChange(newTf);
    }
  };

  const handleTimeframeChangeRef = useRef(handleTimeframeChange);
  handleTimeframeChangeRef.current = handleTimeframeChange;

  const isWeekly = chartTimeframe === 'weekly';
  const isMonthly = chartTimeframe === 'monthly';

  // Compute active chart data: aggregated weekly bars in weekly mode, aggregated monthly bars in monthly mode, or original daily bars in daily mode,
  // enriched with normalized RS [-1.0, +1.0] for easy relative strength evaluation.
  const chartData = React.useMemo(() => {
    if (!data || data.length === 0) return [];
    let baseBars = data;
    if (isMonthly) {
      baseBars = aggregateDailyBarsToMonthly(data);
    } else if (isWeekly) {
      baseBars = aggregateDailyBarsToWeekly(data);
    }
    return attachNormalizedRs(baseBars);
  }, [data, isWeekly, isMonthly]);

  const [savingScreenshot, setSavingScreenshot] = useState(false);
  const [screenshotSuccess, setScreenshotSuccess] = useState(false);
  const [toastMessage, setToastMessage] = useState(null);

  // Volume Profile (Volume by Price) visibility state
  const [internalShowVolumeProfile, setInternalShowVolumeProfile] = useState(true);
  const showVolumeProfile = typeof showVolumeProfileProp === 'boolean' ? showVolumeProfileProp : internalShowVolumeProfile;

  // Smart Volume (TradingView 5-color volume with Pocket Pivots & VDU) visibility state
  const [internalShowSmartVolume, setInternalShowSmartVolume] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_chart_smart_volume');
      return saved !== null ? saved === 'true' : true;
    } catch {
      return true;
    }
  });
  const showSmartVolume = typeof showSmartVolumeProp === 'boolean' ? showSmartVolumeProp : internalShowSmartVolume;
  const showSmartVolumeRef = useRef(showSmartVolume);
  showSmartVolumeRef.current = showSmartVolume;

  const toggleSmartVolume = () => {
    const next = !showSmartVolume;
    setInternalShowSmartVolume(next);
    try {
      localStorage.setItem('pt_chart_smart_volume', String(next));
    } catch {}
  };

  // Synchronize VolumeProfilePrimitive and POC price line whenever chartData or visibility changes
  useEffect(() => {
    if (volumeProfilePrimitiveRef.current) {
      volumeProfilePrimitiveRef.current.update(chartData || [], showVolumeProfile);
    }
  }, [chartData, showVolumeProfile]);


  // TradingView-style Earnings Date Markers State
  const [fetchedEarnings, setFetchedEarnings] = useState([]);
  const [showEarnings, setShowEarnings] = useState(true);
  const [hoveredEarnings, setHoveredEarnings] = useState(null); // { record, x, y }

  // Monthly timeframe hides earnings markers by default to maintain clean macro view
  const effectiveShowEarnings = showEarningsProp !== null
    ? showEarningsProp
    : (chartTimeframe === 'monthly' ? false : showEarnings);

  const fetchedEarningsRef = useRef(fetchedEarnings);
  fetchedEarningsRef.current = fetchedEarnings;

  const showEarningsRef = useRef(effectiveShowEarnings);
  showEarningsRef.current = effectiveShowEarnings;

  // Price Scale Mode: Logarithmic (PriceScaleMode.Logarithmic = 1, default) vs Arithmetic / Linear (PriceScaleMode.Normal = 0)
  const [isLogScale, setIsLogScale] = useState(() => {
    try {
      // Clear legacy key that may have cached 'linear' in localStorage
      localStorage.removeItem('pt_chart_scale_mode');
      const saved = localStorage.getItem('pt_chart_scale_mode_v2');
      if (saved !== null) {
        return saved === 'log';
      }
    } catch {}
    return true; // Always default to Logarithmic price scale
  });

  const toggleScaleMode = () => {
    setIsLogScale((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('pt_chart_scale_mode_v2', next ? 'log' : 'linear');
      } catch {}
      if (chartRef.current) {
        chartRef.current.priceScale('right').applyOptions({
          mode: next ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
        });
        setRangeUpdateTick((t) => t + 1);
      }
      return next;
    });
  };

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.priceScale('right').applyOptions({
        mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      });
      setRangeUpdateTick((t) => t + 1);
    }
  }, [isLogScale]);

  // Stan Weinstein Mansfield Yearly Bar Chart State
  const [internalShowMansfieldYearly, setInternalShowMansfieldYearly] = useState(() => {
    try {
      return localStorage.getItem('pt_show_mansfield_thumbnail') !== 'false';
    } catch {
      return true;
    }
  });
  const showMansfieldYearly = typeof showYearlyThumbnailProp === 'boolean' ? showYearlyThumbnailProp : internalShowMansfieldYearly;

  const toggleMansfieldYearly = () => {
    setInternalShowMansfieldYearly((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('pt_show_mansfield_thumbnail', String(next));
      } catch {}
      return next;
    });
  };

  const toggleMansfieldYearlyRef = useRef(toggleMansfieldYearly);
  toggleMansfieldYearlyRef.current = toggleMansfieldYearly;
  const showMansfieldYearlyRef = useRef(showMansfieldYearly);
  showMansfieldYearlyRef.current = showMansfieldYearly;

  // Relative Strength (RS) Line & Blue Dot Toggle State
  const [internalShowRsLine, setInternalShowRsLine] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_chart_show_rs_line');
      return saved !== null ? saved === 'true' : true;
    } catch {
      return true;
    }
  });

  const [weeklyMonthlyRsOverride, setWeeklyMonthlyRsOverride] = useState(false);

  const showRsLine = typeof showRsLineProp === 'boolean'
    ? showRsLineProp
    : ((isWeekly || isMonthly) ? weeklyMonthlyRsOverride : internalShowRsLine);

  const showRsLineRef = useRef(showRsLine);
  showRsLineRef.current = showRsLine;
  const rsPriceLinesRef = useRef([]);
  const syncRsPriceLinesRef = useRef(null);

  // Collapsed toolbar: show extra buttons (measure, earnings, RS, VP, yearly, scale)
  const [showToolbarMore, setShowToolbarMore] = useState(false);

  const toggleRsLine = () => {
    if (isWeekly || isMonthly) {
      setWeeklyMonthlyRsOverride((prev) => !prev);
    } else {
      setInternalShowRsLine((prev) => {
        const next = !prev;
        try {
          localStorage.setItem('pt_chart_show_rs_line', String(next));
        } catch {}
        return next;
      });
    }
  };

  // 50-SMA ATR Climax Extension Dots Toggle State (TradingView jfsrev/Fred6724 Parity)
  const [internalShowAtrDots, setInternalShowAtrDots] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_chart_show_atr_dots');
      return saved !== null ? saved === 'true' : true;
    } catch {
      return true;
    }
  });

  const showAtrDots = typeof showAtrDotsProp === 'boolean'
    ? showAtrDotsProp
    : internalShowAtrDots;

  const showAtrDotsRef = useRef(showAtrDots);
  showAtrDotsRef.current = showAtrDots;

  const toggleAtrDots = () => {
    setInternalShowAtrDots((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('pt_chart_show_atr_dots', String(next));
      } catch {}
      return next;
    });
  };


  // Fetch earnings data for symbol if not explicitly provided
  useEffect(() => {
    if (earnings && Array.isArray(earnings)) {
      setFetchedEarnings(earnings);
      return;
    }
    if (!symbol) {
      setFetchedEarnings([]);
      return;
    }
    const sym = symbol.toUpperCase();
    if (earningsCache.has(sym)) {
      setFetchedEarnings(earningsCache.get(sym));
      return;
    }
    let cancelled = false;
    fetch(`${API_BASE}/api/stocks/${sym}/earnings`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (!cancelled && Array.isArray(data)) {
          earningsCache.set(sym, data);
          setFetchedEarnings(data);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [symbol, earnings]);

  // TradingView-style Measurement Tool ("Ruler") State
  const [measureState, setMeasureState] = useState(null);
  const [isShiftDown, setIsShiftDown] = useState(false);
  const [isMeasureModeActive, setIsMeasureModeActive] = useState(false);
  const [, setRangeUpdateTick] = useState(0);
  const measureStateRef = useRef(null);
  measureStateRef.current = measureState;

  // Interactive Drawing Tools (Straight Line in white 1px, Text) State
  const [drawingsBySymbol, setDrawingsBySymbol] = useState({});
  const [activeTool, setActiveTool] = useState('none'); // 'none' | 'line' | 'text' | 'measure'
  const [lineDraft, setLineDraft] = useState(null); // { start: pt, current: pt, isDragging: boolean }
  const [textInputState, setTextInputState] = useState(null); // { x, y, logical, price, time, offsetFromBar, value, isEditingId }
  const [selectedDrawingId, setSelectedDrawingId] = useState(null);
  const [dragState, setDragState] = useState(null); // { drawingId, handle, startPt, original, isModified }

  const drawingsBySymbolRef = useRef(drawingsBySymbol);
  drawingsBySymbolRef.current = drawingsBySymbol;

  const activeToolRef = useRef(activeTool);
  activeToolRef.current = activeTool;

  const lineDraftRef = useRef(lineDraft);
  lineDraftRef.current = lineDraft;

  const textInputStateRef = useRef(textInputState);
  textInputStateRef.current = textInputState;

  const selectedDrawingIdRef = useRef(selectedDrawingId);
  selectedDrawingIdRef.current = selectedDrawingId;

  const dragStateRef = useRef(dragState);
  dragStateRef.current = dragState;

  const handleDragMoveRef = useRef(null);

  const curSymbolKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
  const currentDrawings = drawingsBySymbol[curSymbolKey] || [];

  // Debounced Universal Drawing Persistence
  const pendingSaveRef = useRef({ symbol: null, drawings: null });
  const saveTimerRef = useRef(null);

  const flushSaveDrawings = useCallback(() => {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const { symbol: symToSave, drawings: drawingsToSave } = pendingSaveRef.current;
    if (symToSave && symToSave !== 'DEFAULT' && Array.isArray(drawingsToSave)) {
      pendingSaveRef.current = { symbol: null, drawings: null };
      fetch(`${API_BASE}/api/stocks/${encodeURIComponent(symToSave)}/drawings`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ drawings: drawingsToSave }),
      }).catch((err) => {
        console.warn(`Failed to persist drawings for ${symToSave}:`, err);
      });
    }
  }, []);

  const scheduleSaveDrawings = useCallback((sym, drawingsList) => {
    if (!sym || sym === 'DEFAULT') return;
    const cleanSym = sym.toUpperCase().trim();
    chartDrawingsCache.set(cleanSym, drawingsList);
    pendingSaveRef.current = { symbol: cleanSym, drawings: drawingsList };
    if (onDrawingsChange) {
      try {
        onDrawingsChange(drawingsList);
      } catch (e) {
        console.error('Error in onDrawingsChange callback:', e);
      }
    }
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
    }
    saveTimerRef.current = setTimeout(() => {
      flushSaveDrawings();
    }, 400);
  }, [flushSaveDrawings, onDrawingsChange]);

  // Flush pending save on unmount or before symbol changes
  useEffect(() => {
    return () => {
      flushSaveDrawings();
    };
  }, [flushSaveDrawings, curSymbolKey]);

  // Window beforeunload listener ensures pending save is flushed on page reload / navigation
  useEffect(() => {
    const handleBeforeUnload = () => {
      flushSaveDrawings();
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
    };
  }, [flushSaveDrawings]);

  // Universal load drawings from memory cache or backend API when symbol changes
  useEffect(() => {
    if (!symbol) return;
    const sym = symbol.toUpperCase().trim();

    if (externalDrawings !== null) {
      setDrawingsBySymbol((prev) => ({
        ...prev,
        [sym]: externalDrawings,
      }));
      chartDrawingsCache.set(sym, externalDrawings);
      return;
    }

    if (chartDrawingsCache.has(sym)) {
      const cached = chartDrawingsCache.get(sym);
      setDrawingsBySymbol((prev) => ({
        ...prev,
        [sym]: cached,
      }));
      return;
    }

    let cancelled = false;
    fetch(`${API_BASE}/api/stocks/${encodeURIComponent(sym)}/drawings`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (!cancelled && Array.isArray(data)) {
          chartDrawingsCache.set(sym, data);
          setDrawingsBySymbol((prev) => ({
            ...prev,
            [sym]: data,
          }));
        }
      })
      .catch((err) => {
        console.warn(`Failed to fetch drawings for ${sym}:`, err);
      });

    return () => {
      cancelled = true;
    };
  }, [symbol, externalDrawings]);

  const handleDeleteSelectedDrawing = () => {
    const idToDelete = selectedDrawingIdRef.current;
    if (!idToDelete) return;
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    setDrawingsBySymbol((prev) => {
      const list = prev[curKey] || [];
      const nextList = list.filter((d) => d.id !== idToDelete);
      scheduleSaveDrawings(curKey, nextList);
      return {
        ...prev,
        [curKey]: nextList,
      };
    });
    setSelectedDrawingId(null);
  };

  const handleUndo = () => {
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    setDrawingsBySymbol((prev) => {
      const list = prev[curKey] || [];
      if (list.length === 0) return prev;
      const nextList = list.slice(0, -1);
      scheduleSaveDrawings(curKey, nextList);
      return {
        ...prev,
        [curKey]: nextList,
      };
    });
    setSelectedDrawingId(null);
  };

  const handleDeleteSelectedDrawingRef = useRef(handleDeleteSelectedDrawing);
  handleDeleteSelectedDrawingRef.current = handleDeleteSelectedDrawing;

  const handleUndoRef = useRef(handleUndo);
  handleUndoRef.current = handleUndo;

  const handleClearAllDrawings = () => {
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    scheduleSaveDrawings(curKey, []);
    setDrawingsBySymbol((prev) => ({
      ...prev,
      [curKey]: [],
    }));
    setSelectedDrawingId(null);
    setLineDraft(null);
    setTextInputState(null);
  };

  const shiftPoint = (origPt, dLog, dPrice) => {
    if (!origPt) return origPt;
    const newLogical = (typeof origPt.logical === 'number' ? origPt.logical : 0) + dLog;
    const newPrice = origPt.price + dPrice;

    const curData = dataLookupRef.current?.data || [];
    let newTime = origPt.time;
    let newOffset = origPt.offsetFromBar || 0;
    if (curData.length > 0) {
      const clampedIdx = Math.max(0, Math.min(curData.length - 1, Math.round(newLogical)));
      if (curData[clampedIdx]?.time) {
        newTime = curData[clampedIdx].time;
        newOffset = newLogical - clampedIdx;
      }
    }

    return {
      ...origPt,
      logical: newLogical,
      price: newPrice,
      time: newTime,
      offsetFromBar: newOffset,
    };
  };

  const projectDrawingPoint = (p) => {
    if (!chartRef.current || !seriesRef.current?.candlestickSeries || !p) return null;
    const timeScale = chartRef.current.timeScale();
    const series = seriesRef.current.candlestickSeries;

    let logical = p.logical;
    if (typeof logical !== 'number' && p.time && dataLookupRef.current?.timeMap) {
      const tKey = typeof p.time === 'string' ? p.time : (p.time?.year ? `${p.time.year}-${String(p.time.month).padStart(2, '0')}-${String(p.time.day).padStart(2, '0')}` : String(p.time));
      let idx = dataLookupRef.current.timeMap.get(tKey);
      if (idx === undefined && isWeekly) {
        idx = dataLookupRef.current.timeMap.get(getMondayOfWeek(tKey));
      } else if (idx === undefined && isMonthly) {
        idx = dataLookupRef.current.timeMap.get(`${tKey.slice(0, 7)}-01`);
      }
      if (idx !== undefined) {
        logical = idx + (typeof p.offsetFromBar === 'number' ? p.offsetFromBar : 0);
      }
    }

    let x = null;
    if (typeof logical === 'number') {
      x = timeScale.logicalToCoordinate(logical);
    }
    if ((x === null || isNaN(x)) && p.time) {
      x = timeScale.timeToCoordinate(p.time);
    }

    const y = series.priceToCoordinate(p.price);
    if (x === null || y === null || isNaN(x) || isNaN(y)) return null;
    return { x, y };
  };

  const getEarningsBarCoordinate = (item) => {
    if (!chartRef.current || !dataLookupRef.current?.timeMap || !item?.date) return null;
    const timeScale = chartRef.current.timeScale();
    const curData = dataLookupRef.current.data || [];
    if (curData.length === 0) return null;
    const timeMap = dataLookupRef.current.timeMap;

    const targetDate = item.date;

    // If earnings occurred before the earliest bar in data, do not display
    const firstBar = curData[0];
    const firstDateStr = typeof firstBar?.time === 'string' ? firstBar.time : (firstBar?.time?.year ? `${firstBar.time.year}-${String(firstBar.time.month).padStart(2, '0')}-${String(firstBar.time.day).padStart(2, '0')}` : null);
    if (firstDateStr && targetDate < firstDateStr) return null;

    let idx = timeMap.get(targetDate);
    if (idx === undefined && isWeekly) {
      idx = timeMap.get(getMondayOfWeek(targetDate));
    } else if (idx === undefined && isMonthly) {
      idx = timeMap.get(`${targetDate.slice(0, 7)}-01`);
    }

    // If report was After Market Close (amc), the market reaction occurred on the next trading session
    if (item.time_of_day === 'amc') {
      if (idx !== undefined && idx + 1 < curData.length) {
        idx = idx + 1;
      } else if (idx === undefined) {
        const found = curData.findIndex((b) => {
          const bDate = typeof b.time === 'string' ? b.time : `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}`;
          return bDate > targetDate;
        });
        if (found !== -1) idx = found;
      }
    }

    // If still not found (e.g. weekend or holiday report), find next available trading bar
    if (idx === undefined) {
      const found = curData.findIndex((b) => {
        const bDate = typeof b.time === 'string' ? b.time : `${b.time.year}-${String(b.time.month).padStart(2, '0')}-${String(b.time.day).padStart(2, '0')}`;
        return bDate >= targetDate;
      });
      if (found !== -1) idx = found;
    }

    if (idx === undefined) {
      // Future earnings date estimation beyond current bars
      const lastBar = curData[curData.length - 1];
      if (lastBar) {
        const lastDateStr = typeof lastBar.time === 'string' ? lastBar.time : `${lastBar.time.year}-${String(lastBar.time.month).padStart(2, '0')}-${String(lastBar.time.day).padStart(2, '0')}`;
        if (targetDate > lastDateStr) {
          const diffDays = Math.round((new Date(targetDate) - new Date(lastDateStr)) / (1000 * 60 * 60 * 24));
          const estBars = Math.max(1, Math.round(diffDays * (5 / 7)));
          idx = (curData.length - 1) + estBars;
        }
      }
    }

    if (typeof idx !== 'number') return null;
    const x = timeScale.logicalToCoordinate(idx);
    if (x === null || isNaN(x)) return null;

    return { x, idx };
  };

  const commitLine = (p1, p2) => {
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    const newLine = {
      id: `line_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      type: 'line',
      p1: {
        logical: p1.logical,
        price: p1.price,
        time: p1.time,
        offsetFromBar: p1.offsetFromBar || 0,
      },
      p2: {
        logical: p2.logical,
        price: p2.price,
        time: p2.time,
        offsetFromBar: p2.offsetFromBar || 0,
      },
      color: '#ffffff',
      width: 1,
    };
    setDrawingsBySymbol((prev) => {
      const list = prev[curKey] || [];
      const nextList = [...list, newLine];
      scheduleSaveDrawings(curKey, nextList);
      return { ...prev, [curKey]: nextList };
    });
    setSelectedDrawingId(newLine.id);
  };

  const handleCommitText = () => {
    const currentState = textInputStateRef.current;
    if (!currentState) return;
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    const val = (currentState.value || '').trim();

    if (currentState.isEditingId) {
      if (val) {
        setDrawingsBySymbol((prev) => {
          const list = prev[curKey] || [];
          const nextList = list.map((d) => (d.id === currentState.isEditingId ? { ...d, text: val } : d));
          scheduleSaveDrawings(curKey, nextList);
          return {
            ...prev,
            [curKey]: nextList,
          };
        });
      } else {
        setDrawingsBySymbol((prev) => {
          const list = prev[curKey] || [];
          const nextList = list.filter((d) => d.id !== currentState.isEditingId);
          scheduleSaveDrawings(curKey, nextList);
          return {
            ...prev,
            [curKey]: nextList,
          };
        });
      }
    } else if (val) {
      const newText = {
        id: `text_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        type: 'text',
        p: {
          logical: currentState.logical,
          price: currentState.price,
          time: currentState.time,
          offsetFromBar: currentState.offsetFromBar || 0,
        },
        text: val,
        color: '#ffffff',
        fontSize: 12,
      };
      setDrawingsBySymbol((prev) => {
        const list = prev[curKey] || [];
        const nextList = [...list, newText];
        scheduleSaveDrawings(curKey, nextList);
        return { ...prev, [curKey]: nextList };
      });
      setSelectedDrawingId(newText.id);
    }

    setTextInputState(null);
    setActiveTool('none');
  };

  // Global Shift, Escape, Delete, Undo key listeners
  useEffect(() => {
    if (hideTools) return;
    const handleKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') {
        if (e.key === 'Escape') {
          setTextInputState(null);
          setActiveTool('none');
        }
        return;
      }

      if (e.key === 'Shift') {
        setIsShiftDown(true);
      }
      if (e.key === 'Escape') {
        setMeasureState(null);
        setIsMeasureModeActive(false);
        setLineDraft(null);
        setTextInputState(null);
        setSelectedDrawingId(null);
        setActiveTool('none');
      }
      if (e.key === 'Delete' || e.key === 'Backspace') {
        if (selectedDrawingIdRef.current && handleDeleteSelectedDrawingRef.current) {
          e.preventDefault();
          e.stopImmediatePropagation();
          handleDeleteSelectedDrawingRef.current();
          return;
        }
      }
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
        e.preventDefault();
        if (handleUndoRef.current) {
          handleUndoRef.current();
        }
      }

      if (!e.ctrlKey && !e.metaKey && !e.altKey) {
        if (e.key === 'y' || e.key === 'Y') {
          toggleMansfieldYearlyRef.current?.();
        }
      }
    };

    const handleKeyUp = (e) => {
      if (e.key === 'Shift') {
        setIsShiftDown(false);
      }
    };

    window.addEventListener('keydown', handleKeyDown, { capture: true });
    window.addEventListener('keyup', handleKeyUp, { capture: true });
    return () => {
      window.removeEventListener('keydown', handleKeyDown, { capture: true });
      window.removeEventListener('keyup', handleKeyUp, { capture: true });
    };
  }, []);

  // Window listeners for smooth dragging of drawings anywhere on screen
  useEffect(() => {
    if (!dragState) return;

    const onWindowMouseMove = (e) => {
      handleDragMoveRef.current?.(e);
    };

    const onWindowMouseUp = () => {
      if (dragStateRef.current?.isModified) {
        const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
        const curDrawings = drawingsBySymbolRef.current[curKey] || [];
        scheduleSaveDrawings(curKey, curDrawings);
      }
      setDragState(null);
    };

    window.addEventListener('mousemove', onWindowMouseMove);
    window.addEventListener('mouseup', onWindowMouseUp);

    return () => {
      window.removeEventListener('mousemove', onWindowMouseMove);
      window.removeEventListener('mouseup', onWindowMouseUp);
    };
  }, [dragState, scheduleSaveDrawings, symbol]);

  // Suppress browser context menu unconditionally when cancelling drawing/measurement via right-click
  useEffect(() => {
    const container = rootContainerRef.current;
    if (!container) return;

    const handleRootContextMenu = (e) => {
      if (
        measureStateRef.current ||
        isMeasureModeActive ||
        activeToolRef.current !== 'none' ||
        lineDraftRef.current ||
        textInputStateRef.current ||
        selectedDrawingIdRef.current ||
        (Date.now() - lastCancelTimestampRef.current < 1000)
      ) {
        e.preventDefault();
        e.stopPropagation();
        setMeasureState(null);
        setIsMeasureModeActive(false);
        setLineDraft(null);
        setTextInputState(null);
        setSelectedDrawingId(null);
        setActiveTool('none');
      }
    };

    container.addEventListener('contextmenu', handleRootContextMenu, { capture: true });
    return () => {
      container.removeEventListener('contextmenu', handleRootContextMenu, { capture: true });
    };
  }, [isMeasureModeActive]);

  const renderLegend = (bar, prevBar, symbolStr) => {
    if (!legendRef.current) return;
    if (!bar) {
      legendRef.current.innerHTML = '';
      legendRef.current.style.display = 'none';
      return;
    }

    legendRef.current.style.display = 'block';

    const open = Number(bar.open ?? 0);
    const high = Number(bar.high ?? 0);
    const low = Number(bar.low ?? 0);
    const close = Number(bar.close ?? 0);
    const volume = bar.volume ?? bar.value ?? 0;

    const prevClose = prevBar ? Number(prevBar.close) : open;
    const change = close - prevClose;
    const changePct = prevClose > 0 ? (change / prevClose) * 100 : 0;
    const isUp = change >= 0;
    const isCandleGreen = close >= open;

    const ohlcColor = isCandleGreen ? '#089981' : '#f23645';
    const changeColor = isUp ? '#089981' : '#f23645';
    const changeSign = isUp ? '+' : '';
    const volFormatted = formatVolume(volume);
    const hasNormRs = bar.normalized_rs !== undefined && bar.normalized_rs !== null;
    const hasRs = hasNormRs || (bar.rs_line !== undefined && bar.rs_line !== null);
    const isW = chartTimeframeRef.current === 'weekly';
    const isM = chartTimeframeRef.current === 'monthly';
    const shouldShowSymbol = showSymbolRef.current !== null
      ? Boolean(showSymbolRef.current)
      : (!isM && !isW);

    const extAtr = (!isM && !isW) ? calculateAtrMultiple50(bar) : null;
    let extColor = '#94a3b8';
    let extBadge = '';
    if (extAtr !== null) {
      if (extAtr >= 10.0) {
        extColor = '#ef4444';
        extBadge = ' 🔥';
      } else if (extAtr >= 8.5) {
        extColor = '#f97316';
        extBadge = ' ⚠️';
      } else if (extAtr >= 7.0) {
        extColor = '#fbbf24';
        extBadge = ' ⚠️';
      } else if (extAtr > 4.0) {
        extColor = '#eab308';
      } else if (extAtr >= 0) {
        extColor = '#10b981';
      } else {
        extColor = '#38bdf8';
      }
    }

    const dateLabel = isCompactRef.current && bar.time
      ? (typeof bar.time === 'string' ? bar.time : (bar.time?.year ? `${bar.time.year}-${String(bar.time.month).padStart(2, '0')}-${String(bar.time.day).padStart(2, '0')}` : ''))
      : '';

    legendRef.current.innerHTML = `
      <div style="display: flex; align-items: center; gap: ${isM || isW || isCompactRef.current ? '6px 8px' : '8px 10px'}; flex-wrap: ${isM || isW || isCompactRef.current ? 'nowrap' : 'wrap'}; white-space: nowrap; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; font-size: ${isM || isW || isCompactRef.current ? '11px' : '12px'}; font-variant-numeric: tabular-nums; line-height: 1.2;">
        ${shouldShowSymbol && symbolStr ? `<span style="font-weight: 700; color: #f8fafc; margin-right: 2px;">${symbolStr}</span>` : ''}
        ${isM ? `<span style="background: rgba(245, 158, 11, 0.22); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.4); padding: 0 5px; border-radius: 4px; font-size: 10px; font-weight: 800; letter-spacing: 0.5px;">1M</span>` : ''}
        ${isW ? `<span style="background: rgba(168, 85, 247, 0.22); color: #c084fc; border: 1px solid rgba(168, 85, 247, 0.4); padding: 0 5px; border-radius: 4px; font-size: 10px; font-weight: 800; letter-spacing: 0.5px;">1W</span>` : ''}
        ${chartTimeframeRef.current === 'daily' ? `<span style="background: rgba(56, 189, 248, 0.22); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4); padding: 0 5px; border-radius: 4px; font-size: 10px; font-weight: 800; letter-spacing: 0.5px;">1D</span>` : ''}
        ${dateLabel ? `<span style="color: #94a3b8; font-weight: 600;">${dateLabel}</span>` : ''}
        <span style="display: inline-flex; align-items: center; gap: 5px;">
          <span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">O</span><span style="color: ${ohlcColor}; font-weight: 600;">${open.toFixed(2)}</span></span>
          <span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">H</span><span style="color: ${ohlcColor}; font-weight: 600;">${high.toFixed(2)}</span></span>
          <span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">L</span><span style="color: ${ohlcColor}; font-weight: 600;">${low.toFixed(2)}</span></span>
          <span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">C</span><span style="color: ${ohlcColor}; font-weight: 600;">${close.toFixed(2)}</span></span>
        </span>
        <span style="color: ${changeColor}; font-weight: 700;">${changeSign}${change.toFixed(2)} (${changeSign}${changePct.toFixed(2)}%)</span>
        ${!isCompactRef.current ? `<span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">Vol</span><span style="color: #38bdf8; font-weight: 700;">${volFormatted}</span></span>` : ''}
        ${hasRs && showRsLineRef.current ? `<span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">RS</span><span style="color: #38bdf8; font-weight: 700;">${hasNormRs ? (bar.normalized_rs >= 0 ? '+' : '') + bar.normalized_rs.toFixed(2) : Number(bar.rs_line).toFixed(2)}</span></span>` : ''}
        ${extAtr !== null && !isCompactRef.current ? `<span><span style="color: #94a3b8; font-weight: 600; margin-right: 2px;">50-ATR</span><span style="color: ${extColor}; font-weight: 700;">${extAtr > 0 ? '+' : ''}${extAtr.toFixed(1)}x${extBadge}</span></span>` : ''}
      </div>
    `;
  };


  const handleSaveScreenshot = async (overrideParams = {}) => {
    if (!chartRef.current || !chartData || chartData.length === 0 || savingScreenshot) return;

    setSavingScreenshot(true);
    setScreenshotSuccess(false);

    try {
      // 1. Take lightweight-charts screenshot canvas with primitives
      const rawCanvas = chartRef.current.takeScreenshot(true);
      if (!rawCanvas) {
        throw new Error('Could not capture chart canvas');
      }

      const { defaultBar, defaultPrevBar } = dataLookupRef.current;
      const targetSymbol = overrideParams.symbol || symbol || 'STOCK';
      const targetSetup = overrideParams.setupName || setupName || 'General';
      const targetDate = overrideParams.asOfDate || asOfDate || defaultBar?.time || (chartData && chartData.length > 0 ? chartData[chartData.length - 1].time : null) || getLocalDateStr();
      const dateStr = typeof targetDate === 'string' ? targetDate : (targetDate?.year ? `${targetDate.year}-${String(targetDate.month).padStart(2, '0')}-${String(targetDate.day).padStart(2, '0')}` : String(targetDate));

      const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
      const curDrawings = drawingsBySymbolRef.current[curKey] || [];

      // 2. Composite header, indicator overlay, drawings, and earnings onto export canvas
      const compositedCanvas = compositeChartScreenshot(rawCanvas, {
        symbol: targetSymbol,
        setupName: targetSetup,
        date: dateStr,
        bar: defaultBar,
        prevBar: defaultPrevBar,
        companyName: companyName,
        drawings: curDrawings,
        earnings: fetchedEarningsRef.current,
        showEarnings: showEarningsRef.current,
        containerWidth: chartContainerRef.current?.clientWidth || 700,
        containerHeight: chartContainerRef.current?.clientHeight || 400,
        timeScale: chartRef.current?.timeScale(),
        series: seriesRef.current?.candlestickSeries,
        dataLookup: { ...dataLookupRef.current, timeframe: chartTimeframeRef.current },
        showMansfieldYearly: showMansfieldYearlyRef.current,
        yearlyBars: aggregateBarsToYearly(chartData),
      });

      const dataUrl = compositedCanvas.toDataURL('image/png');

      // 3. Save to backend ./charts/{setup_name}/{symbol}_{date}.png
      const res = await fetch(`${API_BASE}/api/charts/screenshot`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: targetSymbol,
          setup_name: targetSetup,
          date: dateStr,
          image_base64: dataUrl,
        }),
      });

      if (!res.ok) {
        const errText = await res.text();
        throw new Error(`Server returned ${res.status}: ${errText}`);
      }

      const result = await res.json();
      setScreenshotSuccess(true);
      setToastMessage(`Saved to ${result.file_path}`);

      if (onScreenshotSaved) {
        onScreenshotSaved(result);
      }

      setTimeout(() => {
        setScreenshotSuccess(false);
      }, 2500);

      setTimeout(() => {
        setToastMessage(null);
      }, 3500);

      return result;
    } catch (err) {
      console.error('Error saving chart screenshot:', err);
      setToastMessage(`Error saving: ${err.message}`);
      setTimeout(() => {
        setToastMessage(null);
      }, 4000);
    } finally {
      setSavingScreenshot(false);
    }
  };

  useImperativeHandle(ref, () => ({
    saveScreenshot: handleSaveScreenshot,
    getChart: () => chartRef.current,
    getDataLookup: () => dataLookupRef.current,
    getDrawings: () => drawingsBySymbolRef.current[symbol ? symbol.toUpperCase().trim() : 'DEFAULT'] || [],
    flushDrawings: flushSaveDrawings,
    toggleScaleMode,
    isLogScale: () => isLogScale,
    syncVisibleRangeFrom: (sourceRange, sourceDataLookup) => {
      if (!chartRef.current || !sourceRange) return;
      const targetLookup = dataLookupRef.current;
      const srcData = sourceDataLookup?.data;
      const tgtData = targetLookup?.data;
      const tgtTimeMap = targetLookup?.timeMap;

      if (!srcData || srcData.length === 0 || !tgtData || tgtData.length === 0 || !tgtTimeMap) {
        return;
      }

      const toTimeKey = (t) =>
        typeof t === 'string'
          ? t
          : t?.year
          ? `${t.year}-${String(t.month).padStart(2, '0')}-${String(t.day).padStart(2, '0')}`
          : String(t);

      const mapLogical = (logicalVal) => {
        const baseIdx = Math.floor(logicalVal);
        const frac = logicalVal - baseIdx;
        if (baseIdx >= 0 && baseIdx < srcData.length) {
          const b = srcData[baseIdx];
          const tgtIdx = tgtTimeMap.get(toTimeKey(b.time));
          if (tgtIdx !== undefined) {
            return tgtIdx + frac;
          }
        }
        if (baseIdx < 0) {
          const firstBar = srcData[0];
          const tgtFirstIdx = tgtTimeMap.get(toTimeKey(firstBar.time));
          if (tgtFirstIdx !== undefined) {
            return tgtFirstIdx + logicalVal;
          }
        }
        const lastSrcIdx = srcData.length - 1;
        const lastBar = srcData[lastSrcIdx];
        const tgtLastIdx = tgtTimeMap.get(toTimeKey(lastBar.time));
        if (tgtLastIdx !== undefined) {
          return tgtLastIdx + (logicalVal - lastSrcIdx);
        }
        const fallbackOffset = tgtData.length - 1 - lastSrcIdx;
        return logicalVal + fallbackOffset;
      };

      const mappedFrom = mapLogical(sourceRange.from);
      const mappedTo = mapLogical(sourceRange.to);
      if (isFinite(mappedFrom) && isFinite(mappedTo) && mappedTo > mappedFrom) {
        try {
          chartRef.current.timeScale().setVisibleLogicalRange({
            from: mappedFrom,
            to: mappedTo,
          });
        } catch (_) {}
      }
    },
    syncCrosshairTime: (timeParam) => {
      if (!chartRef.current || !seriesRef.current?.candlestickSeries) return;
      const { timeMap, data: currentData, defaultBar, defaultPrevBar, symbol: curSymbol } = dataLookupRef.current;
      if (!timeParam || !timeMap || !currentData || currentData.length === 0) {
        try {
          chartRef.current.clearCrosshairPosition();
        } catch (_) {}
        renderLegend(defaultBar, defaultPrevBar, curSymbol);
        return;
      }
      const tKey =
        typeof timeParam === 'string'
          ? timeParam
          : timeParam?.year
          ? `${timeParam.year}-${String(timeParam.month).padStart(2, '0')}-${String(timeParam.day).padStart(2, '0')}`
          : String(timeParam);
      const idx = timeMap.get(tKey);
      if (idx === undefined) {
        try {
          chartRef.current.clearCrosshairPosition();
        } catch (_) {}
        renderLegend(defaultBar, defaultPrevBar, curSymbol);
        return;
      }
      const bar = currentData[idx];
      const prevBar = idx > 0 ? currentData[idx - 1] : null;
      try {
        chartRef.current.setCrosshairPosition(Number(bar.close), bar.time, seriesRef.current.candlestickSeries);
      } catch (_) {}
      renderLegend(bar, prevBar, curSymbol);
    },
  }));

  useEffect(() => {
    if (!chartContainerRef.current) return;

    // Create chart if it doesn't exist yet
    if (!chartRef.current) {
      const initialH = typeof height === 'number' ? height : (chartContainerRef.current?.clientHeight || 450);
      const initialMargins = getPanelMargins(initialH, showRsLine, isCompactRef.current);

      const chart = createChart(chartContainerRef.current, {
        layout: {
          background: { color: '#131722' },
          textColor: '#9ca3af',
        },
        grid: {
          vertLines: { visible: false },
          horzLines: { visible: false },
        },
        crosshair: {
          mode: CrosshairMode.Normal,
        },
        rightPriceScale: {
          mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
          scaleMargins: initialMargins.price,
          minimumWidth: 68,
        },
        timeScale: {
          visible: !hideTimeScale,
          height: hideTimeScale ? 0 : 26,
          rightOffset: isMonthly ? 4 : (isWeekly ? 8 : 18),
          fixRightEdge: false,
        },
        width: chartContainerRef.current.clientWidth || 700,
        height: typeof height === 'number' ? height : (chartContainerRef.current?.clientHeight || 200),
      });

      // Configure main price scale with logarithmic scale (mode: 1) by default and bottom margin for volume & RS panels
      chart.priceScale('right').applyOptions({
        mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
        scaleMargins: initialMargins.price,
        minimumWidth: 68,
      });

      // Add Volume Histogram Series in middle panel (right above RS panel)
      const volumeSeries = chart.addSeries(HistogramSeries, {
        priceFormat: { type: 'volume' },
        priceScaleId: 'volume',
        priceLineVisible: false,
        lastValueVisible: false,
      });

      chart.priceScale('volume').applyOptions({
        scaleMargins: initialMargins.volume,
        visible: false,
      });

      const isWkOrMo = chartTimeframe === 'weekly' || chartTimeframe === 'monthly';
      const candlestickSeries = chart.addSeries(CandlestickSeries, {
        upColor: '#089981',
        downColor: '#f23645',
        borderVisible: true,
        borderUpColor: '#089981',
        borderDownColor: '#f23645',
        wickUpColor: '#089981',
        wickDownColor: '#f23645',
        priceLineVisible: showPriceLine,
        lastValueVisible: showPriceLine && !isWkOrMo,
        priceFormat: {
          type: 'custom',
          formatter: (price) => {
            if (price < 0) return '';
            return price >= 1 ? price.toFixed(2) : price.toFixed(4);
          },
        },
      });

      const ema10Series = chart.addSeries(LineSeries, {
        color: 'rgba(255, 82, 82, 0.7)', // MA 1 (Fastest): Bright Coral Red (30% transparency)
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      const ema20Series = chart.addSeries(LineSeries, {
        color: 'rgba(41, 182, 246, 0.7)', // MA 2 (Fast): Bright Sky Blue (30% transparency)
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      const sma50Series = chart.addSeries(LineSeries, {
        color: 'rgba(255, 215, 64, 0.7)', // MA 3 (Medium / 50 SMA): Bright Gold (30% transparency)
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      const sma150Series = chart.addSeries(LineSeries, {
        color: 'rgba(0, 230, 118, 0.7)', // MA 4 (Slow / 150 SMA): Vivid Mint Green (30% transparency)
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      const sma220Series = chart.addSeries(LineSeries, {
        color: 'rgba(255, 255, 255, 0.7)', // MA 5 (Slowest): Pure White (30% transparency)
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      // RS Line (Stock / SPY Relative Strength Line normalized to [-1.0, +1.0] in bottom panel below volume)
      const rsLineSeries = chart.addSeries(LineSeries, {
        color: '#38bdf8',
        lineWidth: 1.5,
        priceScaleId: 'rs_line',
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: true,
        visible: showRsLine,
        title: '',
        autoscaleInfoProvider: () => ({
          priceRange: {
            minValue: -1.05,
            maxValue: 1.05,
          },
        }),
        priceFormat: {
          type: 'custom',
          formatter: (val) => {
            if (val === undefined || val === null || isNaN(val)) return '';
            return (val >= 0 ? '+' : '') + Number(val).toFixed(2);
          },
        },
      });

      chart.priceScale('rs_line').applyOptions({
        scaleMargins: initialMargins.rs,
        visible: false,
      });

      const syncRsPriceLines = (show) => {
        if (!rsLineSeries) return;
        if (show) {
          if (rsPriceLinesRef.current.length === 0) {
            rsPriceLinesRef.current = [
              rsLineSeries.createPriceLine({
                price: 0.0,
                color: 'rgba(255, 255, 255, 0.25)',
                lineWidth: 1,
                lineStyle: LineStyle.Dotted,
                axisLabelVisible: false,
                title: '0.0',
              }),
              rsLineSeries.createPriceLine({
                price: 1.0,
                color: 'rgba(56, 189, 248, 0.2)',
                lineWidth: 1,
                lineStyle: LineStyle.Dashed,
                axisLabelVisible: false,
                title: '+1.0',
              }),
              rsLineSeries.createPriceLine({
                price: -1.0,
                color: 'rgba(239, 68, 68, 0.2)',
                lineWidth: 1,
                lineStyle: LineStyle.Dashed,
                axisLabelVisible: false,
                title: '-1.0',
              }),
            ];
          }
        } else {
          rsPriceLinesRef.current.forEach((pl) => {
            try { rsLineSeries.removePriceLine(pl); } catch (e) {}
          });
          rsPriceLinesRef.current = [];
        }
      };
      syncRsPriceLinesRef.current = syncRsPriceLines;

      if (showRsLine) {
        syncRsPriceLines(true);
      }

      // Attach Markers Plugin and Vertical Line Primitive
      const markersPlugin = createSeriesMarkers(candlestickSeries, []);
      markersPluginRef.current = markersPlugin;

      const volumeMarkersPlugin = createSeriesMarkers(volumeSeries, []);
      volumeMarkersPluginRef.current = volumeMarkersPlugin;

      const vertLinePrimitive = new VerticalLinePrimitive(null, { color: 'rgba(56, 189, 248, 0.45)', lineWidth: 1 });
      candlestickSeries.attachPrimitive(vertLinePrimitive);
      verticalLineRef.current = vertLinePrimitive;

      const vpPrimitive = new VolumeProfilePrimitive();
      candlestickSeries.attachPrimitive(vpPrimitive);
      volumeProfilePrimitiveRef.current = vpPrimitive;

      const dotsPrimitive = new ClimaxDotsPrimitive();
      candlestickSeries.attachPrimitive(dotsPrimitive);
      climaxDotsPrimitiveRef.current = dotsPrimitive;

      chartRef.current = chart;
      seriesRef.current = {
        candlestickSeries,
        volumeSeries,
        ema10Series,
        ema20Series,
        sma50Series,
        sma150Series,
        sma220Series,
        rsLineSeries,
      };


      // Subscribe to Crosshair Movement for Interactive OHLC + Volume Legend
      chart.subscribeCrosshairMove((param) => {
        const { timeMap, data: currentData, defaultBar, defaultPrevBar, symbol: curSymbol } = dataLookupRef.current;
        if (!param || !param.time || !param.seriesData || !seriesRef.current?.candlestickSeries) {
          renderLegend(defaultBar, defaultPrevBar, curSymbol);
          onCrosshairMoveRef.current?.(param, dataLookupRef.current);
          return;
        }

        const candle = param.seriesData.get(seriesRef.current.candlestickSeries);
        if (!candle || candle.close === undefined) {
          renderLegend(defaultBar, defaultPrevBar, curSymbol);
          onCrosshairMoveRef.current?.(param, dataLookupRef.current);
          return;
        }

        const tKey = typeof param.time === 'string' ? param.time : (param.time?.year ? `${param.time.year}-${String(param.time.month).padStart(2, '0')}-${String(param.time.day).padStart(2, '0')}` : String(param.time));
        const idx = timeMap.get(tKey);
        const prevBar = idx !== undefined && idx > 0 ? currentData[idx - 1] : null;
        const volData = seriesRef.current.volumeSeries ? param.seriesData.get(seriesRef.current.volumeSeries) : null;
        const volume = volData?.value ?? (idx !== undefined ? currentData[idx]?.volume : 0);

        const bar = {
          time: param.time,
          open: candle.open,
          high: candle.high,
          low: candle.low,
          close: candle.close,
          volume: volume,
          sma_50: idx !== undefined ? currentData[idx]?.sma_50 : undefined,
          atr_20d: idx !== undefined ? currentData[idx]?.atr_20d : undefined,
          ext_atr_50: idx !== undefined ? currentData[idx]?.ext_atr_50 : undefined,
          rs_line: idx !== undefined ? currentData[idx]?.rs_line : undefined,
          normalized_rs: idx !== undefined ? currentData[idx]?.normalized_rs : undefined,
          is_rs_blue_dot: idx !== undefined ? currentData[idx]?.is_rs_blue_dot : false,
          rvol: idx !== undefined ? currentData[idx]?.rvol : undefined,
          ud_ratio: idx !== undefined ? currentData[idx]?.ud_ratio : undefined,
          is_pocket_pivot: idx !== undefined ? currentData[idx]?.is_pocket_pivot : false,
          is_dry_volume: idx !== undefined ? currentData[idx]?.is_dry_volume : false,
          is_hve: idx !== undefined ? currentData[idx]?.is_hve : false,
          is_hvy: idx !== undefined ? currentData[idx]?.is_hvy : false,
          is_hvq: idx !== undefined ? currentData[idx]?.is_hvq : false,
          is_lvq: idx !== undefined ? currentData[idx]?.is_lvq : false,
        };

        renderLegend(bar, prevBar, curSymbol);
        onCrosshairMoveRef.current?.(param, dataLookupRef.current);
      });
      // Subscribe to Logical Range Changes for Measurement Overlay Re-projection & Sync
      chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        setRangeUpdateTick((t) => t + 1);
        if (range) {
          onVisibleLogicalRangeChangeRef.current?.(range, dataLookupRef.current);
        }
      });

      // Clicking chart background without Shift dismisses pinned measurement or selected drawing
      chart.subscribeClick(() => {
        if (measureStateRef.current?.isPinned) {
          setMeasureState(null);
        }
        if (selectedDrawingIdRef.current) {
          setSelectedDrawingId(null);
        }
      });
    }

    // Always update height and container width
    const currentContainerWidth = chartContainerRef.current.clientWidth;
    const currentContainerHeight = chartContainerRef.current.clientHeight;
    const targetHeight = typeof height === 'number' ? height : (currentContainerHeight > 0 ? currentContainerHeight : 200);
    const targetWidth = currentContainerWidth > 0 ? currentContainerWidth : 700;

    chartRef.current.applyOptions({
      height: targetHeight,
      width: targetWidth,
    });

    const currentMargins = getPanelMargins(targetHeight, showRsLineRef.current, isCompactRef.current);
    chartRef.current.priceScale('right').applyOptions({
      mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      scaleMargins: currentMargins.price,
      minimumWidth: 68,
    });
    chartRef.current.priceScale('volume').applyOptions({ scaleMargins: currentMargins.volume });
    chartRef.current.priceScale('rs_line').applyOptions({ scaleMargins: currentMargins.rs });

    // Populate or update series data whenever chartData prop is available
    if (chartData && chartData.length > 0 && seriesRef.current) {
      const isDataOrSymbolChanged = prevSymbolRef.current !== symbol || prevDataRef.current !== chartData || prevTimeframeRef.current !== chartTimeframe;
      prevSymbolRef.current = symbol;
      prevDataRef.current = chartData;
      prevTimeframeRef.current = chartTimeframe;

      if (isDataOrSymbolChanged) {
        // Reset measure state and active drawing when stock or data changes
        setMeasureState(null);
        setIsMeasureModeActive(false);
        setLineDraft(null);
        setTextInputState(null);
        setSelectedDrawingId(null);
        setActiveTool('none');

        const {
          candlestickSeries,
          volumeSeries,
          ema10Series,
          ema20Series,
          sma50Series,
          sma150Series,
          sma220Series,
          rsLineSeries,
        } = seriesRef.current;

        if (isCompactRef.current) {
          volumeSeries.setData([]);
          if (volumeSeries.options().visible !== false) {
            volumeSeries.applyOptions({ visible: false });
          }
          if (volumeMarkersPluginRef.current) {
            volumeMarkersPluginRef.current.setMarkers([]);
          }
        } else {
          if (volumeSeries.options().visible === false) {
            volumeSeries.applyOptions({ visible: true });
          }
          const volumeData = computeVolumeBars(chartData, chartTimeframe, showSmartVolume);
          volumeSeries.setData(volumeData);
          if (volumeMarkersPluginRef.current) {
            const vMarkers = getVolumeExtremeMarkers(chartData, chartTimeframe, showSmartVolume);
            volumeMarkersPluginRef.current.setMarkers(vMarkers);
          }
        }

        candlestickSeries.setData(chartData);
        candlestickSeries.applyOptions({
          priceLineVisible: showPriceLine,
          lastValueVisible: showPriceLine && !isWeekly && !isMonthly,
        });

        if (isCompactRef.current) {
          // Compact overlay mode (e.g. SPY panel): clean candlesticks only, no moving averages
          [ema10Series, ema20Series, sma50Series, sma150Series, sma220Series].forEach((s) => {
            s.setData([]);
            if (s.options().visible !== false) {
              s.applyOptions({ visible: false });
            }
          });
        } else if (isWeekly) {
          // On weekly chart: only show 3 SMAs: 10w (mint green), 30w (gold), and 40w (white).
          // Hide short-term EMAs (10, 20).
          ema10Series.setData([]);
          if (ema10Series.options().visible !== false) {
            ema10Series.applyOptions({ visible: false });
          }
          ema20Series.setData([]);
          if (ema20Series.options().visible !== false) {
            ema20Series.applyOptions({ visible: false });
          }

          const sma10Data = calculateSMA(chartData, 10);
          sma50Series.setData(sma10Data);
          if (sma50Series.options().visible !== (sma10Data.length > 0)) {
            sma50Series.applyOptions({ visible: sma10Data.length > 0 });
          }

          const sma30Data = calculateSMA(chartData, 30);
          sma150Series.setData(sma30Data);
          if (sma150Series.options().visible !== (sma30Data.length > 0)) {
            sma150Series.applyOptions({ visible: sma30Data.length > 0 });
          }

          const sma40Data = calculateSMA(chartData, 40);
          sma220Series.setData(sma40Data);
          if (sma220Series.options().visible !== (sma40Data.length > 0)) {
            sma220Series.applyOptions({ visible: sma40Data.length > 0 });
          }
        } else if (isMonthly) {
          // On monthly chart: show 10m (mint green) SMA and 20m (gold) SMA, hide short EMAs & 40w
          ema10Series.setData([]);
          if (ema10Series.options().visible !== false) {
            ema10Series.applyOptions({ visible: false });
          }
          ema20Series.setData([]);
          if (ema20Series.options().visible !== false) {
            ema20Series.applyOptions({ visible: false });
          }

          const sma10Data = calculateSMA(chartData, 10);
          sma50Series.setData(sma10Data);
          if (sma50Series.options().visible !== (sma10Data.length > 0)) {
            sma50Series.applyOptions({ visible: sma10Data.length > 0 });
          }

          const sma20Data = calculateSMA(chartData, 20);
          sma150Series.setData(sma20Data);
          if (sma150Series.options().visible !== (sma20Data.length > 0)) {
            sma150Series.applyOptions({ visible: sma20Data.length > 0 });
          }

          sma220Series.setData([]);
          if (sma220Series.options().visible !== false) {
            sma220Series.applyOptions({ visible: false });
          }
        } else {
          // On daily chart: show 10 EMA, 20 EMA, 50 SMA, 150 SMA, 200/220 SMA
          const ema10Data = calculateEMA(chartData, 10);
          ema10Series.setData(ema10Data);
          if (ema10Series.options().visible !== (ema10Data.length > 0)) {
            ema10Series.applyOptions({ visible: ema10Data.length > 0 });
          }

          const ema20Data = calculateEMA(chartData, 20);
          ema20Series.setData(ema20Data);
          if (ema20Series.options().visible !== (ema20Data.length > 0)) {
            ema20Series.applyOptions({ visible: ema20Data.length > 0 });
          }

          const sma50Data = calculateSMA(chartData, 50);
          sma50Series.setData(sma50Data);
          if (sma50Series.options().visible !== (sma50Data.length > 0)) {
            sma50Series.applyOptions({ visible: sma50Data.length > 0 });
          }

          const sma150Data = calculateSMA(chartData, 150);
          sma150Series.setData(sma150Data);
          if (sma150Series.options().visible !== (sma150Data.length > 0)) {
            sma150Series.applyOptions({ visible: sma150Data.length > 0 });
          }

          const sma220Data = calculateSMA(chartData, 220);
          sma220Series.setData(sma220Data);
          if (sma220Series.options().visible !== (sma220Data.length > 0)) {
            sma220Series.applyOptions({ visible: sma220Data.length > 0 });
          }
        }

        if (rsLineSeries) {
          const rsData = showRsLine
            ? chartData
                .filter((d) => d.normalized_rs !== undefined && d.normalized_rs !== null)
                .map((d) => ({
                  time: d.time,
                  value: d.normalized_rs,
                }))
            : [];
          if (rsLineSeries.options().visible !== showRsLine) {
            rsLineSeries.applyOptions({ visible: showRsLine });
          }
          rsLineSeries.setData(rsData);
        }
      }

      // Resolve and apply As-of Date vertical line
      const asOfIdx = resolveAsOfIndex(chartData, asOfDate);
      const resolvedTime = asOfIdx !== -1 ? chartData[asOfIdx].time : null;
      asOfIdxRef.current = asOfIdx;
      isUserPannedRef.current = false;
      if (userPanCheckTimeoutRef.current) clearTimeout(userPanCheckTimeoutRef.current);

      if (markersPluginRef.current) {
        const markers = getCombinedTradeMarkers(chartData, showRsLine, tradeExecutions, showAtrDots);
        markersPluginRef.current.setMarkers(markers);
      }

      if (climaxDotsPrimitiveRef.current) {
        climaxDotsPrimitiveRef.current.update(chartData, showRsLine, showAtrDots, !isWeekly && !isMonthly);
      }

      if (resolvedTime && verticalLineRef.current) {
        verticalLineRef.current.updateTime(resolvedTime);
      } else {
        if (verticalLineRef.current) verticalLineRef.current.updateTime(null);
      }

      // Prepare data lookup for fast crosshair legend updates
      const timeMap = new Map();
      chartData.forEach((d, i) => {
        const tKey = typeof d.time === 'string' ? d.time : (d.time?.year ? `${d.time.year}-${String(d.time.month).padStart(2, '0')}-${String(d.time.day).padStart(2, '0')}` : String(d.time));
        timeMap.set(tKey, i);
      });

      const defaultIdx = (asOfIdx !== -1) ? asOfIdx : (chartData.length - 1);
      const defaultBar = defaultIdx >= 0 ? chartData[defaultIdx] : null;
      const defaultPrevBar = defaultIdx > 0 ? chartData[defaultIdx - 1] : null;

      dataLookupRef.current = {
        timeMap,
        data: chartData,
        defaultBar,
        defaultPrevBar,
        symbol,
        timeframe: chartTimeframe,
      };

      // Render default (latest or as-of date) bar stats in legend
      renderLegend(defaultBar, defaultPrevBar, symbol);

      const RIGHT_MARGIN_BARS = isMonthly ? 4 : (isWeekly ? 8 : 18);
      const POST_AS_OF_BARS = isMonthly ? 6 : (isWeekly ? 12 : 40);

      chartRef.current.timeScale().applyOptions({
        rightOffset: RIGHT_MARGIN_BARS,
      });

      const applyTargetRange = (containerWidth) => {
        if (!chartRef.current || !chartData || chartData.length === 0) return;
        try {
          const cWidth = containerWidth || chartContainerRef.current?.clientWidth || targetWidth;
          const visibleBars = (typeof defaultVisibleBars === 'number' && defaultVisibleBars > 0)
            ? defaultVisibleBars
            : getResponsiveVisibleBars(cWidth, chartTimeframe, chartData.length);

          let toIndex = chartData.length - 1 + RIGHT_MARGIN_BARS;
          if (asOfIdx !== -1) {
            if (typeof asOfPositionRatio === 'number' && asOfPositionRatio > 0 && asOfPositionRatio < 1) {
              const postAsOfBars = Math.round(visibleBars * (1 - asOfPositionRatio));
              toIndex = asOfIdx + postAsOfBars;
            } else {
              const targetTo = asOfIdx + POST_AS_OF_BARS;
              if (targetTo < toIndex) {
                toIndex = targetTo;
              }
            }
          }

          const fromIndex = toIndex - visibleBars;
          chartRef.current.timeScale().setVisibleLogicalRange({
            from: fromIndex,
            to: toIndex,
          });
        } catch (err) {
          console.warn('Error setting visible logical range with as-of date:', err);
        }
      };

      if (!isSyncedFollowerRef.current) {
        applyTargetRange(targetWidth);
        if (currentContainerWidth <= 0) {
          const rafId = requestAnimationFrame(() => applyTargetRange());
          return () => cancelAnimationFrame(rafId);
        }
      }
    } else {
      renderLegend(null, null, symbol);
    }
  }, [chartData, height, asOfDate, asOfPositionRatio, defaultVisibleBars, symbol, setupName, chartTimeframe, tradeExecutions]);

  // Handle immediate toggle of Smart Volume (Pocket Pivot, VDU & 5-color volume)
  useEffect(() => {
    if (isCompactRef.current || !seriesRef.current?.volumeSeries || !dataLookupRef.current?.data || dataLookupRef.current.data.length === 0) return;
    const currentData = dataLookupRef.current.data;
    const volumeData = computeVolumeBars(currentData, chartTimeframe, showSmartVolume);
    seriesRef.current.volumeSeries.setData(volumeData);
    if (volumeMarkersPluginRef.current) {
      const vMarkers = getVolumeExtremeMarkers(currentData, chartTimeframe, showSmartVolume);
      volumeMarkersPluginRef.current.setMarkers(vMarkers);
    }
    const { defaultBar, defaultPrevBar, symbol: curSymbol } = dataLookupRef.current;
    renderLegend(defaultBar, defaultPrevBar, curSymbol);
  }, [showSmartVolume, chartTimeframe]);

  // Handle immediate toggle of RS Line and Blue Dot markers
  useEffect(() => {
    if (!seriesRef.current?.rsLineSeries || !dataLookupRef.current?.data) return;
    const currentData = dataLookupRef.current.data;

    // Dynamically adjust scaleMargins when toggling RS Line panel
    if (chartRef.current) {
      const curH = typeof height === 'number' ? height : (chartContainerRef.current?.clientHeight || 450);
      const margins = getPanelMargins(curH, showRsLine, isCompactRef.current);
      chartRef.current.priceScale('right').applyOptions({
        mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
        scaleMargins: margins.price,
        minimumWidth: 68,
      });
      chartRef.current.priceScale('volume').applyOptions({
        scaleMargins: margins.volume,
      });
      chartRef.current.priceScale('rs_line').applyOptions({
        scaleMargins: margins.rs,
      });
    }

    syncRsPriceLinesRef.current?.(showRsLine);

    if (showRsLine) {
      const rsData = currentData
        .filter((d) => d.normalized_rs !== undefined && d.normalized_rs !== null)
        .map((d) => ({
          time: d.time,
          value: d.normalized_rs,
        }));
      if (seriesRef.current.rsLineSeries.options().visible !== true) {
        seriesRef.current.rsLineSeries.applyOptions({ visible: true });
      }
      seriesRef.current.rsLineSeries.setData(rsData);

      if (markersPluginRef.current) {
        const markers = getCombinedTradeMarkers(currentData, true, tradeExecutions, showAtrDots);
        markersPluginRef.current.setMarkers(markers);
      }
      if (climaxDotsPrimitiveRef.current) {
        const isDaily = chartTimeframeRef.current !== 'weekly' && chartTimeframeRef.current !== 'monthly';
        climaxDotsPrimitiveRef.current.update(currentData, true, showAtrDots, isDaily);
      }
    } else {
      if (seriesRef.current.rsLineSeries.options().visible !== false) {
        seriesRef.current.rsLineSeries.applyOptions({ visible: false });
      }
      seriesRef.current.rsLineSeries.setData([]);

      if (markersPluginRef.current) {
        const markers = getCombinedTradeMarkers(currentData, false, tradeExecutions, showAtrDots);
        markersPluginRef.current.setMarkers(markers);
      }
      if (climaxDotsPrimitiveRef.current) {
        const isDaily = chartTimeframeRef.current !== 'weekly' && chartTimeframeRef.current !== 'monthly';
        climaxDotsPrimitiveRef.current.update(currentData, false, showAtrDots, isDaily);
      }
    }
  }, [showRsLine, tradeExecutions, showAtrDots]);

  // Handle immediate toggle of 50-SMA ATR Climax Extension Dots
  useEffect(() => {
    if (!dataLookupRef.current?.data) return;
    const currentData = dataLookupRef.current.data;
    const isDaily = chartTimeframeRef.current !== 'weekly' && chartTimeframeRef.current !== 'monthly';
    if (climaxDotsPrimitiveRef.current) {
      climaxDotsPrimitiveRef.current.update(currentData, showRsLine, showAtrDots, isDaily);
    }
    if (markersPluginRef.current) {
      const markers = getCombinedTradeMarkers(currentData, showRsLine, tradeExecutions, showAtrDots);
      markersPluginRef.current.setMarkers(markers);
    }
  }, [showAtrDots, showRsLine, tradeExecutions]);

  // Handle trade price lines (Entry, Stop, Exit)
  useEffect(() => {
    if (!seriesRef.current?.candlestickSeries) return;
    const cs = seriesRef.current.candlestickSeries;
    tradePriceLinesRef.current.forEach((pl) => {
      try { cs.removePriceLine(pl); } catch (e) {}
    });
    tradePriceLinesRef.current = [];
    if (tradePriceLines) {
      if (tradePriceLines.avg_entry && !isNaN(Number(tradePriceLines.avg_entry))) {
        tradePriceLinesRef.current.push(cs.createPriceLine({
          price: Number(tradePriceLines.avg_entry),
          color: '#38bdf8',
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: '',
        }));
      }
      if (tradePriceLines.initial_stop && !isNaN(Number(tradePriceLines.initial_stop))) {
        tradePriceLinesRef.current.push(cs.createPriceLine({
          price: Number(tradePriceLines.initial_stop),
          color: tradePriceLines.stopColor || '#f43f5e',
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: '',
        }));
      }
      if (tradePriceLines.avg_exit && !isNaN(Number(tradePriceLines.avg_exit))) {
        tradePriceLinesRef.current.push(cs.createPriceLine({
          price: Number(tradePriceLines.avg_exit),
          color: '#a855f7',
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: '',
        }));
      }
    }
  }, [tradePriceLines, chartData]);

  // Clean up chart instance on component unmount & handle container resize
  useEffect(() => {

    const container = chartContainerRef.current;
    if (!container) return;

    const resizeObserver = new ResizeObserver((entries) => {
      if (entries.length > 0 && chartRef.current && container) {
        const newWidth = Math.floor(entries[0].contentRect?.width || container.clientWidth);
        const containerH = Math.floor(container.clientHeight || entries[0].contentRect?.height);
        const newHeight = typeof height === 'number' ? height : (containerH > 0 ? containerH : 200);
        if (newWidth > 0 && newHeight > 0) {
          const widthChanged = prevWidthRef.current !== newWidth;
          prevWidthRef.current = newWidth;
          chartRef.current.applyOptions({ width: newWidth, height: newHeight });
          const margins = getPanelMargins(newHeight, showRsLineRef.current, isCompactRef.current);
          chartRef.current.priceScale('right').applyOptions({
            mode: isLogScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
            scaleMargins: margins.price,
            minimumWidth: 68,
          });
          chartRef.current.priceScale('volume').applyOptions({ scaleMargins: margins.volume });
          chartRef.current.priceScale('rs_line').applyOptions({ scaleMargins: margins.rs });
          if (widthChanged && !isSyncedFollowerRef.current && dataLookupRef.current?.data?.length > 0) {
            const currentData = dataLookupRef.current.data;
            const asOf = asOfIdxRef.current;
            const customVisibleBars = defaultVisibleBarsRef.current;
            const visibleBars = (typeof customVisibleBars === 'number' && customVisibleBars > 0)
              ? customVisibleBars
              : getResponsiveVisibleBars(newWidth, chartTimeframeRef.current, currentData.length);

            if (!isUserPannedRef.current && asOf !== -1) {
              const ratio = asOfPositionRatioRef.current;
              let toIndex;
              if (typeof ratio === 'number' && ratio > 0 && ratio < 1) {
                const postAsOfBars = Math.round(visibleBars * (1 - ratio));
                toIndex = asOf + postAsOfBars;
              } else {
                const postAsOfBars = chartTimeframeRef.current === 'monthly' ? 6 : (chartTimeframeRef.current === 'weekly' ? 12 : 40);
                const rightBars = chartTimeframeRef.current === 'monthly' ? 4 : (chartTimeframeRef.current === 'weekly' ? 8 : 18);
                const targetTo = asOf + postAsOfBars;
                toIndex = Math.min(currentData.length - 1 + rightBars, targetTo);
              }
              const fromIndex = toIndex - visibleBars;
              chartRef.current.timeScale().setVisibleLogicalRange({
                from: fromIndex,
                to: toIndex,
              });
            } else if (!isUserPannedRef.current) {
              const rightBars = chartTimeframeRef.current === 'monthly' ? 4 : (chartTimeframeRef.current === 'weekly' ? 8 : 18);
              const toIndex = currentData.length - 1 + rightBars;
              const fromIndex = toIndex - visibleBars;
              chartRef.current.timeScale().setVisibleLogicalRange({
                from: fromIndex,
                to: toIndex,
              });
            } else {
              const currentRange = chartRef.current.timeScale().getVisibleLogicalRange();
              if (currentRange) {
                chartRef.current.timeScale().setVisibleLogicalRange({
                  from: currentRange.to - visibleBars,
                  to: currentRange.to,
                });
              }
            }
          }
        }
      }
    });

    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      if (chartRef.current) {
        chartRef.current.remove();
        chartRef.current = null;
        seriesRef.current = null;
        markersPluginRef.current = null;
        volumeMarkersPluginRef.current = null;
        verticalLineRef.current = null;
        volumeProfilePrimitiveRef.current = null;
        climaxDotsPrimitiveRef.current = null;
      }
    };
  }, [height]);

  // Synchronize price line and last value label visibility if prop or timeframe changes dynamically
  useEffect(() => {
    if (seriesRef.current?.candlestickSeries) {
      const isWkOrMo = chartTimeframe === 'weekly' || chartTimeframe === 'monthly';
      seriesRef.current.candlestickSeries.applyOptions({
        priceLineVisible: showPriceLine,
        lastValueVisible: showPriceLine && !isWkOrMo,
      });
    }
  }, [showPriceLine, chartTimeframe]);

  // Coordinate resolver & mouse event handlers for Drawing Tools and Measurement Tool
  const getPointFromEvent = (e) => {
    if (!chartContainerRef.current || !chartRef.current || !seriesRef.current?.candlestickSeries) return null;
    const rect = chartContainerRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;

    const timeScale = chartRef.current.timeScale();
    const series = seriesRef.current.candlestickSeries;

    const logical = timeScale.coordinateToLogical(x);
    const price = series.coordinateToPrice(y);

    if (logical === null || price === null || isNaN(price)) return null;

    const curData = dataLookupRef.current.data || [];
    const index = Math.max(0, Math.min(curData.length - 1, Math.round(logical)));
    const time = curData[index]?.time || null;
    const offsetFromBar = logical - index;

    return { x, y, logical, price, index, time, offsetFromBar };
  };

  const handleContextMenu = (e) => {
    if (
      measureState ||
      isMeasureModeActive ||
      activeTool !== 'none' ||
      lineDraft ||
      textInputState ||
      selectedDrawingId ||
      (Date.now() - lastCancelTimestampRef.current < 1000)
    ) {
      e.preventDefault();
      e.stopPropagation();
      setMeasureState(null);
      setIsMeasureModeActive(false);
      setLineDraft(null);
      setTextInputState(null);
      setSelectedDrawingId(null);
      setActiveTool('none');
    }
  };

  const handleMouseDown = (e) => {
    // Right mouse click cancels active or pinned measurement and active tools
    if (e.button === 2) {
      if (
        measureState ||
        isMeasureModeActive ||
        activeTool !== 'none' ||
        lineDraft ||
        textInputState ||
        selectedDrawingId
      ) {
        e.preventDefault();
        e.stopPropagation();
        lastCancelTimestampRef.current = Date.now();
        setMeasureState(null);
        setIsMeasureModeActive(false);
        setLineDraft(null);
        setTextInputState(null);
        setSelectedDrawingId(null);
        setActiveTool('none');
      }
      return;
    }

    if (e.button !== 0) return;

    // 1. Text Tool placement
    if (activeTool === 'text') {
      e.preventDefault();
      e.stopPropagation();
      const pt = getPointFromEvent(e);
      if (!pt) return;
      setTextInputState({
        x: pt.x,
        y: pt.y,
        logical: pt.logical,
        price: pt.price,
        time: pt.time,
        offsetFromBar: pt.offsetFromBar,
        value: '',
        isEditingId: null,
      });
      return;
    }

    // 2. Line Tool drawing
    if (activeTool === 'line') {
      e.preventDefault();
      e.stopPropagation();
      const pt = getPointFromEvent(e);
      if (!pt) return;

      if (!lineDraft) {
        setLineDraft({
          start: pt,
          current: pt,
          isDragging: true,
        });
      } else {
        commitLine(lineDraft.start, pt);
        setLineDraft(null);
        setActiveTool('none');
      }
      return;
    }

    // 2.5 AVWAP Tool placement: single click on any candle to anchor VWAP
    if (activeTool === 'avwap') {
      e.preventDefault();
      e.stopPropagation();
      const pt = getPointFromEvent(e);
      if (!pt || !pt.time) return;

      const tKey = typeof pt.time === 'string'
        ? pt.time
        : (pt.time?.year ? `${pt.time.year}-${String(pt.time.month).padStart(2, '0')}-${String(pt.time.day).padStart(2, '0')}` : String(pt.time));

      const newDrawing = {
        id: `avwap_${Date.now()}`,
        type: 'avwap',
        anchorTime: tKey,
        color: '#f59e0b',
        width: 2,
      };

      const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
      const prevDrawings = drawingsBySymbolRef.current[curKey] || [];
      const nextDrawings = [...prevDrawings, newDrawing];

      setDrawingsBySymbol((prev) => ({
        ...prev,
        [curKey]: nextDrawings,
      }));

      scheduleSaveDrawings(curKey, nextDrawings);
      onDrawingsChange?.(nextDrawings);
      setActiveTool('none');
      return;
    }

    // 3. If currently measuring, second click locks and pins
    if (measureState?.isMeasuring) {
      e.preventDefault();
      e.stopPropagation();

      const pt = getPointFromEvent(e);
      if (pt) {
        setMeasureState((prev) => (prev ? {
          ...prev,
          isMeasuring: false,
          isPinned: true,
          isDragging: false,
          current: pt,
        } : null));
      } else {
        setMeasureState((prev) => (prev ? {
          ...prev,
          isMeasuring: false,
          isPinned: true,
          isDragging: false,
        } : null));
      }
      setIsMeasureModeActive(false);
      return;
    }

    // 4. If measurement is already pinned, clicking without Shift removes it from the chart
    if (measureState?.isPinned) {
      if (!e.shiftKey && !isMeasureModeActive) {
        e.preventDefault();
        e.stopPropagation();
        setMeasureState(null);
        return;
      }
    }

    // 5. Shift or Measure Tool active: start new measurement
    if (e.shiftKey || isMeasureModeActive) {
      e.preventDefault();
      e.stopPropagation();

      const pt = getPointFromEvent(e);
      if (!pt) return;

      setMeasureState({
        isMeasuring: true,
        isPinned: false,
        isDragging: true,
        start: pt,
        current: pt,
      });
      return;
    }

    // 6. If clicking chart background with no active tool, deselect drawing
    if (selectedDrawingId) {
      setSelectedDrawingId(null);
    }
  };

  const handleDragMove = (e) => {
    if (!dragStateRef.current) return;
    const pt = getPointFromEvent(e);
    if (!pt) return;
    dragStateRef.current.isModified = true;
    const { drawingId, handle, startPt, original } = dragStateRef.current;
    const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
    setDrawingsBySymbol((prev) => {
      const list = prev[curKey] || [];
      return {
        ...prev,
        [curKey]: list.map((d) => {
          if (d.id !== drawingId) return d;
          if (d.type === 'line') {
            if (handle === 'p1') {
              return {
                ...d,
                p1: { logical: pt.logical, price: pt.price, time: pt.time, offsetFromBar: pt.offsetFromBar },
              };
            }
            if (handle === 'p2') {
              return {
                ...d,
                p2: { logical: pt.logical, price: pt.price, time: pt.time, offsetFromBar: pt.offsetFromBar },
              };
            }
            if (handle === 'body') {
              const dLog = pt.logical - startPt.logical;
              const dPrice = pt.price - startPt.price;
              return {
                ...d,
                p1: shiftPoint(original.p1, dLog, dPrice),
                p2: shiftPoint(original.p2, dLog, dPrice),
              };
            }
          } else if (d.type === 'text') {
            const dLog = pt.logical - startPt.logical;
            const dPrice = pt.price - startPt.price;
            return {
              ...d,
              p: shiftPoint(original.p, dLog, dPrice),
            };
          } else if (d.type === 'avwap') {
            if (pt.time) {
              const tKey = typeof pt.time === 'string'
                ? pt.time
                : (pt.time?.year ? `${pt.time.year}-${String(pt.time.month).padStart(2, '0')}-${String(pt.time.day).padStart(2, '0')}` : String(pt.time));
              return {
                ...d,
                anchorTime: tKey,
              };
            }
          }
          return d;
        }),
      };
    });
  };
  handleDragMoveRef.current = handleDragMove;

  const handleMouseMove = (e) => {
    // If dragging an existing drawing or handle, handled globally by window listener
    if (dragState) {
      return;
    }

    // If drafting a line
    if (lineDraft) {
      const pt = getPointFromEvent(e);
      if (pt) {
        setLineDraft((prev) => (prev ? { ...prev, current: pt } : null));
      }
      return;
    }

    // If measuring
    if (measureState?.isMeasuring) {
      const pt = getPointFromEvent(e);
      if (!pt) return;
      setMeasureState((prev) => (prev ? { ...prev, current: pt } : null));
    }
  };

  const handleMouseUp = (e) => {
    if (dragState) {
      if (dragStateRef.current?.isModified) {
        const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
        const curDrawings = drawingsBySymbolRef.current[curKey] || [];
        scheduleSaveDrawings(curKey, curDrawings);
      }
      setDragState(null);
      return;
    }

    if (lineDraft && lineDraft.isDragging) {
      const pt = getPointFromEvent(e);
      const startPt = lineDraft.start;
      if (pt && startPt) {
        const dist = Math.hypot(pt.x - startPt.x, pt.y - startPt.y);
        if (dist > 6) {
          commitLine(startPt, pt);
          setLineDraft(null);
          setActiveTool('none');
        } else {
          setLineDraft((prev) => (prev ? { ...prev, isDragging: false } : null));
        }
      }
      return;
    }

    if (measureState?.isMeasuring && measureState.isDragging) {
      const pt = getPointFromEvent(e);
      const startPt = measureState.start;
      if (pt && startPt) {
        const dx = Math.abs(pt.x - startPt.x);
        const dy = Math.abs(pt.y - startPt.y);
        if (dx > 6 || dy > 6) {
          // If user dragged with mouse down, lock and pin on mouse release
          setMeasureState((prev) => (prev ? {
            ...prev,
            isMeasuring: false,
            isPinned: true,
            isDragging: false,
            current: pt,
          } : null));
          setIsMeasureModeActive(false);
        } else {
          // User single-clicked: stay in measuring mode and wait for the second click
          setMeasureState((prev) => (prev ? {
            ...prev,
            isDragging: false,
          } : null));
        }
      }
    }
  };

  const handleDrawingMouseDown = (e, drawing, handle) => {
    if (activeTool !== 'none' && activeTool !== 'select') return;
    e.preventDefault();
    e.stopPropagation();
    setSelectedDrawingId(drawing.id);
    const pt = getPointFromEvent(e);
    if (pt) {
      setDragState({
        drawingId: drawing.id,
        handle,
        startPt: pt,
        original: JSON.parse(JSON.stringify(drawing)),
        isModified: false,
      });
    }
  };

  const handleTextDoubleClick = (e, drawing) => {
    e.preventDefault();
    e.stopPropagation();
    const pt = projectDrawingPoint(drawing.p);
    setTextInputState({
      x: pt ? pt.x : 50,
      y: pt ? pt.y : 50,
      logical: drawing.p.logical,
      price: drawing.p.price,
      time: drawing.p.time,
      offsetFromBar: drawing.p.offsetFromBar,
      value: drawing.text,
      isEditingId: drawing.id,
    });
  };

  // Re-project measurement coordinates dynamically on zoom/pan/render
  let measureRender = null;
  if (measureState && chartRef.current && seriesRef.current?.candlestickSeries) {
    const timeScale = chartRef.current.timeScale();
    const series = seriesRef.current.candlestickSeries;

    const x1 = timeScale.logicalToCoordinate(measureState.start.logical);
    const y1 = series.priceToCoordinate(measureState.start.price);

    let x2 = null;
    let y2 = null;
    if (measureState.isMeasuring && measureState.current.x !== undefined && measureState.current.y !== undefined) {
      x2 = measureState.current.x;
      y2 = measureState.current.y;
    } else {
      x2 = timeScale.logicalToCoordinate(measureState.current.logical);
      y2 = series.priceToCoordinate(measureState.current.price);
    }

    if (x1 !== null && y1 !== null && x2 !== null && y2 !== null) {
      const startPrice = measureState.start.price;
      const curPrice = measureState.current.price;
      const deltaPrice = curPrice - startPrice;
      const deltaPct = startPrice !== 0 ? (deltaPrice / startPrice) * 100 : 0;
      const isUp = deltaPrice >= 0;
      const sign = isUp ? '+' : '';

      const startIdx = measureState.start.index;
      const endIdx = measureState.current.index;
      const minIdx = Math.min(startIdx, endIdx);
      const maxIdx = Math.max(startIdx, endIdx);
      const barsCount = Math.abs(endIdx - startIdx) + 1;

      const curData = dataLookupRef.current.data || [];
      let totalVolume = 0;
      for (let i = minIdx; i <= maxIdx && i < curData.length; i++) {
        totalVolume += Number(curData[i]?.volume || curData[i]?.value || 0);
      }

      let daysCount = 0;
      if (curData[minIdx]?.time && curData[maxIdx]?.time) {
        const t1 = new Date(curData[minIdx].time).getTime();
        const t2 = new Date(curData[maxIdx].time).getTime();
        if (!isNaN(t1) && !isNaN(t2)) {
          daysCount = Math.round(Math.abs(t2 - t1) / (1000 * 60 * 60 * 24));
        }
      }

      const boxX = Math.min(x1, x2);
      const boxY = Math.min(y1, y2);
      const boxW = Math.max(Math.abs(x2 - x1), 1);
      const boxH = Math.max(Math.abs(y2 - y1), 1);

      measureRender = {
        x1, y1, x2, y2,
        boxX, boxY, boxW, boxH,
        isUp,
        sign,
        deltaPrice,
        deltaPct,
        barsCount,
        daysCount,
        totalVolume,
        isPinned: measureState.isPinned,
        isMeasuring: measureState.isMeasuring,
      };
    }
  }

  return (
    <div
      ref={rootContainerRef}
      style={{
        position: 'relative',
        width: '100%',
        height: typeof height === 'number' ? `${height}px` : (height || '100%'),
        minHeight: typeof height === 'number' ? `${height}px` : 0,
        maxHeight: typeof height === 'number' ? `${height}px` : undefined,
        flex: typeof height === 'number' ? '0 0 auto' : 1,
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      {/* TradingView-style OHLC + Daily Changes + Volume Legend Overlay */}
      <div
        ref={legendRef}
        style={{
          position: 'absolute',
          top: 0,
          left: '12px',
          zIndex: 5,
          pointerEvents: 'none',
          background: 'rgba(15, 23, 42, 0.78)',
          backdropFilter: 'blur(6px)',
          WebkitBackdropFilter: 'blur(6px)',
          border: '1px solid rgba(255, 255, 255, 0.1)',
          borderRadius: '6px',
          padding: '4px 10px',
          boxShadow: '0 4px 12px rgba(0, 0, 0, 0.35)',
          maxWidth: hideTools ? 'calc(100% - 24px)' : 'calc(100% - 330px)',
          whiteSpace: 'nowrap',
        }}
      />

      {/* Top-Right Chart Action Overlay (Timeframe Switcher, Drawing Tools, Measure & Screenshot Buttons) */}
      {!hideTools && (
        <div
          style={{
            position: 'absolute',
            top: 0,
            right: '75px',
            zIndex: 10,
            display: 'flex',
            alignItems: 'center',
            gap: '5px',
            background: 'rgba(15, 23, 42, 0.82)',
            padding: '3px 5px',
            borderRadius: '8px',
            border: 'none',
            backdropFilter: 'blur(6px)',
            WebkitBackdropFilter: 'blur(6px)',
            boxShadow: '0 4px 12px rgba(0, 0, 0, 0.35)',
          }}
        >
        {/* Straight Line Tool (White, 1px) */}
        <button
          type="button"
          onClick={() => {
            const next = activeTool === 'line' ? 'none' : 'line';
            setActiveTool(next);
            setLineDraft(null);
            setTextInputState(null);
            if (next === 'line') {
              setMeasureState(null);
              setIsMeasureModeActive(false);
            }
          }}
          title={activeTool === 'line' ? "Line Tool Active (Click to cancel, or press Esc)" : "Draw Straight Line (1px White) - Click to activate"}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: '26px',
            height: '26px',
            padding: 0,
            background: activeTool === 'line' ? 'rgba(56, 189, 248, 0.35)' : 'rgba(255, 255, 255, 0.05)',
            border: activeTool === 'line' ? '1px solid #38bdf8' : '1px solid rgba(255, 255, 255, 0.15)',
            color: activeTool === 'line' ? '#38bdf8' : '#e2e8f0',
            borderRadius: '5px',
            cursor: 'pointer',
            transition: 'all 0.15s ease',
          }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="4" y1="20" x2="20" y2="4" />
            <circle cx="4" cy="20" r="2" fill="currentColor" />
            <circle cx="20" cy="4" r="2" fill="currentColor" />
          </svg>
        </button>

        {/* Text Tool Button */}
        <button
          type="button"
          onClick={() => {
            const next = activeTool === 'text' ? 'none' : 'text';
            setActiveTool(next);
            setLineDraft(null);
            setTextInputState(null);
            if (next === 'text') {
              setMeasureState(null);
              setIsMeasureModeActive(false);
            }
          }}
          title={activeTool === 'text' ? "Text Tool Active (Click on chart to place text, or press Esc)" : "Add Text Note - Click chart to add text"}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: '26px',
            height: '26px',
            padding: 0,
            background: activeTool === 'text' ? 'rgba(56, 189, 248, 0.35)' : 'rgba(255, 255, 255, 0.05)',
            border: activeTool === 'text' ? '1px solid #38bdf8' : '1px solid rgba(255, 255, 255, 0.15)',
            color: activeTool === 'text' ? '#38bdf8' : '#e2e8f0',
            borderRadius: '5px',
            cursor: 'pointer',
            transition: 'all 0.15s ease',
          }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="4 7 4 4 20 4 20 7" />
            <line x1="12" y1="4" x2="12" y2="20" />
            <line x1="8" y1="20" x2="16" y2="20" />
          </svg>
        </button>

        {/* Anchored VWAP (AVWAP) Tool Button */}
        <button
          type="button"
          onClick={() => {
            const next = activeTool === 'avwap' ? 'none' : 'avwap';
            setActiveTool(next);
            setLineDraft(null);
            setTextInputState(null);
            if (next === 'avwap') {
              setMeasureState(null);
              setIsMeasureModeActive(false);
            }
          }}
          title={activeTool === 'avwap' ? "Anchored VWAP Active (Click on any candle to anchor VWAP, or press Esc)" : "Anchored VWAP (AVWAP) - Click candle to anchor institutional VWAP"}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: '26px',
            height: '26px',
            padding: 0,
            background: activeTool === 'avwap' ? 'rgba(245, 158, 11, 0.35)' : 'rgba(255, 255, 255, 0.05)',
            border: activeTool === 'avwap' ? '1px solid #f59e0b' : '1px solid rgba(255, 255, 255, 0.15)',
            color: activeTool === 'avwap' ? '#f59e0b' : '#e2e8f0',
            borderRadius: '5px',
            cursor: 'pointer',
            transition: 'all 0.15s ease',
          }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="5" r="3" />
            <line x1="12" y1="22" x2="12" y2="8" />
            <path d="M5 12H2a10 10 0 0 0 20 0h-3" />
          </svg>
        </button>

        {/* TradingView Measure Tool Toggle Button — secondary (collapsible) */}
        {showToolbarMore && (
          <button
            type="button"
            onClick={() => {
              const next = !isMeasureModeActive;
              setIsMeasureModeActive(next);
              setActiveTool(next ? 'measure' : 'none');
              setLineDraft(null);
              setTextInputState(null);
              if (!next) {
                setMeasureState(null);
              }
            }}
            title={isMeasureModeActive ? 'Measuring Mode Active (Click to disable, or hold Shift + Click chart)' : 'Measure Distance (Hold Shift + Left Click)'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '26px',
              height: '26px',
              padding: 0,
              background: isMeasureModeActive ? 'rgba(168, 85, 247, 0.4)' : 'rgba(255, 255, 255, 0.05)',
              border: isMeasureModeActive ? '1px solid #a855f7' : '1px solid rgba(255, 255, 255, 0.15)',
              color: isMeasureModeActive ? '#c084fc' : '#94a3b8',
              borderRadius: '5px',
              fontSize: '12px',
              fontWeight: 600,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
            }}
          >
            📐
          </button>
        )}

        {showToolbarMore && (
          /* Earnings Dates Toggle Button */
          <button
            type="button"
            onClick={() => setShowEarnings((prev) => !prev)}
            title={effectiveShowEarnings ? 'Hide Earnings Date Icons (E)' : 'Show Earnings Date Icons (E)'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '26px',
              height: '26px',
              padding: 0,
              background: effectiveShowEarnings ? 'rgba(13, 148, 136, 0.35)' : 'rgba(255, 255, 255, 0.05)',
              border: effectiveShowEarnings ? '1px solid #14b8a6' : '1px solid rgba(255, 255, 255, 0.15)',
              color: effectiveShowEarnings ? '#2dd4bf' : '#94a3b8',
              borderRadius: '5px',
              fontSize: '11px',
              fontWeight: 800,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
            }}
          >
            E
          </button>
        )}

        {showToolbarMore && (
          /* RS Line & Blue Dot Toggle Button */
          <button
            type="button"
            onClick={toggleRsLine}
            title={showRsLine ? 'Hide Relative Strength Panel (vs SPY [-1.0 to +1.0]) & Blue Dots' : 'Show Relative Strength Panel (vs SPY [-1.0 to +1.0]) & Blue Dots'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 6px',
              height: '26px',
              background: showRsLine ? 'rgba(56, 189, 248, 0.25)' : 'rgba(255, 255, 255, 0.05)',
              border: showRsLine ? '1px solid #38bdf8' : '1px solid rgba(255, 255, 255, 0.15)',
              color: showRsLine ? '#38bdf8' : 'var(--text-secondary)',
              borderRadius: '5px',
              fontSize: '10px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
              letterSpacing: '0.5px',
            }}
          >
            RS
          </button>
        )}

        {showToolbarMore && (
          /* 50-SMA ATR Climax Extension Dots Toggle Button (TradingView jfsrev/Fred6724 Parity) */
          <button
            type="button"
            onClick={toggleAtrDots}
            title={showAtrDots
              ? 'Hide 50-SMA ATR Climax Extension Dots (🟡 7x, 🟠 8.5x, 🔴 10x)'
              : 'Show 50-SMA ATR Climax Extension Dots (🟡 7x, 🟠 8.5x, 🔴 10x — Jeff Sun Scale-Out Guardrail)'
            }
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 6px',
              height: '26px',
              background: showAtrDots ? 'rgba(245, 158, 11, 0.22)' : 'rgba(255, 255, 255, 0.05)',
              border: showAtrDots ? '1px solid rgba(245, 158, 11, 0.8)' : '1px solid rgba(255, 255, 255, 0.15)',
              color: showAtrDots ? '#fbbf24' : 'var(--text-secondary)',
              borderRadius: '5px',
              fontSize: '10px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
              letterSpacing: '0.5px',
            }}
          >
            50A
          </button>
        )}

        {showToolbarMore && (
          /* Volume Profile (Volume by Price) Toggle Button */
          <button
            type="button"
            onClick={() => setInternalShowVolumeProfile(!showVolumeProfile)}
            title={showVolumeProfile ? 'Hide Volume Profile (Volume by Price)' : 'Show Volume Profile (Volume by Price)'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 6px',
              height: '26px',
              background: showVolumeProfile ? 'rgba(56, 189, 248, 0.20)' : 'rgba(255, 255, 255, 0.05)',
              border: showVolumeProfile ? '1px solid rgba(56, 189, 248, 0.7)' : '1px solid rgba(255, 255, 255, 0.15)',
              color: showVolumeProfile ? '#38bdf8' : 'var(--text-secondary)',
              borderRadius: '5px',
              fontSize: '10px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
              letterSpacing: '0.5px',
            }}
          >
            VP
          </button>
        )}

        {showToolbarMore && (
          /* Smart Volume (TradingView 5-Color Pocket Pivot & VDU) Toggle Button */
          <button
            type="button"
            onClick={toggleSmartVolume}
            title={showSmartVolume
              ? 'Smart Volume Active: 5-Color Pocket Pivot (Blue), VDU (Orange), & Institutional Volume (Green/Red) — Click for Classic'
              : 'Classic Volume Active — Click to enable Smart Volume (Pocket Pivot & Institutional Volume)'
            }
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 6px',
              height: '26px',
              background: showSmartVolume ? 'rgba(14, 165, 233, 0.22)' : 'rgba(255, 255, 255, 0.05)',
              border: showSmartVolume ? '1px solid rgba(56, 189, 248, 0.7)' : '1px solid rgba(255, 255, 255, 0.15)',
              color: showSmartVolume ? '#38bdf8' : 'var(--text-secondary)',
              borderRadius: '5px',
              fontSize: '10px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
              letterSpacing: '0.5px',
            }}
          >
            SV
          </button>
        )}

        {showToolbarMore && (
          /* Stan Weinstein Mansfield Yearly Bar Chart Thumbnail Toggle Button */
          <button
            type="button"
            onClick={toggleMansfieldYearly}
            title={showMansfieldYearly ? "Hide Mansfield Yearly Bar Chart (Hotkey: Y)" : "Show Mansfield Yearly Bar Chart (Hotkey: Y) — Stan Weinstein Overhead Supply Check"}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '26px',
              height: '26px',
              padding: 0,
              background: showMansfieldYearly ? 'rgba(56, 189, 248, 0.25)' : 'rgba(255, 255, 255, 0.05)',
              border: showMansfieldYearly ? '1px solid #38bdf8' : '1px solid rgba(255, 255, 255, 0.15)',
              color: showMansfieldYearly ? '#38bdf8' : '#94a3b8',
              borderRadius: '5px',
              fontSize: '11px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
            }}
          >
            Y
          </button>
        )}

        {showToolbarMore && (
          /* Price Scale Mode Toggle (Arithmetic / Linear vs Logarithmic) */
          <button
            type="button"
            onClick={toggleScaleMode}
            title={isLogScale ? 'Price Scale: Logarithmic (Click to switch to Linear / Arithmetic)' : 'Price Scale: Arithmetic / Linear (Click to switch to Logarithmic)'}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '0 6px',
              height: '26px',
              background: !isLogScale ? 'rgba(59, 130, 246, 0.25)' : 'rgba(168, 85, 247, 0.25)',
              border: !isLogScale ? '1px solid #3b82f6' : '1px solid #a855f7',
              color: !isLogScale ? '#60a5fa' : '#c084fc',
              borderRadius: '5px',
              fontSize: '10px',
              fontWeight: 700,
              cursor: 'pointer',
              transition: 'all 0.15s ease',
              letterSpacing: '0.5px',
            }}
          >
            {isLogScale ? 'L' : 'A'}
          </button>
        )}

        {/* Undo and Clear buttons — always visible when drawings exist */}
        {currentDrawings.length > 0 && (
          <>
            <div style={{ width: '1px', height: '14px', background: 'rgba(255,255,255,0.12)', margin: '0 1px' }} />
            <button
              type="button"
              onClick={handleUndo}
              title="Undo last drawing (Ctrl+Z)"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: '26px',
                height: '26px',
                padding: 0,
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.15)',
                color: '#94a3b8',
                borderRadius: '5px',
                cursor: 'pointer',
                transition: 'all 0.15s ease',
              }}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M3 7v6h6" />
                <path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13" />
              </svg>
            </button>

            <button
              type="button"
              onClick={handleClearAllDrawings}
              title="Clear all drawings on this chart"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: '26px',
                height: '26px',
                padding: 0,
                background: 'rgba(255, 255, 255, 0.05)',
                border: '1px solid rgba(255, 255, 255, 0.15)',
                color: '#ef4444',
                borderRadius: '5px',
                cursor: 'pointer',
                transition: 'all 0.15s ease',
              }}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="3 6 5 6 21 6" />
                <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
              </svg>
            </button>
          </>
        )}

        {/* Thin separator before the ··· toggle */}
        <div style={{ width: '1px', height: '14px', background: 'rgba(255,255,255,0.12)', margin: '0 1px' }} />

        {/* ··· More / Collapse toggle — dot becomes coloured when any secondary toggle is active */}
        <button
          type="button"
          onClick={() => setShowToolbarMore((v) => !v)}
          title={showToolbarMore ? 'Collapse toolbar' : 'Expand toolbar (Measure, Earnings, RS, 50-ATR, VP, SV, Yearly, Scale)'}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: '26px',
            height: '26px',
            padding: 0,
            background: showToolbarMore
              ? 'rgba(255,255,255,0.10)'
              : (isMeasureModeActive || !effectiveShowEarnings || !showRsLine || !showAtrDots || showVolumeProfile || !isLogScale || !showMansfieldYearly)
                ? 'rgba(56, 189, 248, 0.12)'
                : 'rgba(255, 255, 255, 0.05)',
            border: showToolbarMore
              ? '1px solid rgba(255,255,255,0.3)'
              : (isMeasureModeActive || !effectiveShowEarnings || !showRsLine || !showAtrDots || showVolumeProfile || !isLogScale || !showMansfieldYearly)
                ? '1px solid rgba(56,189,248,0.4)'
                : '1px solid rgba(255, 255, 255, 0.15)',
            color: showToolbarMore
              ? '#e2e8f0'
              : (isMeasureModeActive || !effectiveShowEarnings || !showRsLine || !showAtrDots || showVolumeProfile || !isLogScale || !showMansfieldYearly)
                ? '#38bdf8'
                : '#94a3b8',
            borderRadius: '5px',
            fontSize: '13px',
            fontWeight: 700,
            cursor: 'pointer',
            transition: 'all 0.15s ease',
            letterSpacing: '1px',
          }}
        >
          {showToolbarMore ? '✕' : '···'}
        </button>

        {/* Divider if screenshot button is shown */}
        {showScreenshotButton && (
          <div style={{ width: '1px', height: '16px', background: 'rgba(255, 255, 255, 0.15)', margin: '0 2px' }} />
        )}

        {showScreenshotButton && (
          <button
            type="button"
            onClick={() => handleSaveScreenshot()}
            disabled={savingScreenshot || !data || data.length === 0}
            title={`Take screenshot and store to ./charts/${setupName || 'Setup'}/${asOfDate || 'date'}_${symbol || 'SYMBOL'}.png`}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: '26px',
              height: '26px',
              padding: 0,
              background: screenshotSuccess ? 'rgba(16, 185, 129, 0.35)' : 'rgba(255, 255, 255, 0.05)',
              border: screenshotSuccess ? '1px solid #10b981' : '1px solid rgba(255, 255, 255, 0.15)',
              color: screenshotSuccess ? '#34d399' : '#f8fafc',
              borderRadius: '5px',
              fontSize: '12px',
              fontWeight: 600,
              cursor: (savingScreenshot || !data || data.length === 0) ? 'not-allowed' : 'pointer',
              transition: 'all 0.15s ease',
            }}
          >
            {savingScreenshot ? (
              <span className="spin-icon" style={{ fontSize: '12px' }}>🔄</span>
            ) : screenshotSuccess ? (
              <span style={{ fontSize: '14px', fontWeight: 700 }}>✓</span>
            ) : (
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"></path>
                <circle cx="12" cy="13" r="4"></circle>
              </svg>
            )}
          </button>
        )}
      </div>
      )}

      {/* Floating Toast Notification Overlay */}
      {toastMessage && (
        <div
          style={{
            position: 'absolute',
            bottom: '16px',
            left: '50%',
            transform: 'translateX(-50%)',
            zIndex: 20,
            background: 'rgba(15, 23, 42, 0.95)',
            border: '1px solid #10b981',
            color: '#ffffff',
            padding: '8px 16px',
            borderRadius: '8px',
            fontSize: '12.5px',
            fontWeight: 600,
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            boxShadow: '0 8px 24px rgba(0, 0, 0, 0.5)',
            pointerEvents: 'none',
          }}
        >
          <span>📸</span>
          <span>{toastMessage}</span>
        </div>
      )}

      {/* Interactive Drawing & Measurement Overlay */}
      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          width: '100%',
          height: '100%',
          zIndex: 6,
          pointerEvents: (
            isShiftDown ||
            isMeasureModeActive ||
            measureState?.isMeasuring ||
            measureState?.isPinned ||
            activeTool === 'line' ||
            activeTool === 'text' ||
            activeTool === 'avwap' ||
            lineDraft ||
            dragState ||
            textInputState
          ) ? 'auto' : 'none',
          cursor: (
            activeTool === 'line' || activeTool === 'avwap' || lineDraft || isShiftDown || isMeasureModeActive || measureState?.isMeasuring
              ? 'crosshair'
              : activeTool === 'text'
                ? 'text'
                : dragState
                  ? 'move'
                  : 'default'
          ),
          overflow: 'hidden',
        }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onContextMenu={handleContextMenu}
      >
        <svg
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: '100%',
            height: '100%',
            pointerEvents: 'none',
          }}
        >
          {/* 0. TradingView-style Earnings Date Markers */}
          {effectiveShowEarnings && fetchedEarnings.map((item, idx) => {
            const coord = getEarningsBarCoordinate(item);
            if (!coord) return null;
            const { x } = coord;
            const containerW = chartContainerRef.current?.clientWidth || 600;
            if (x < -20 || x > containerW + 20) return null;

            const containerH = chartContainerRef.current?.clientHeight || 280;
            const badgeY = containerH - 32;
            const isBeat = item.surprise_pct > 0;
            const isMiss = item.surprise_pct < 0;
            const isUpcoming = item.eps_actual === null;

            const badgeStroke = isBeat ? '#10b981' : (isMiss ? '#ef4444' : (isUpcoming ? '#38bdf8' : '#14b8a6'));
            const badgeFill = isBeat ? 'rgba(6, 78, 59, 0.95)' : (isMiss ? 'rgba(127, 29, 29, 0.95)' : (isUpcoming ? 'rgba(12, 74, 110, 0.95)' : 'rgba(13, 148, 136, 0.95)'));
            const textFill = isBeat ? '#34d399' : (isMiss ? '#fca5a5' : (isUpcoming ? '#7dd3fc' : '#2dd4bf'));
            const isHovered = hoveredEarnings?.record?.date === item.date;

            return (
              <g
                key={`earnings_${item.date}_${idx}`}
                style={{ pointerEvents: 'auto', cursor: 'pointer' }}
                onMouseEnter={() => setHoveredEarnings({ record: item, x, y: badgeY })}
                onMouseLeave={() => setHoveredEarnings(null)}
              >
                {/* Circular [E] badge */}
                <circle
                  cx={x}
                  cy={badgeY}
                  r={isHovered ? 10 : 8.5}
                  fill={badgeFill}
                  stroke={isHovered ? '#ffffff' : badgeStroke}
                  strokeWidth={isHovered ? 2 : 1.5}
                />
                {/* "E" letter */}
                <text
                  x={x}
                  y={badgeY + 3.5}
                  textAnchor="middle"
                  fill={isHovered ? '#ffffff' : textFill}
                  fontSize="9.5"
                  fontWeight="800"
                  fontFamily="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
                  style={{ userSelect: 'none' }}
                >
                  E
                </text>
              </g>
            );
          })}

          {/* 1. Rendered User Drawings (Straight Lines & Text) */}
          {currentDrawings.map((drawing) => {
            const isSelected = selectedDrawingId === drawing.id;
            if (drawing.type === 'line') {
              const p1 = projectDrawingPoint(drawing.p1);
              const p2 = projectDrawingPoint(drawing.p2);
              if (!p1 || !p2) return null;
              return (
                <g key={drawing.id} style={{ pointerEvents: 'auto' }}>
                  {/* Invisible hit area for clicking and dragging */}
                  <line
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    stroke="transparent"
                    strokeWidth="14"
                    style={{ cursor: isSelected ? 'move' : 'pointer' }}
                    onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'body')}
                  />
                  {/* Visible 1px white straight line */}
                  <line
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    stroke={drawing.color || '#ffffff'}
                    strokeWidth={drawing.width || 1}
                    strokeLinecap="round"
                    style={{ pointerEvents: 'none' }}
                  />
                  {/* Selection handles */}
                  {isSelected && (
                    <>
                      <circle
                        cx={p1.x}
                        cy={p1.y}
                        r="4.5"
                        fill="#ffffff"
                        stroke="#0f172a"
                        strokeWidth="1.5"
                        style={{ cursor: 'move', pointerEvents: 'auto' }}
                        onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'p1')}
                      />
                      <circle
                        cx={p2.x}
                        cy={p2.y}
                        r="4.5"
                        fill="#ffffff"
                        stroke="#0f172a"
                        strokeWidth="1.5"
                        style={{ cursor: 'move', pointerEvents: 'auto' }}
                        onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'p2')}
                      />
                    </>
                  )}
                </g>
              );
            }

            if (drawing.type === 'text') {
              const pt = projectDrawingPoint(drawing.p);
              if (!pt) return null;
              const textWidth = measureTextWidth(drawing.text, '600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif');
              const padX = 6;
              const padY = 3;
              const boxW = textWidth + padX * 2;
              const boxH = 12 + padY * 2;
              const boxX = pt.x;
              const boxY = pt.y - 14;

              return (
                <g
                  key={drawing.id}
                  style={{ pointerEvents: 'auto', cursor: 'move' }}
                  onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'text')}
                  onDoubleClick={(e) => handleTextDoubleClick(e, drawing)}
                >
                  <rect
                    x={boxX}
                    y={boxY}
                    width={boxW}
                    height={boxH}
                    rx="4"
                    fill="rgba(15, 23, 42, 0.85)"
                    stroke={isSelected ? '#38bdf8' : 'none'}
                    strokeWidth={isSelected ? '1' : '0'}
                  />
                  <text
                    x={boxX + padX}
                    y={boxY + 13}
                    fill={drawing.color || '#ffffff'}
                    fontSize="12"
                    fontWeight="600"
                    fontFamily="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
                    style={{ userSelect: 'none' }}
                  >
                    {drawing.text}
                  </text>
                </g>
              );
            }

            if (drawing.type === 'avwap' && drawing.anchorTime) {
              const curData = dataLookupRef.current?.data || [];
              const avwapPoints = computeAVWAP(curData, drawing.anchorTime);
              if (avwapPoints.length < 2) return null;

              const projected = avwapPoints
                .map((pt) => projectDrawingPoint(pt))
                .filter((pt) => pt && !isNaN(pt.x) && !isNaN(pt.y));

              if (projected.length < 2) return null;

              const pathD = projected.reduce(
                (acc, pt, i) => `${acc} ${i === 0 ? 'M' : 'L'} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`,
                ''
              );
              const startPt = projected[0];
              const endPt = projected[projected.length - 1];
              const lastPrice = avwapPoints[avwapPoints.length - 1].price;
              const avwapColor = drawing.color || '#f59e0b';

              return (
                <g key={drawing.id} style={{ pointerEvents: 'auto' }}>
                  {/* Invisible hit path for easy clicking and selecting */}
                  <path
                    d={pathD}
                    fill="none"
                    stroke="transparent"
                    strokeWidth="14"
                    style={{ cursor: isSelected ? 'move' : 'pointer' }}
                    onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'body')}
                  />
                  {/* Visible AVWAP path */}
                  <path
                    d={pathD}
                    fill="none"
                    stroke={avwapColor}
                    strokeWidth={drawing.width || 2}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    style={{ pointerEvents: 'none' }}
                  />
                  {/* Anchor Point Circle & Pulse */}
                  <circle
                    cx={startPt.x}
                    cy={startPt.y}
                    r={isSelected ? 6 : 4.5}
                    fill={avwapColor}
                    stroke="#0f172a"
                    strokeWidth="1.5"
                    style={{ cursor: 'pointer' }}
                    onMouseDown={(e) => handleDrawingMouseDown(e, drawing, 'body')}
                  />
                  {/* Ending VWAP Price Tag */}
                  <g transform={`translate(${endPt.x + 6}, ${endPt.y - 9})`} style={{ pointerEvents: 'none' }}>
                    <rect
                      x="0"
                      y="0"
                      width="76"
                      height="18"
                      rx="4"
                      fill="rgba(15, 23, 42, 0.9)"
                      stroke={avwapColor}
                      strokeWidth="1"
                    />
                    <text
                      x="5"
                      y="13"
                      fill={avwapColor}
                      fontSize="10"
                      fontWeight="700"
                      fontFamily="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
                    >
                      VWAP ${lastPrice.toFixed(2)}
                    </text>
                  </g>
                </g>
              );
            }

            return null;
          })}

          {/* 2. Line Drafting Live Preview */}
          {lineDraft && (() => {
            const p1 = projectDrawingPoint(lineDraft.start);
            const p2 = lineDraft.current?.x !== undefined ? { x: lineDraft.current.x, y: lineDraft.current.y } : projectDrawingPoint(lineDraft.current);
            if (!p1 || !p2) return null;
            return (
              <g style={{ pointerEvents: 'none' }}>
                <line
                  x1={p1.x}
                  y1={p1.y}
                  x2={p2.x}
                  y2={p2.y}
                  stroke="#ffffff"
                  strokeWidth="1"
                  strokeDasharray="3 3"
                  strokeLinecap="round"
                />
                <circle cx={p1.x} cy={p1.y} r="3" fill="#ffffff" />
                <circle cx={p2.x} cy={p2.y} r="3" fill="#ffffff" />
              </g>
            );
          })()}

          {/* 3. TradingView Measurement Rendering */}
          {measureRender && (
            <>
              {/* Shaded Measurement Bounding Box */}
              <rect
                x={measureRender.boxX}
                y={measureRender.boxY}
                width={measureRender.boxW}
                height={measureRender.boxH}
                fill={measureRender.isUp ? 'rgba(8, 153, 129, 0.16)' : 'rgba(242, 54, 69, 0.16)'}
                stroke={measureRender.isUp ? 'rgba(8, 153, 129, 0.75)' : 'rgba(242, 54, 69, 0.75)'}
                strokeWidth="1.5"
                strokeDasharray="4 3"
                rx="4"
              />
              {/* Connecting Line from Start to Current */}
              <line
                x1={measureRender.x1}
                y1={measureRender.y1}
                x2={measureRender.x2}
                y2={measureRender.y2}
                stroke={measureRender.isUp ? '#089981' : '#f23645'}
                strokeWidth="1.5"
              />
              {/* Start Point Circle */}
              <circle
                cx={measureRender.x1}
                cy={measureRender.y1}
                r="3.5"
                fill={measureRender.isUp ? '#089981' : '#f23645'}
                stroke="#0f172a"
                strokeWidth="1"
              />
              {/* End Point Circle */}
              <circle
                cx={measureRender.x2}
                cy={measureRender.y2}
                r="3.5"
                fill={measureRender.isUp ? '#089981' : '#f23645'}
                stroke="#0f172a"
                strokeWidth="1"
              />
            </>
          )}
        </svg>

        {/* Selected Drawing Floating Action Menu (Delete & Edit) */}
        {selectedDrawingId && (() => {
          const selDrawing = currentDrawings.find((d) => d.id === selectedDrawingId);
          if (!selDrawing) return null;

          let posX = 0;
          let posY = 0;
          if (selDrawing.type === 'line') {
            const p1 = projectDrawingPoint(selDrawing.p1);
            const p2 = projectDrawingPoint(selDrawing.p2);
            if (!p1 || !p2) return null;
            posX = (p1.x + p2.x) / 2;
            posY = Math.min(p1.y, p2.y) - 28;
          } else if (selDrawing.type === 'text') {
            const pt = projectDrawingPoint(selDrawing.p);
            if (!pt) return null;
            posX = pt.x + 10;
            posY = pt.y - 32;
          } else if (selDrawing.type === 'avwap') {
            const curData = dataLookupRef.current?.data || [];
            const pts = computeAVWAP(curData, selDrawing.anchorTime);
            const anchorPt = pts.length > 0 ? projectDrawingPoint(pts[0]) : null;
            if (!anchorPt) return null;
            posX = anchorPt.x + 8;
            posY = anchorPt.y - 32;
          }

          const containerW = chartContainerRef.current?.clientWidth || 600;
          const containerH = chartContainerRef.current?.clientHeight || 300;
          posX = Math.max(10, Math.min(posX - 24, containerW - 140));
          posY = Math.max(10, Math.min(posY, containerH - 35));

          return (
            <div
              style={{
                position: 'absolute',
                left: `${posX}px`,
                top: `${posY}px`,
                zIndex: 22,
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
                background: 'rgba(15, 23, 42, 0.95)',
                border: '1px solid rgba(255, 255, 255, 0.2)',
                borderRadius: '6px',
                padding: '2px 6px',
                boxShadow: '0 4px 12px rgba(0, 0, 0, 0.5)',
                pointerEvents: 'auto',
              }}
              onClick={(e) => e.stopPropagation()}
              onMouseDown={(e) => e.stopPropagation()}
            >
              {selDrawing.type === 'avwap' && (
                <>
                  <span style={{ fontSize: '10.5px', color: selDrawing.color || '#f59e0b', fontWeight: 700, padding: '0 4px' }}>
                    ⚓ {selDrawing.anchorTime}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      const colors = ['#f59e0b', '#38bdf8', '#c084fc', '#10b981', '#f43f5e'];
                      const curIdx = colors.indexOf(selDrawing.color || '#f59e0b');
                      const nextColor = colors[(curIdx + 1) % colors.length];
                      const curKey = symbol ? symbol.toUpperCase().trim() : 'DEFAULT';
                      const list = drawingsBySymbolRef.current[curKey] || [];
                      const updated = list.map((d) => (d.id === selDrawing.id ? { ...d, color: nextColor } : d));
                      setDrawingsBySymbol((prev) => ({ ...prev, [curKey]: updated }));
                      scheduleSaveDrawings(curKey, updated);
                      onDrawingsChange?.(updated);
                    }}
                    title="Change AVWAP color"
                    style={{
                      background: 'none',
                      border: 'none',
                      color: selDrawing.color || '#f59e0b',
                      cursor: 'pointer',
                      padding: '2px 4px',
                      fontSize: '11px',
                      display: 'flex',
                      alignItems: 'center',
                    }}
                  >
                    🎨
                  </button>
                </>
              )}
              {selDrawing.type === 'text' && (
                <button
                  type="button"
                  onClick={(e) => handleTextDoubleClick(e, selDrawing)}
                  title="Edit text (or double click)"
                  style={{
                    background: 'none',
                    border: 'none',
                    color: '#38bdf8',
                    cursor: 'pointer',
                    padding: '2px 4px',
                    fontSize: '11px',
                    display: 'flex',
                    alignItems: 'center',
                  }}
                >
                  ✏️
                </button>
              )}
              <button
                type="button"
                onClick={handleDeleteSelectedDrawing}
                title="Delete drawing (or press Delete/Backspace)"
                style={{
                  background: 'none',
                  border: 'none',
                  color: '#f87171',
                  cursor: 'pointer',
                  padding: '2px 4px',
                  fontSize: '12px',
                  display: 'flex',
                  alignItems: 'center',
                }}
              >
                🗑️
              </button>
            </div>
          );
        })()}

        {/* Inline Text Input Popover */}
        {textInputState && (
          <div
            style={{
              position: 'absolute',
              left: `${Math.max(10, Math.min(textInputState.x, (chartContainerRef.current?.clientWidth || 600) - 230))}px`,
              top: `${Math.max(10, Math.min(textInputState.y - 38, (chartContainerRef.current?.clientHeight || 300) - 50))}px`,
              zIndex: 25,
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              background: 'rgba(15, 23, 42, 0.95)',
              border: '1px solid #38bdf8',
              borderRadius: '6px',
              padding: '4px 6px',
              boxShadow: '0 8px 24px rgba(0, 0, 0, 0.6)',
              backdropFilter: 'blur(8px)',
              WebkitBackdropFilter: 'blur(8px)',
              pointerEvents: 'auto',
            }}
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
          >
            <input
              type="text"
              autoFocus
              value={textInputState.value}
              onChange={(e) => setTextInputState((prev) => prev ? { ...prev, value: e.target.value } : null)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  handleCommitText();
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  setTextInputState(null);
                  setActiveTool('none');
                }
              }}
              placeholder="Type note (e.g. Pivot)..."
              style={{
                background: 'rgba(255, 255, 255, 0.08)',
                border: '1px solid rgba(255, 255, 255, 0.2)',
                borderRadius: '4px',
                color: '#ffffff',
                padding: '3px 8px',
                fontSize: '12px',
                outline: 'none',
                width: '160px',
              }}
            />
            <button
              type="button"
              onClick={handleCommitText}
              title="Save text note (Enter)"
              style={{
                background: '#0284c7',
                border: 'none',
                color: '#ffffff',
                borderRadius: '4px',
                padding: '3px 8px',
                fontSize: '12px',
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              ✓
            </button>
            <button
              type="button"
              onClick={() => {
                setTextInputState(null);
                setActiveTool('none');
              }}
              title="Cancel (Esc)"
              style={{
                background: 'transparent',
                border: 'none',
                color: '#94a3b8',
                borderRadius: '4px',
                padding: '3px 6px',
                fontSize: '12px',
                cursor: 'pointer',
              }}
            >
              ✕
            </button>
          </div>
        )}

        {/* Floating Measurement Stat Pill */}
        {measureRender && (
          <div
            style={{
              position: 'absolute',
              left: `${Math.max(10, Math.min((measureRender.x1 + measureRender.x2) / 2 - 110, (chartContainerRef.current?.clientWidth || 600) - 240))}px`,
              top: `${measureRender.isUp ? Math.max(10, measureRender.boxY - 32) : Math.min((chartContainerRef.current?.clientHeight || 280) - 38, measureRender.boxY + measureRender.boxH + 8)}px`,
              zIndex: 8,
              background: measureRender.isUp ? 'rgba(6, 78, 59, 0.94)' : 'rgba(127, 29, 29, 0.94)',
              border: `1px solid ${measureRender.isUp ? '#089981' : '#f23645'}`,
              backdropFilter: 'blur(8px)',
              WebkitBackdropFilter: 'blur(8px)',
              borderRadius: '6px',
              padding: '4px 10px',
              color: '#ffffff',
              boxShadow: '0 4px 16px rgba(0, 0, 0, 0.45)',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
              fontSize: '11.5px',
              fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
              fontVariantNumeric: 'tabular-nums',
              pointerEvents: measureRender.isPinned ? 'auto' : 'none',
              userSelect: 'none',
              whiteSpace: 'nowrap',
            }}
          >
            <span style={{ fontWeight: 700, color: measureRender.isUp ? '#34d399' : '#fca5a5' }}>
              {measureRender.sign}{measureRender.deltaPrice.toFixed(2)} ({measureRender.sign}{measureRender.deltaPct.toFixed(2)}%)
            </span>
            <span style={{ color: 'rgba(255, 255, 255, 0.5)' }}>|</span>
            <span style={{ color: '#e2e8f0', fontWeight: 500 }}>
              {measureRender.barsCount} bar{measureRender.barsCount > 1 ? 's' : ''}{measureRender.daysCount > 0 ? ` (${measureRender.daysCount}d)` : ''}
            </span>
            {measureRender.totalVolume > 0 && (
              <>
                <span style={{ color: 'rgba(255, 255, 255, 0.5)' }}>|</span>
                <span style={{ color: '#38bdf8', fontWeight: 600 }}>
                  Vol {formatVolume(measureRender.totalVolume)}
                </span>
              </>
            )}
            {measureRender.isPinned && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setMeasureState(null);
                }}
                title="Close measurement (or press Esc)"
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'rgba(255, 255, 255, 0.7)',
                  cursor: 'pointer',
                  padding: '0 0 0 4px',
                  fontSize: '12px',
                  lineHeight: 1,
                  display: 'flex',
                  alignItems: 'center',
                }}
              >
                ✕
              </button>
            )}
          </div>
        )}

        {/* Floating Earnings Hover Tooltip Popover */}
        {hoveredEarnings && (
          <div
            style={{
              position: 'absolute',
              left: `${Math.max(10, Math.min(hoveredEarnings.x - 90, (chartContainerRef.current?.clientWidth || 600) - 220))}px`,
              bottom: `${(chartContainerRef.current?.clientHeight || 280) - hoveredEarnings.y + 16}px`,
              zIndex: 35,
              background: 'rgba(15, 23, 42, 0.96)',
              border: `1px solid ${hoveredEarnings.record.surprise_pct > 0 ? '#10b981' : (hoveredEarnings.record.surprise_pct < 0 ? '#ef4444' : '#38bdf8')}`,
              borderRadius: '6px',
              padding: '8px 12px',
              boxShadow: '0 8px 24px rgba(0, 0, 0, 0.65)',
              backdropFilter: 'blur(8px)',
              WebkitBackdropFilter: 'blur(8px)',
              color: '#ffffff',
              fontSize: '12px',
              minWidth: '180px',
              pointerEvents: 'none',
              userSelect: 'none',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px', borderBottom: '1px solid rgba(255, 255, 255, 0.1)', paddingBottom: '4px' }}>
              <span style={{ fontWeight: 700, display: 'flex', alignItems: 'center', gap: '5px', color: '#f8fafc' }}>
                <span style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: '16px',
                  height: '16px',
                  borderRadius: '50%',
                  background: hoveredEarnings.record.surprise_pct > 0 ? '#064e3b' : (hoveredEarnings.record.surprise_pct < 0 ? '#450a0a' : '#0c4a6e'),
                  color: hoveredEarnings.record.surprise_pct > 0 ? '#34d399' : (hoveredEarnings.record.surprise_pct < 0 ? '#fca5a5' : '#7dd3fc'),
                  fontSize: '9.5px',
                  fontWeight: 800
                }}>E</span>
                {hoveredEarnings.record.eps_actual !== null ? 'Earnings Report' : 'Upcoming Earnings'}
              </span>
              {hoveredEarnings.record.time_of_day && (
                <span style={{ fontSize: '10px', color: 'rgba(255, 255, 255, 0.6)', textTransform: 'uppercase', fontWeight: 600 }}>
                  {hoveredEarnings.record.time_of_day === 'amc' ? 'After Close' : (hoveredEarnings.record.time_of_day === 'bmo' ? 'Pre-Market' : hoveredEarnings.record.time_of_day)}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', fontSize: '11.5px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', color: '#cbd5e1' }}>
                <span>Date:</span>
                <span style={{ fontWeight: 600, color: '#ffffff' }}>{hoveredEarnings.record.date}</span>
              </div>
              {hoveredEarnings.record.eps_actual !== null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', color: '#cbd5e1' }}>
                  <span>Reported EPS:</span>
                  <span style={{ fontWeight: 700, color: '#ffffff' }}>${hoveredEarnings.record.eps_actual.toFixed(2)}</span>
                </div>
              )}
              {hoveredEarnings.record.eps_estimate !== null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', color: '#cbd5e1' }}>
                  <span>Consensus Est:</span>
                  <span style={{ fontWeight: 500, color: 'rgba(255, 255, 255, 0.7)' }}>${hoveredEarnings.record.eps_estimate.toFixed(2)}</span>
                </div>
              )}
              {hoveredEarnings.record.surprise_pct !== null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '2px', paddingTop: '3px', borderTop: '1px dashed rgba(255, 255, 255, 0.1)' }}>
                  <span>Surprise:</span>
                  <span style={{
                    fontWeight: 700,
                    color: hoveredEarnings.record.surprise_pct > 0 ? '#34d399' : (hoveredEarnings.record.surprise_pct < 0 ? '#f87171' : '#cbd5e1')
                  }}>
                    {hoveredEarnings.record.surprise_pct > 0 ? '+' : ''}{hoveredEarnings.record.surprise_pct.toFixed(2)}%
                    {hoveredEarnings.record.surprise_pct > 0 ? ' (Beat)' : (hoveredEarnings.record.surprise_pct < 0 ? ' (Miss)' : '')}
                  </span>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Stan Weinstein Mansfield Yearly Bar Chart Thumbnail (Overhead Supply Check) */}
        <MansfieldYearlyThumbnail
          data={chartData}
          symbol={symbol}
          asOfDate={asOfDate}
          currentPrice={asOfIdxRef.current >= 0 && chartData[asOfIdxRef.current]?.close ? chartData[asOfIdxRef.current].close : (chartData[chartData.length - 1]?.close ?? null)}
          isVisible={showMansfieldYearly}
          bottom="30px"
        />

        {/* Panel divider separating Volume panel from RS panel, aligned flush with the top of Yearly Thumbnail */}
        {showRsLine && (
          <div
            style={{
              position: 'absolute',
              bottom: `${30 + (MANSFIELD_THUMBNAIL_HEIGHT || 58)}px`,
              left: showMansfieldYearly ? '132px' : '0px',
              right: '0px',
              height: '1px',
              background: 'rgba(255, 255, 255, 0.12)',
              pointerEvents: 'none',
              zIndex: 6,
            }}
          />
        )}
      </div>

      <div
        ref={chartContainerRef}
        style={{
          width: '100%',
          height: '100%',
          flex: 1,
          position: 'relative',
        }}
      />
    </div>
  );
});

export default CandlestickChart;

