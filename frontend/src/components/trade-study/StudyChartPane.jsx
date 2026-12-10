import React, { useEffect, useRef, useMemo } from 'react';
import {
  createChart,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  createSeriesMarkers,
  CrosshairMode,
  PriceScaleMode,
  LineStyle,
} from 'lightweight-charts';

function computeEMA(bars, period) {
  if (!bars || bars.length < period) return [];
  const k = 2 / (period + 1);
  const out = [];
  let ema = 0;
  for (let i = 0; i < bars.length; i++) {
    const close = Number(bars[i].close);
    if (i < period) {
      ema += close;
      if (i === period - 1) {
        ema /= period;
        out.push({ time: bars[i]._time, value: Number(ema.toFixed(4)) });
      }
    } else {
      ema = close * k + ema * (1 - k);
      out.push({ time: bars[i]._time, value: Number(ema.toFixed(4)) });
    }
  }
  return out;
}

function computeSMA(bars, period) {
  if (!bars || bars.length < period) return [];
  const out = [];
  let sum = 0;
  for (let i = 0; i < bars.length; i++) {
    sum += Number(bars[i].close);
    if (i >= period) sum -= Number(bars[i - period].close);
    if (i >= period - 1) {
      out.push({ time: bars[i]._time, value: Number((sum / period).toFixed(4)) });
    }
  }
  return out;
}

function computeSessionVWAP(bars) {
  if (!bars || !bars.length) return [];
  const out = [];
  let curDate = null;
  let cumPV = 0;
  let cumVol = 0;
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];
    if (b.date !== curDate) {
      curDate = b.date;
      cumPV = 0;
      cumVol = 0;
    }
    const typical = (Number(b.high) + Number(b.low) + Number(b.close)) / 3;
    const vol = Number(b.volume || 0);
    cumPV += typical * vol;
    cumVol += vol;
    if (cumVol > 0) {
      out.push({ time: b._time, value: Number((cumPV / cumVol).toFixed(4)) });
    }
  }
  return out;
}

function parseEntryTimeMinutes(timeStr) {
  if (!timeStr) return 9 * 60 + 30;
  const parts = String(timeStr).trim().split(':');
  const h = parseInt(parts[0], 10);
  const m = parseInt(parts[1] || '0', 10);
  if (Number.isNaN(h) || Number.isNaN(m)) return 9 * 60 + 30;
  return h * 60 + m;
}

function findAnchorIndex(bars, isIntraday, targetDate, targetTime) {
  if (!bars.length || !targetDate) return -1;
  if (!isIntraday) {
    let idx = bars.findIndex((b) => b.date === targetDate);
    if (idx !== -1) return idx;
    // Closest preceding or next bar
    idx = bars.findIndex((b) => b.date >= targetDate);
    return idx !== -1 ? idx : bars.length - 1;
  }

  const targetMins = parseEntryTimeMinutes(targetTime);
  const sameDayIndices = [];
  for (let i = 0; i < bars.length; i++) {
    if (bars[i].date === targetDate) sameDayIndices.push(i);
  }
  if (sameDayIndices.length > 0) {
    let bestIdx = sameDayIndices[0];
    let bestDiff = Infinity;
    for (const idx of sameDayIndices) {
      const tsEt = bars[idx].ts_et || '';
      const timePart = tsEt.split(' ')[1] || '09:30';
      const barMins = parseEntryTimeMinutes(timePart);
      const diff = Math.abs(barMins - targetMins);
      if (diff < bestDiff) {
        bestDiff = diff;
        bestIdx = idx;
      }
    }
    return bestIdx;
  }

  const nextIdx = bars.findIndex((b) => b.date >= targetDate);
  return nextIdx !== -1 ? nextIdx : bars.length - 1;
}

export default function StudyChartPane({
  title = 'Daily',
  timeframe = 'daily', // 'daily' | '30m' | '5m'
  symbol = '',
  bars = [],
  source = '',
  loading = false,
  error = null,
  needsAlpacaKey = false,
  onOpenAlpacaConfig = null,
  onRefresh = null,
  trade = null,
  isBenchmark = false,
  blindReplay = false,
  showStop = true,
  showAdds = true,
  showTrims = true,
  showExits = true,
}) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const isIntraday = timeframe !== 'daily';

  const normalizedBars = useMemo(() => {
    if (!Array.isArray(bars) || !bars.length) return [];
    const seen = new Set();
    const mapped = [];
    for (const b of bars) {
      const t = isIntraday ? Number(b.time) : String(b.date || '').slice(0, 10);
      if (!t || seen.has(t)) continue;
      seen.add(t);
      mapped.push({ ...b, _time: t });
    }
    mapped.sort((a, b) => (a._time < b._time ? -1 : a._time > b._time ? 1 : 0));

    if (blindReplay && trade?.entry_date) {
      const anchorIdx = findAnchorIndex(mapped, isIntraday, trade.entry_date, trade.entry_time);
      if (anchorIdx >= 0) {
        return mapped.slice(0, anchorIdx + 1);
      }
    }
    return mapped;
  }, [bars, isIntraday, blindReplay, trade?.entry_date, trade?.entry_time]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    if (chartRef.current) {
      chartRef.current.remove();
      chartRef.current = null;
    }

    if (!normalizedBars.length) return;

    const chart = createChart(container, {
      width: container.clientWidth || 400,
      height: container.clientHeight || 260,
      layout: {
        background: { type: 'solid', color: '#0b1120' },
        textColor: '#94a3b8',
        fontSize: 11,
        fontFamily: 'Inter, system-ui, -apple-system, sans-serif',
      },
      grid: {
        vertLines: { color: 'rgba(148, 163, 184, 0.06)' },
        horzLines: { color: 'rgba(148, 163, 184, 0.06)' },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
      },
      timeScale: {
        borderColor: 'rgba(148, 163, 184, 0.14)',
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: 6,
      },
      rightPriceScale: {
        borderColor: 'rgba(148, 163, 184, 0.14)',
        autoScale: true,
        mode: isIntraday ? PriceScaleMode.Normal : PriceScaleMode.Logarithmic,
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
    });
    chartRef.current = chart;

    // Candlesticks
    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#10b981',
      downColor: '#f43f5e',
      borderVisible: false,
      wickUpColor: '#10b981',
      wickDownColor: '#f43f5e',
      priceLineVisible: false,
      lastValueVisible: false,
    });
    candleSeries.setData(
      normalizedBars.map((b) => ({
        time: b._time,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
      }))
    );

    // Volume histogram
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    volumeSeries.setData(
      normalizedBars.map((b) => ({
        time: b._time,
        value: Number(b.volume || 0),
        color:
          Number(b.close) >= Number(b.open)
            ? 'rgba(16, 185, 129, 0.28)'
            : 'rgba(244, 63, 94, 0.28)',
      }))
    );

    // Moving Averages (30% transparency, matching CandlestickChart palette)
    const ema10 = computeEMA(normalizedBars, 10);
    if (ema10.length) {
      const s10 = chart.addSeries(LineSeries, {
        color: 'rgba(255, 82, 82, 0.7)',
        lineWidth: 1.5,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      s10.setData(ema10);
    }

    const ema20 = computeEMA(normalizedBars, 20);
    if (ema20.length) {
      const s20 = chart.addSeries(LineSeries, {
        color: 'rgba(41, 182, 246, 0.7)',
        lineWidth: 1.5,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      s20.setData(ema20);
    }

    if (!isIntraday) {
      const sma50 = computeSMA(normalizedBars, 50);
      if (sma50.length) {
        const s50 = chart.addSeries(LineSeries, {
          color: 'rgba(255, 215, 64, 0.7)',
          lineWidth: 1.5,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        s50.setData(sma50);
      }
    } else if (timeframe === '5m') {
      const vwap = computeSessionVWAP(normalizedBars);
      if (vwap.length) {
        const svwap = chart.addSeries(LineSeries, {
          color: '#e879f9',
          lineWidth: 1.5,
          lineStyle: LineStyle.Dotted,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        svwap.setData(vwap);
      }
    }

    // Entry / Stop / Exit markers & price lines (only when viewing the trade's own ticker)
    const markers = [];
    let anchorIdx = -1;

    if (trade?.entry_date) {
      anchorIdx = findAnchorIndex(
        normalizedBars,
        isIntraday,
        trade.entry_date,
        trade.entry_time
      );

      if (anchorIdx >= 0) {
        const isShort = trade.direction === 'SHORT';
        markers.push({
          time: normalizedBars[anchorIdx]._time,
          position: isShort ? 'aboveBar' : 'belowBar',
          color: isShort ? '#f43f5e' : '#10b981',
          shape: isShort ? 'arrowDown' : 'arrowUp',
          text: isBenchmark ? 'ENTRY DAY' : 'ENTRY',
        });
      }

      if (!isBenchmark) {
        if (trade.entry_price) {
          candleSeries.createPriceLine({
            price: Number(trade.entry_price),
            color: '#38bdf8',
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: 'ENTRY',
          });
        }
        if (showStop && trade.stop_price) {
          candleSeries.createPriceLine({
            price: Number(trade.stop_price),
            color: '#f43f5e',
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: 'STOP',
          });
        }
        if (showExits && trade.exit_price) {
          candleSeries.createPriceLine({
            price: Number(trade.exit_price),
            color: '#10b981',
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: true,
            title: 'EXIT',
          });
        }

        // Opening Range High/Low on 5m chart for entry_date
        if (timeframe === '5m') {
          const firstEntryBar = normalizedBars.find((b) => b.date === trade.entry_date);
          if (firstEntryBar) {
            candleSeries.createPriceLine({
              price: Number(firstEntryBar.high),
              color: 'rgba(250, 204, 21, 0.5)',
              lineWidth: 1,
              lineStyle: LineStyle.SparseDotted,
              axisLabelVisible: false,
              title: 'ORH',
            });
            candleSeries.createPriceLine({
              price: Number(firstEntryBar.low),
              color: 'rgba(250, 204, 21, 0.35)',
              lineWidth: 1,
              lineStyle: LineStyle.SparseDotted,
              axisLabelVisible: false,
              title: 'ORL',
            });
          }
        }

        // Exit marker from exit_date
        if (showExits && trade.exit_date) {
          const exitIdx = findAnchorIndex(normalizedBars, isIntraday, trade.exit_date, '15:55');
          if (exitIdx >= 0 && (!blindReplay || exitIdx <= anchorIdx)) {
            markers.push({
              time: normalizedBars[exitIdx]._time,
              position: trade.direction === 'SHORT' ? 'belowBar' : 'aboveBar',
              color: '#f59e0b',
              shape: 'circle',
              text: 'EXIT',
            });
          }
        }

        // Additional executions (ADD / TRIM / EXIT)
        if (Array.isArray(trade.executions)) {
          for (const ex of trade.executions) {
            const exType = (ex.type || '').toUpperCase();
            if (exType === 'ADD' && !showAdds) continue;
            if (exType === 'TRIM' && !showTrims) continue;
            if (exType === 'EXIT' && !showExits) continue;
            if (exType === 'ENTRY') continue;

            const exIdx = findAnchorIndex(
              normalizedBars,
              isIntraday,
              ex.date || trade.entry_date,
              ex.time || ''
            );
            if (exIdx >= 0) {
              const colorMap = { ADD: '#10b981', TRIM: '#f59e0b', EXIT: '#f43f5e' };
              markers.push({
                time: normalizedBars[exIdx]._time,
                position: exType === 'ADD' ? 'belowBar' : 'aboveBar',
                color: colorMap[exType] || '#38bdf8',
                shape: 'circle',
                text: exType,
              });
            }
          }
        }
      }
    }

    if (markers.length) {
      markers.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
      createSeriesMarkers(candleSeries, markers);
    }

    // Smart initial zoom centered around entry bar
    const total = normalizedBars.length;
    if (anchorIdx >= 0) {
      if (timeframe === 'daily') {
        const from = Math.max(0, anchorIdx - 65);
        const to = Math.min(total - 1 + 4, anchorIdx + 35);
        chart.timeScale().setVisibleLogicalRange({ from, to });
      } else if (timeframe === '30m') {
        const from = Math.max(0, anchorIdx - 65);
        const to = Math.min(total - 1 + 4, anchorIdx + 35);
        chart.timeScale().setVisibleLogicalRange({ from, to });
      } else {
        // 5m: focus tightly on entry day (-1 session to +1 session)
        const from = Math.max(0, anchorIdx - 45);
        const to = Math.min(total - 1 + 4, anchorIdx + 55);
        chart.timeScale().setVisibleLogicalRange({ from, to });
      }
    } else {
      chart.timeScale().fitContent();
    }

    const ro = new ResizeObserver((entries) => {
      if (!chartRef.current || !entries.length) return;
      const { width, height } = entries[0].contentRect;
      if (width > 0 && height > 0) {
        chartRef.current.applyOptions({ width, height });
      }
    });
    ro.observe(container);

    return () => {
      ro.disconnect();
      if (chartRef.current) {
        chartRef.current.remove();
        chartRef.current = null;
      }
    };
  }, [
    normalizedBars,
    timeframe,
    isIntraday,
    trade,
    isBenchmark,
    blindReplay,
    showStop,
    showAdds,
    showTrims,
    showExits,
  ]);

  const sourceLabel =
    source === 'alpaca_sip'
      ? 'Alpaca SIP'
      : source === 'duckdb'
      ? 'Local DB'
      : source === 'yfinance'
      ? 'yfinance'
      : '';

  return (
    <div className="ts-chart-pane">
      <div className="ts-chart-pane-header">
        <div className="ts-chart-pane-title">
          <span className="ts-pane-tf-badge">{title}</span>
          <span className="ts-pane-symbol">{symbol}</span>
          {timeframe === '5m' && (
            <span className="ts-pane-legend">
              <span style={{ color: '#FF5252' }}>10E</span>
              <span style={{ color: '#29B6F6' }}>20E</span>
              <span style={{ color: '#e879f9' }}>VWAP</span>
              <span style={{ color: '#facc15' }}>OR</span>
            </span>
          )}
          {timeframe === '30m' && (
            <span className="ts-pane-legend">
              <span style={{ color: '#FF5252' }}>10E</span>
              <span style={{ color: '#29B6F6' }}>20E</span>
            </span>
          )}
          {timeframe === 'daily' && (
            <span className="ts-pane-legend">
              <span style={{ color: '#FF5252' }}>10E</span>
              <span style={{ color: '#29B6F6' }}>20E</span>
              <span style={{ color: '#FFD740' }}>50S</span>
            </span>
          )}
        </div>
        <div className="ts-chart-pane-meta">
          {sourceLabel && <span className="ts-source-pill">{sourceLabel}</span>}
          {isIntraday && onRefresh && (
            <button
              className="ts-icon-btn"
              onClick={onRefresh}
              title={`Refetch ${title} bars`}
            >
              ↻
            </button>
          )}
        </div>
      </div>

      <div className="ts-chart-canvas-wrap">
        {loading && (
          <div className="ts-chart-overlay-msg">Loading {title} bars...</div>
        )}
        {!loading && !normalizedBars.length && (
          <div className="ts-chart-overlay-msg ts-chart-empty">
            <div>No {title} bars available for {symbol}.</div>
            {needsAlpacaKey && onOpenAlpacaConfig ? (
              <button className="ts-btn-primary ts-btn-sm" onClick={onOpenAlpacaConfig}>
                Configure Free Alpaca Key (7+ yrs SIP)
              </button>
            ) : error ? (
              <div className="ts-chart-err-detail">{error}</div>
            ) : null}
          </div>
        )}
        <div ref={containerRef} className="ts-chart-canvas" />
      </div>
    </div>
  );
}
