import React, { useEffect, useRef, useState, useMemo } from 'react';
import {
  createChart,
  CandlestickSeries,
  LineSeries,
  HistogramSeries,
  CrosshairMode
} from 'lightweight-charts';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

// Module-level cache to make page flipping & timeframe toggles instant
const miniPriceCache = new Map();

function calcEMA(bars, period) {
  if (!bars || bars.length < period) return [];
  const k = 2 / (period + 1);
  let sum = 0;
  for (let i = 0; i < period; i++) sum += bars[i].close;
  let ema = sum / period;
  const out = [{ time: bars[period - 1].time, value: ema }];
  for (let i = period; i < bars.length; i++) {
    ema = bars[i].close * k + ema * (1 - k);
    out.push({ time: bars[i].time, value: ema });
  }
  return out;
}

function calcSMA(bars, period) {
  if (!bars || bars.length < period) return [];
  let sum = 0;
  const out = [];
  for (let i = 0; i < bars.length; i++) {
    sum += bars[i].close;
    if (i >= period) sum -= bars[i - period].close;
    if (i >= period - 1) {
      out.push({ time: bars[i].time, value: sum / period });
    }
  }
  return out;
}

function formatDollarVol(val) {
  if (val == null || Number.isNaN(Number(val)) || Number(val) <= 0) return null;
  const n = Number(val);
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${Math.round(n / 1e6)}M`;
  return `$${Math.round(n / 1e3)}K`;
}

function MiniStockChartCard({
  stock,
  rank,
  timeframe,
  asOfDate,
  chartHeight,
  isInWatchlist,
  onToggleWatchlist,
  onSelectStock,
  onTagTheme
}) {
  const containerRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [bars, setBars] = useState([]);

  useEffect(() => {
    let active = true;
    const sym = stock.symbol;
    const limit = timeframe === 'weekly' ? 140 : 180;
    const cacheKey = `${sym}_${timeframe}_${limit}`;

    const load = async () => {
      if (miniPriceCache.has(cacheKey)) {
        if (active) {
          setBars(miniPriceCache.get(cacheKey));
          setLoading(false);
          setError(null);
        }
        return;
      }

      setLoading(true);
      setError(null);
      try {
        const res = await fetch(`${API_BASE}/api/stocks/${encodeURIComponent(sym)}/prices?limit=${limit}&timeframe=${timeframe}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const raw = await res.json();
        const normalized = (Array.isArray(raw) ? raw : [])
          .filter(r => r && (r.time || r.date) && r.open != null && r.high != null && r.low != null && r.close != null)
          .map(r => ({
            time: String(r.time || r.date).slice(0, 10),
            open: Number(r.open),
            high: Number(r.high),
            low: Number(r.low),
            close: Number(r.close),
            volume: Number(r.volume || 0)
          }))
          .sort((a, b) => a.time.localeCompare(b.time));

        // Deduplicate dates just in case
        const deduped = [];
        const seen = new Set();
        for (const b of normalized) {
          if (!seen.has(b.time)) {
            seen.add(b.time);
            deduped.push(b);
          }
        }
        miniPriceCache.set(cacheKey, deduped);
        if (active) {
          setBars(deduped);
          setLoading(false);
        }
      } catch (err) {
        if (active) {
          setError(err.message || 'Failed to load chart');
          setLoading(false);
        }
      }
    };

    load();
    return () => { active = false; };
  }, [stock.symbol, timeframe]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || loading || error || bars.length === 0) return;

    // Respect asOfDate (zero lookahead when inspecting historical dates)
    const slicedAll = asOfDate ? bars.filter(b => b.time <= asOfDate) : bars;
    if (slicedAll.length === 0) return;

    const visibleCount = timeframe === 'weekly' ? 65 : 85;
    const displayBars = slicedAll.slice(-visibleCount);
    const firstVisibleTime = displayBars[0].time;

    const emaFastPeriod = timeframe === 'weekly' ? 10 : 9;
    const emaMedPeriod = timeframe === 'weekly' ? 20 : 21;
    const smaSlowPeriod = timeframe === 'weekly' ? 40 : 50;

    const emaFast = calcEMA(slicedAll, emaFastPeriod).filter(p => p.time >= firstVisibleTime);
    const emaMed = calcEMA(slicedAll, emaMedPeriod).filter(p => p.time >= firstVisibleTime);
    const smaSlow = calcSMA(slicedAll, smaSlowPeriod).filter(p => p.time >= firstVisibleTime);

    const chart = createChart(el, {
      width: el.clientWidth || 300,
      height: chartHeight,
      layout: {
        background: { color: '#0b101d' },
        textColor: '#94a3b8',
        fontSize: 10
      },
      grid: {
        vertLines: { color: 'rgba(255, 255, 255, 0.03)' },
        horzLines: { color: 'rgba(255, 255, 255, 0.04)' }
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: 'rgba(148, 163, 184, 0.35)', width: 1, style: 2, labelVisible: false },
        horzLine: { color: 'rgba(148, 163, 184, 0.35)', width: 1, style: 2 }
      },
      rightPriceScale: {
        borderColor: 'rgba(255, 255, 255, 0.08)',
        scaleMargins: { top: 0.06, bottom: 0.22 }
      },
      timeScale: {
        borderColor: 'rgba(255, 255, 255, 0.08)',
        timeVisible: false,
        rightOffset: 3,
        barSpacing: timeframe === 'weekly' ? 4.5 : 3.5
      },
      handleScroll: false,
      handleScale: false
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#10b981',
      downColor: '#f43f5e',
      borderVisible: false,
      wickUpColor: '#10b981',
      wickDownColor: '#f43f5e',
      priceLineVisible: false
    });
    candleSeries.setData(displayBars);

    const volSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
      priceLineVisible: false,
      lastValueVisible: false
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 }
    });
    volSeries.setData(
      displayBars.map(b => ({
        time: b.time,
        value: b.volume,
        color: b.close >= b.open ? 'rgba(16, 185, 129, 0.32)' : 'rgba(244, 63, 94, 0.32)'
      }))
    );

    if (emaFast.length > 0) {
      const sFast = chart.addSeries(LineSeries, {
        color: 'rgba(56, 189, 248, 0.7)',
        lineWidth: 1.25,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false
      });
      sFast.setData(emaFast);
    }

    if (emaMed.length > 0) {
      const sMed = chart.addSeries(LineSeries, {
        color: 'rgba(245, 158, 11, 0.7)',
        lineWidth: 1.25,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false
      });
      sMed.setData(emaMed);
    }

    if (smaSlow.length > 0) {
      const sSlow = chart.addSeries(LineSeries, {
        color: 'rgba(255, 215, 64, 0.7)',
        lineWidth: 1.25,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false
      });
      sSlow.setData(smaSlow);
    }

    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => {
      if (el && el.clientWidth > 0) {
        chart.applyOptions({ width: el.clientWidth });
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
    };
  }, [bars, loading, error, timeframe, asOfDate, chartHeight]);

  const chg = Number(stock.change_pct || 0);
  const ret1m = stock.ret_1m != null ? Number(stock.ret_1m) : null;
  const dvolStr = formatDollarVol(stock.dollar_vol_50d_ma);

  return (
    <div
      style={{
        background: '#0b101d',
        border: rank === 1 ? '1px solid rgba(245, 158, 11, 0.5)' : '1px solid var(--border-color)',
        borderRadius: '8px',
        overflow: 'hidden',
        display: 'flex',
        flexDirection: 'column',
        transition: 'border-color 0.15s ease'
      }}
    >
      {/* Card Header */}
      <div
        onClick={() => onSelectStock(stock.symbol)}
        style={{
          padding: '6px 9px',
          background: 'rgba(255,255,255,0.025)',
          borderBottom: '1px solid rgba(255,255,255,0.06)',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: '6px',
          cursor: 'pointer'
        }}
        title={`Click to open full chart for ${stock.symbol} (${stock.name || ''})`}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '5px', minWidth: 0 }}>
          <span
            style={{
              fontSize: '9.5px',
              fontWeight: 700,
              fontFamily: 'var(--font-mono)',
              padding: '1px 4px',
              borderRadius: '3px',
              background: rank === 1 ? 'rgba(245, 158, 11, 0.22)' : 'rgba(255,255,255,0.06)',
              color: rank === 1 ? '#fbbf24' : 'var(--text-muted)',
              flexShrink: 0
            }}
          >
            #{rank}
          </span>
          <span style={{ fontWeight: 800, fontSize: '12.5px', color: '#f8fafc', letterSpacing: '0.02em' }}>
            {stock.symbol}
          </span>
          <span
            style={{
              fontSize: '10.5px',
              fontWeight: 700,
              fontFamily: 'var(--font-mono)',
              color: chg > 0 ? '#10b981' : chg < 0 ? '#f43f5e' : 'var(--text-secondary)'
            }}
          >
            {chg > 0 ? `+${chg.toFixed(1)}%` : `${chg.toFixed(1)}%`}
          </span>
          {stock.theme && (
            <span
              style={{
                fontSize: '9.5px',
                color: '#34d399',
                background: 'rgba(16, 185, 129, 0.12)',
                border: '1px solid rgba(16, 185, 129, 0.28)',
                borderRadius: '4px',
                padding: '0 4px',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                maxWidth: '95px'
              }}
              title={stock.themes?.join(', ') || stock.theme}
            >
              {stock.theme}
            </span>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
          <span
            style={{
              fontSize: '10px',
              fontFamily: 'var(--font-mono)',
              color: 'var(--text-secondary)'
            }}
            title="RS Rank · 1M Return · ADR · 50d Avg $Vol"
          >
            RS <strong style={{ color: stock.rs_rank >= 95 ? '#fbbf24' : '#34d399' }}>{stock.rs_rank ?? '-'}</strong>
            {ret1m != null && (
              <>
                {' · '}
                <span style={{ color: ret1m >= 0 ? '#34d399' : '#fb7185' }}>
                  1M {ret1m >= 0 ? `+${Math.round(ret1m)}%` : `${Math.round(ret1m)}%`}
                </span>
              </>
            )}
            {stock.adr_20d > 0 && ` · ${Number(stock.adr_20d).toFixed(1)}%`}
            {dvolStr && ` · ${dvolStr}`}
          </span>

          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onTagTheme(stock.symbol);
            }}
            style={{
              background: 'transparent',
              border: 'none',
              cursor: 'pointer',
              padding: '0 2px',
              fontSize: '11px',
              opacity: stock.theme ? 0.6 : 0.95
            }}
            title={`Tag ${stock.symbol} to a theme`}
          >
            🏷️
          </button>

          <button
            type="button"
            onClick={(e) => onToggleWatchlist(stock.symbol, e)}
            style={{
              background: 'transparent',
              border: 'none',
              cursor: 'pointer',
              padding: '0 2px',
              fontSize: '13px',
              color: isInWatchlist ? '#f59e0b' : 'var(--text-muted)'
            }}
            title={isInWatchlist ? 'Remove from Watchlist' : 'Add to Watchlist'}
          >
            {isInWatchlist ? '★' : '☆'}
          </button>
        </div>
      </div>

      {/* Chart Canvas */}
      <div
        onClick={() => onSelectStock(stock.symbol)}
        style={{ position: 'relative', height: `${chartHeight}px`, cursor: 'pointer' }}
      >
        {loading && (
          <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '11px', color: 'var(--text-muted)' }}>
            Loading {stock.symbol}...
          </div>
        )}
        {error && !loading && (
          <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '11px', color: '#f43f5e' }}>
            {error}
          </div>
        )}
        <div ref={containerRef} style={{ width: '100%', height: '100%' }} />
      </div>
    </div>
  );
}

export default function ThemeChartGrid({
  stocks = [],
  asOfDate = null,
  activeWatchlistSymbols = new Set(),
  onToggleWatchlist = () => {},
  onSelectStock = () => {},
  onTagTheme = () => {}
}) {
  const [gridLayout, setGridLayout] = useState('3x3'); // '2x2' | '3x3'
  const [timeframe, setTimeframe] = useState('daily'); // 'daily' | 'weekly'
  const [page, setPage] = useState(0);

  const pageSize = gridLayout === '2x2' ? 4 : 9;
  const cols = gridLayout === '2x2' ? 2 : 3;
  const chartHeight = gridLayout === '2x2' ? 235 : 175;

  const totalPages = Math.max(1, Math.ceil(stocks.length / pageSize));

  // Reset to page 0 when stock list or layout changes
  useEffect(() => {
    setPage(0);
  }, [stocks.length, gridLayout, stocks[0]?.symbol]);

  const safePage = Math.min(page, totalPages - 1);
  const pageStocks = useMemo(() => {
    const start = safePage * pageSize;
    return stocks.slice(start, start + pageSize);
  }, [stocks, safePage, pageSize]);

  return (
    <div style={{ padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
      {/* Grid Controls Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {/* Grid Size Toggle */}
          <div style={{ display: 'flex', background: 'rgba(255,255,255,0.04)', borderRadius: '6px', padding: '2px', border: '1px solid var(--border-color)' }}>
            {['2x2', '3x3'].map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setGridLayout(mode)}
                style={{
                  padding: '3px 9px',
                  fontSize: '11px',
                  fontWeight: 600,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: gridLayout === mode ? '#10b981' : 'transparent',
                  color: gridLayout === mode ? '#022c22' : 'var(--text-secondary)'
                }}
              >
                {mode.toUpperCase()}
              </button>
            ))}
          </div>

          {/* Timeframe Toggle */}
          <div style={{ display: 'flex', background: 'rgba(255,255,255,0.04)', borderRadius: '6px', padding: '2px', border: '1px solid var(--border-color)' }}>
            {[
              { id: 'daily', label: 'Daily' },
              { id: 'weekly', label: 'Weekly' }
            ].map((tf) => (
              <button
                key={tf.id}
                type="button"
                onClick={() => setTimeframe(tf.id)}
                style={{
                  padding: '3px 9px',
                  fontSize: '11px',
                  fontWeight: 600,
                  borderRadius: '4px',
                  border: 'none',
                  cursor: 'pointer',
                  background: timeframe === tf.id ? '#38bdf8' : 'transparent',
                  color: timeframe === tf.id ? '#082f49' : 'var(--text-secondary)'
                }}
              >
                {tf.label}
              </button>
            ))}
          </div>

          {/* EMA Legend */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '10.5px', color: 'var(--text-muted)', marginLeft: '4px' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              <span style={{ width: '10px', height: '2px', background: '#38bdf8', display: 'inline-block' }} />
              {timeframe === 'weekly' ? '10W EMA' : '9 EMA'}
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              <span style={{ width: '10px', height: '2px', background: '#f59e0b', display: 'inline-block' }} />
              {timeframe === 'weekly' ? '20W EMA' : '21 EMA'}
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              <span style={{ width: '10px', height: '2px', background: '#a855f7', display: 'inline-block' }} />
              {timeframe === 'weekly' ? '40W SMA' : '50 SMA'}
            </span>
          </div>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <button
              type="button"
              disabled={safePage === 0}
              onClick={() => setPage(p => Math.max(0, p - 1))}
              style={{
                padding: '3px 9px',
                fontSize: '11px',
                borderRadius: '5px',
                border: '1px solid var(--border-color)',
                background: 'rgba(255,255,255,0.04)',
                color: safePage === 0 ? 'var(--text-muted)' : 'var(--text-primary)',
                cursor: safePage === 0 ? 'not-allowed' : 'pointer'
              }}
            >
              ← Prev
            </button>
            <span style={{ fontSize: '11px', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
              {safePage * pageSize + 1}–{Math.min((safePage + 1) * pageSize, stocks.length)} of {stocks.length}
            </span>
            <button
              type="button"
              disabled={safePage >= totalPages - 1}
              onClick={() => setPage(p => Math.min(totalPages - 1, p + 1))}
              style={{
                padding: '3px 9px',
                fontSize: '11px',
                borderRadius: '5px',
                border: '1px solid var(--border-color)',
                background: 'rgba(255,255,255,0.04)',
                color: safePage >= totalPages - 1 ? 'var(--text-muted)' : 'var(--text-primary)',
                cursor: safePage >= totalPages - 1 ? 'not-allowed' : 'pointer'
              }}
            >
              Next →
            </button>
          </div>
        )}
      </div>

      {/* Responsive Grid */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
          gap: '10px'
        }}
      >
        {pageStocks.map((stock, idx) => (
          <MiniStockChartCard
            key={`${stock.symbol}-${timeframe}`}
            stock={stock}
            rank={safePage * pageSize + idx + 1}
            timeframe={timeframe}
            asOfDate={asOfDate}
            chartHeight={chartHeight}
            isInWatchlist={activeWatchlistSymbols.has((stock.symbol || '').toUpperCase())}
            onToggleWatchlist={onToggleWatchlist}
            onSelectStock={onSelectStock}
            onTagTheme={(sym) => onTagTheme(sym)}
          />
        ))}
      </div>
    </div>
  );
}
