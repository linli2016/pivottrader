import React, { useState, useEffect, useMemo, useCallback } from 'react';
import SyncDataTab from './SyncDataTab';
import MarketPulseDynamicsChart from './MarketPulseDynamicsChart';
import { getLocalDateStr } from '../utils/dateUtils';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

const KEY_MACRO_SYMBOLS = ['QQQ', 'SPY', 'IWM', 'DIA', 'VIX', 'US10Y', 'GOLD', 'BTC'];

const formatAssetPrice = (item) => {
  if (!item) return '-';
  if (typeof item.price === 'string') return item.price;
  const num = Number(item.price);
  if (Number.isNaN(num)) return '-';
  if (item.format === 'yield_pct' || item.symbol === 'US10Y') return `${num.toFixed(2)}%`;
  if (item.format === 'crypto_comma' || item.format === 'price_comma' || item.symbol === 'BTC' || item.symbol === 'GOLD') {
    return num.toLocaleString('en-US', { maximumFractionDigits: 1 });
  }
  return num.toFixed(2);
};

const formatCapFlow = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '$0B';
  const num = Number(val);
  const absVal = Math.abs(num);
  const sign = num < 0 ? '-' : '+';
  if (absVal >= 1e12) return `${sign}$${(absVal / 1e12).toFixed(2)}T`;
  if (absVal >= 1e9) return `${sign}$${(absVal / 1e9).toFixed(1)}B`;
  if (absVal >= 1e6) return `${sign}$${(absVal / 1e6).toFixed(1)}M`;
  return `${sign}$${absVal.toLocaleString()}`;
};

const getMonthSeparators = (chartData, getX) => {
  const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const all = [];
  let prevYm = null;
  let prevYear = null;
  chartData.forEach((d, idx) => {
    if (!d.date || d.date.length < 7) return;
    const ym = d.date.slice(0, 7);
    const year = d.date.slice(0, 4);
    const mIdx = parseInt(d.date.slice(5, 7), 10) - 1;
    if (ym !== prevYm) {
      const isFirst = prevYm === null;
      const isNewYear = !isFirst && year !== prevYear;
      const label = (isFirst || isNewYear) ? `${monthNames[mIdx]} '${year.slice(2)}` : monthNames[mIdx];
      all.push({ idx, x: getX(idx), label, isFirst, isNewYear });
      prevYm = ym;
      prevYear = year;
    }
  });
  const visible = [];
  let lastX = -100;
  all.forEach((sep) => {
    if (sep.x - lastX >= 52) {
      visible.push(sep);
      lastX = sep.x;
    }
  });
  return { all, visible };
};

export default function DashboardTab({
  summary,
  syncStatus,
  handleTriggerSync,
  fetchSyncStatus,
  fetchSummary,
  setActiveTab,
  tradingDates,
  // Subpage controls
  subpage,
  onSubpageChange,
  // Market Ingest props
  syncPrices,
  setSyncPrices,
  syncFundamentals,
  setSyncFundamentals,
  syncSponsorship,
  setSyncSponsorship,
  syncSponsorshipUniverse,
  setSyncSponsorshipUniverse,
  syncPremarket,
  setSyncPremarket,
  syncHistoryYears,
  setSyncHistoryYears,
  syncForceFull,
  setSyncForceFull,
  syncFixSplits,
  setSyncFixSplits,
  handleTriggerRepairSplits,
}) {
  const [internalSubpage, setInternalSubpage] = useState('cockpit');
  const activeSubpage = subpage !== undefined ? subpage : internalSubpage;
  const handleSubpageChange = (newSubpage) => {
    if (onSubpageChange) onSubpageChange(newSubpage);
    else setInternalSubpage(newSubpage);
  };

  const [marketData, setMarketData] = useState(null);
  const [loadingMarket, setLoadingMarket] = useState(true);
  const [pulseHistory, setPulseHistory] = useState([]);

  // Date navigation
  const [asOfDate, setAsOfDate] = useState('');
  const [availableDates, setAvailableDates] = useState(tradingDates || []);

  // Breadth visualizer controls
  const [activeChartTab, setActiveChartTab] = useState('ma_breadth'); // 'ma_breadth' | 'daily' | 'trend' | 'heatmap'
  const [showHistoricalLog, setShowHistoricalLog] = useState(false);
  const [breadthPage, setBreadthPage] = useState(1);
  const [breadthPageSize, setBreadthPageSize] = useState(10);

  const isSyncing = syncStatus?.status === 'running';

  useEffect(() => {
    if (Array.isArray(tradingDates)) {
      if (tradingDates.length > 0) setAvailableDates(tradingDates);
      return;
    }
    fetch(`${API_BASE}/api/trading-dates`)
      .then(res => (res.ok ? res.json() : []))
      .then(dates => {
        if (Array.isArray(dates) && dates.length > 0) setAvailableDates(dates);
      })
      .catch(() => {});
  }, [tradingDates]);

  const todayStr = new Date().toLocaleDateString('en-CA');
  const latestDbDate = availableDates.length > 0 ? availableDates[0] : (summary?.last_price_date || todayStr);
  const curDateStr = (asOfDate && asOfDate !== 'latest') ? asOfDate : latestDbDate;

  const isWeekend = useCallback((dateStr) => {
    if (!dateStr) return false;
    const [y, m, d] = dateStr.split('-').map(Number);
    const day = new Date(y, m - 1, d).getDay();
    return day === 0 || day === 6;
  }, []);

  const prevDate = useMemo(() => {
    if (!curDateStr) return null;
    if (availableDates.length > 0) {
      const found = availableDates.find(d => d < curDateStr && !isWeekend(d));
      if (found) return found;
    }
    return null;
  }, [curDateStr, availableDates, isWeekend]);

  const nextDate = useMemo(() => {
    if (!curDateStr) return null;
    if (availableDates.length > 0) {
      const newer = availableDates.filter(d => d > curDateStr && !isWeekend(d));
      if (newer.length > 0) return newer[newer.length - 1];
    }
    return null;
  }, [curDateStr, availableDates, isWeekend]);

  const fetchMarket = useCallback(async (selectedDate = asOfDate) => {
    setLoadingMarket(true);
    try {
      const dateParam = selectedDate ? `&date=${selectedDate}` : '';
      const res = await fetch(`${API_BASE}/api/market-monitor?limit=252${dateParam}`);
      if (res.ok) {
        const json = await res.json();
        setMarketData(json);
        if (json?.summary?.market_pulse?.history?.length > 0) {
          setPulseHistory(json.summary.market_pulse.history);
        } else {
          const pParam = selectedDate ? `?date=${selectedDate}` : '';
          fetch(`${API_BASE}/api/market/pulse/history${pParam}`)
            .then(r => (r.ok ? r.json() : []))
            .then(hist => { if (Array.isArray(hist)) setPulseHistory(hist); })
            .catch(() => {});
        }
        // Asynchronously hydrate live cross-asset quotes (VIX, US10Y, GOLD, BTC) without blocking initial dashboard render
        if (!selectedDate) {
          fetch(`${API_BASE}/api/market/cross-asset`)
            .then(r => (r.ok ? r.json() : null))
            .then(liveCross => {
              if (Array.isArray(liveCross) && liveCross.length > 0) {
                setMarketData(prev => {
                  if (!prev || !prev.summary) return prev;
                  return {
                    ...prev,
                    summary: {
                      ...prev.summary,
                      cross_asset: liveCross
                    }
                  };
                });
              }
            })
            .catch(() => {});
        }
      }
    } catch (err) {
      console.error('Error loading market regime data:', err);
    } finally {
      setLoadingMarket(false);
    }
  }, [asOfDate]);

  useEffect(() => {
    fetchMarket(asOfDate);
  }, [asOfDate, fetchMarket]);

  const handleQuickSync = async () => {
    if (isSyncing) return;
    try {
      const res = await fetch(`${API_BASE}/api/sync/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          skip_prices: false,
          skip_fundamentals: true,
          sync_sponsorship: false,
          include_premarket: false,
          include_extended: false,
          history_years: parseInt(syncHistoryYears, 10) || 2,
          force_full: false,
          fix_splits: false
        })
      });
      if (res.ok) {
        if (fetchSyncStatus) fetchSyncStatus();
        if (fetchSummary) fetchSummary();
        setTimeout(() => fetchMarket(asOfDate), 2000);
      }
    } catch (err) {
      console.error('Quick sync failed:', err);
    }
  };

  const summaryData = marketData?.summary || {};
  const dailyData = marketData?.daily_data || [];
  const latestRow = dailyData[0] || {};
  const kq = summaryData?.qullamaggie || {};
  const pulse = summaryData?.market_pulse || {};
  const compositeLight = summaryData?.composite_light || summaryData?.market_light || {};

  const latestDate = asOfDate || summaryData?.latest_date || summary?.last_price_date || 'Latest';
  const isDataStale = useMemo(() => {
    if (asOfDate || !latestDate || latestDate === 'Latest') return false;
    const today = new Date();
    const todayLocal = getLocalDateStr(today);
    const dow = today.getDay();
    if (dow >= 1 && dow <= 5) return latestDate < todayLocal;
    const fri = new Date(today);
    fri.setDate(today.getDate() - (dow === 0 ? 2 : 1));
    return latestDate < getLocalDateStr(fri);
  }, [latestDate, asOfDate]);

  const lightBadge = compositeLight?.light || kq?.badge || 'YELLOW LIGHT';
  const lightColor = compositeLight?.color || (lightBadge.includes('GREEN') ? '#10b981' : lightBadge.includes('RED') ? '#f43f5e' : '#f59e0b');
  const lightGlow = compositeLight?.glow || (lightBadge.includes('GREEN') ? 'rgba(16, 185, 129, 0.22)' : lightBadge.includes('RED') ? 'rgba(244, 63, 94, 0.22)' : 'rgba(245, 158, 11, 0.22)');

  // Compact key macro strip (QQQ, SPY, IWM, DIA, VIX, US10Y, GOLD, BTC)
  const macroItems = useMemo(() => {
    const apiAssets = Array.isArray(summaryData?.cross_asset) ? summaryData.cross_asset : [];
    const bySym = new Map(apiAssets.map(a => [a.symbol, a]));
    const bm = summaryData?.benchmarks || {};
    return KEY_MACRO_SYMBOLS.map((sym) => {
      if (bySym.has(sym)) return bySym.get(sym);
      if (bm[sym]) return { symbol: sym, price: bm[sym].close, change_pct: bm[sym].change_pct };
      return null;
    }).filter(Boolean);
  }, [summaryData?.cross_asset, summaryData?.benchmarks]);

  // Depth metrics
  const breadthMetrics = Array.isArray(pulse?.breadth_metrics) ? pulse.breadth_metrics : [];
  const gainers4 = summaryData?.latest_gainers_4pct ?? latestRow?.gainers_4pct ?? 0;
  const losers4 = summaryData?.latest_losers_4pct ?? latestRow?.losers_4pct ?? 0;
  const total4 = gainers4 + losers4;
  const gainers4Pct = total4 > 0 ? Math.round((gainers4 / total4) * 100) : 50;
  const ratio4 = summaryData?.latest_ratio_4pct ?? latestRow?.ratio_4pct ?? 0;
  const ratio5d = latestRow?.ratio_5d ?? summaryData?.latest_ratio_5d ?? null;
  const ratio10d = latestRow?.ratio_10d ?? summaryData?.latest_ratio_10d ?? null;
  const net5d4pct = summaryData?.sum_5d_net_4pct ?? null;

  const up25_1m = latestRow?.up_25pct_1m ?? 0;
  const dn25_1m = latestRow?.down_25pct_1m ?? 0;
  const up25_3m = latestRow?.up_25pct_3m ?? 0;
  const dn25_3m = latestRow?.down_25pct_3m ?? 0;
  const up50_1m = latestRow?.up_50pct_1m ?? 0;
  const up50_3m = latestRow?.up_50pct_3m ?? 0;

  const advCount = summaryData?.latest_advancers ?? latestRow?.advancers ?? 0;
  const decCount = summaryData?.latest_decliners ?? latestRow?.decliners ?? 0;
  const totalAD = advCount + decCount;
  const advPct = totalAD > 0 ? (advCount / totalAD) * 100 : 50;
  const newHighs = latestRow?.new_highs ?? summaryData?.latest_new_highs ?? 0;
  const newLows = latestRow?.new_lows ?? summaryData?.latest_new_lows ?? 0;
  const netHighs = newHighs - newLows;
  const netCap = summaryData?.latest_net_cap_flow ?? null;

  const distPressure = pulse?.distribution_pressure ?? 0;
  const distColor = distPressure >= 5 ? '#f43f5e' : distPressure >= 3 ? '#f59e0b' : '#38bdf8';

  // ---- SVG Chart Renderers ----
  const renderDailyChart = () => {
    if (dailyData.length === 0) return null;
    const chartData = [...dailyData].reverse();
    const maxVal = Math.max(...chartData.map(d => Math.max(d.gainers_4pct || 0, d.losers_4pct || 0, d.ema_13_up || 0, d.ema_13_down || 0)), 400);
    const height = 240, width = 1000, pL = 45, pR = 24, pT = 24, pB = 32;
    const innerW = width - pL - pR, innerH = height - pT - pB, baseY = pT + innerH;
    const stepX = innerW / Math.max(chartData.length - 1, 1);
    const getX = (i) => pL + i * stepX;
    const getY = (v) => baseY - ((v || 0) / maxVal) * innerH;
    const { all: seps, visible: visSeps } = getMonthSeparators(chartData, getX);
    const ptsUp = chartData.map((d, i) => `${getX(i)},${getY(d.ema_13_up)}`).join(' ');
    const ptsDn = chartData.map((d, i) => `${getX(i)},${getY(d.ema_13_down)}`).join(' ');

    return (
      <div style={{ width: '100%', overflowX: 'auto' }}>
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height: 'auto', background: 'rgba(0,0,0,0.28)', borderRadius: '8px' }}>
          {[0, 0.25, 0.5, 0.75, 1].map((r, i) => {
            const y = baseY - r * innerH;
            return (
              <g key={i}>
                <line x1={pL} y1={y} x2={width - pR} y2={y} stroke="rgba(255,255,255,0.05)" strokeDasharray="4 4" />
                <text x={pL - 8} y={y + 4} fill="var(--text-muted)" fontSize="10" textAnchor="end">{Math.round(maxVal * r)}</text>
              </g>
            );
          })}
          <line x1={pL} y1={baseY} x2={width - pR} y2={baseY} stroke="rgba(255,255,255,0.18)" />
          {seps.map((s, idx) => !s.isFirst && (
            <line key={idx} x1={s.x} y1={pT} x2={s.x} y2={baseY} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
          ))}
          {chartData.map((d, i) => {
            const x = getX(i);
            const barW = Math.max(innerW / chartData.length - 1, 1);
            return (
              <g key={i}>
                <title>{`${d.date}: 4% UP=${d.gainers_4pct}, 4% DOWN=${d.losers_4pct} (13 EMA: ${d.ema_13_up} / ${d.ema_13_down})`}</title>
                <line x1={x} y1={baseY} x2={x} y2={getY(d.gainers_4pct)} stroke="rgba(16,185,129,0.42)" strokeWidth={barW} />
                <line x1={x} y1={baseY} x2={x} y2={getY(d.losers_4pct)} stroke="rgba(244,63,94,0.42)" strokeWidth={barW} />
              </g>
            );
          })}
          <polyline fill="none" stroke="#10b981" strokeWidth="2.2" points={ptsUp} />
          <polyline fill="none" stroke="#f43f5e" strokeWidth="2.2" strokeDasharray="3 3" points={ptsDn} />
          {visSeps.map((s, idx) => (
            <text key={idx} x={s.x} y={baseY + 18} fill="var(--text-muted)" fontSize="10" textAnchor="middle">{s.label}</text>
          ))}
          <g transform={`translate(${width - 235}, 14)`}>
            <rect x="0" y="0" width="10" height="10" fill="#10b981" rx="2" />
            <text x="15" y="9" fill="var(--text-primary)" fontSize="10.5" fontWeight="600">4% UP (13 EMA)</text>
            <rect x="115" y="0" width="10" height="10" fill="#f43f5e" rx="2" />
            <text x="130" y="9" fill="var(--text-primary)" fontSize="10.5" fontWeight="600">4% DOWN (13 EMA)</text>
          </g>
        </svg>
      </div>
    );
  };

  const renderTrendChart = () => {
    if (dailyData.length === 0) return null;
    const chartData = [...dailyData].reverse();
    const maxVal = Math.max(...chartData.map(d => Math.max(d.up_25pct_1m || 0, d.down_25pct_1m || 0)), 250);
    const height = 240, width = 1000, pL = 45, pR = 24, pT = 24, pB = 32;
    const innerW = width - pL - pR, innerH = height - pT - pB, baseY = pT + innerH;
    const stepX = innerW / Math.max(chartData.length - 1, 1);
    const getX = (i) => pL + i * stepX;
    const getY = (v) => baseY - ((v || 0) / maxVal) * innerH;
    const { all: seps, visible: visSeps } = getMonthSeparators(chartData, getX);
    const ptsUp = chartData.map((d, i) => `${getX(i)},${getY(d.up_25pct_1m)}`).join(' ');
    const ptsDn = chartData.map((d, i) => `${getX(i)},${getY(d.down_25pct_1m)}`).join(' ');

    return (
      <div style={{ width: '100%', overflowX: 'auto' }}>
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height: 'auto', background: 'rgba(0,0,0,0.28)', borderRadius: '8px' }}>
          {[0, 0.25, 0.5, 0.75, 1].map((r, i) => {
            const y = baseY - r * innerH;
            return (
              <g key={i}>
                <line x1={pL} y1={y} x2={width - pR} y2={y} stroke="rgba(255,255,255,0.05)" strokeDasharray="4 4" />
                <text x={pL - 8} y={y + 4} fill="var(--text-muted)" fontSize="10" textAnchor="end">{Math.round(maxVal * r)}</text>
              </g>
            );
          })}
          <line x1={pL} y1={baseY} x2={width - pR} y2={baseY} stroke="rgba(255,255,255,0.18)" />
          {seps.map((s, idx) => !s.isFirst && (
            <line key={idx} x1={s.x} y1={pT} x2={s.x} y2={baseY} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
          ))}
          <polyline fill="none" stroke="#10b981" strokeWidth="2.4" points={ptsUp} />
          <polyline fill="none" stroke="#f43f5e" strokeWidth="2.4" points={ptsDn} />
          {visSeps.map((s, idx) => (
            <text key={idx} x={s.x} y={baseY + 18} fill="var(--text-muted)" fontSize="10" textAnchor="middle">{s.label}</text>
          ))}
          <g transform={`translate(${width - 255}, 14)`}>
            <line x1="0" y1="6" x2="14" y2="6" stroke="#10b981" strokeWidth="3" />
            <text x="19" y="10" fill="var(--text-primary)" fontSize="10.5" fontWeight="600">25% UP (1M)</text>
            <line x1="120" y1="6" x2="134" y2="6" stroke="#f43f5e" strokeWidth="3" />
            <text x="139" y="10" fill="var(--text-primary)" fontSize="10.5" fontWeight="600">25% DOWN (1M)</text>
          </g>
        </svg>
      </div>
    );
  };

  const renderHeatmap = () => {
    if (dailyData.length === 0) return null;
    return (
      <div style={{ padding: '6px 0' }}>
        <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', marginBottom: '10px' }}>
          Daily Net 4% Thrust Expansion (Green = Net 4% Gainers, Red = Net 4% Losers)
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(30px, 1fr))', gap: '5px' }}>
          {[...dailyData].slice(0, 120).reverse().map((d, i) => {
            const isExp = (d.net_4pct || 0) >= 0;
            const intensity = Math.min(Math.abs(d.net_4pct || 0) / 300, 1);
            const bg = isExp ? `rgba(16, 185, 129, ${0.2 + intensity * 0.7})` : `rgba(244, 63, 94, ${0.2 + intensity * 0.7})`;
            return (
              <div
                key={i}
                onClick={() => setAsOfDate(d.date)}
                title={`${d.date}: 4% UP=${d.gainers_4pct}, 4% DOWN=${d.losers_4pct} (Net: ${d.net_4pct >= 0 ? '+' : ''}${d.net_4pct}) — Click to inspect date`}
                style={{
                  height: '26px',
                  borderRadius: '4px',
                  backgroundColor: bg,
                  border: d.date === curDateStr ? '1px solid #ffffff' : '1px solid rgba(255,255,255,0.08)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '9px',
                  fontWeight: 700,
                  color: '#ffffff',
                  cursor: 'pointer'
                }}
              >
                {d.date?.slice(5)}
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  const renderBreadthTable = () => {
    const effectiveSize = breadthPageSize === 'all' ? (dailyData.length || 1) : breadthPageSize;
    const totalPages = Math.max(1, Math.ceil(dailyData.length / effectiveSize));
    const safePage = Math.min(breadthPage, totalPages);
    const rows = breadthPageSize === 'all'
      ? dailyData
      : dailyData.slice((safePage - 1) * breadthPageSize, safePage * breadthPageSize);

    return (
      <div style={{ marginTop: '14px', paddingTop: '14px', borderTop: '1px solid rgba(255,255,255,0.08)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px', flexWrap: 'wrap', gap: '8px' }}>
          <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-primary)' }}>
            Daily Breadth Log ({dailyData.length} sessions)
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <select
              value={breadthPageSize}
              onChange={(e) => {
                setBreadthPageSize(e.target.value === 'all' ? 'all' : Number(e.target.value));
                setBreadthPage(1);
              }}
              style={{
                background: 'rgba(0,0,0,0.35)',
                color: 'var(--text-primary)',
                border: '1px solid var(--border-color)',
                borderRadius: '6px',
                padding: '3px 8px',
                fontSize: '11.5px'
              }}
            >
              <option value={10}>10 Rows</option>
              <option value={20}>20 Rows</option>
              <option value={65}>65 Rows (3M)</option>
              <option value="all">All</option>
            </select>
            {breadthPageSize !== 'all' && totalPages > 1 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <button className="btn btn-secondary btn-sm" disabled={safePage === 1} onClick={() => setBreadthPage(p => Math.max(1, p - 1))} style={{ padding: '2px 8px', fontSize: '11px' }}>←</button>
                <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>{safePage}/{totalPages}</span>
                <button className="btn btn-secondary btn-sm" disabled={safePage >= totalPages} onClick={() => setBreadthPage(p => Math.min(totalPages, p + 1))} style={{ padding: '2px 8px', fontSize: '11px' }}>→</button>
              </div>
            )}
          </div>
        </div>

        <div style={{ overflowX: 'auto' }}>
          <table className="data-table compact-table" style={{ width: '100%', fontSize: '11.5px' }}>
            <thead>
              <tr>
                <th style={{ textAlign: 'left' }}>Date</th>
                <th style={{ textAlign: 'center' }}>Regime</th>
                <th style={{ textAlign: 'center' }}>A / D</th>
                <th style={{ textAlign: 'right', color: '#34d399' }}>52W H</th>
                <th style={{ textAlign: 'right', color: '#fb7185' }}>52W L</th>
                <th style={{ textAlign: 'right', color: '#34d399' }}>4% ▲</th>
                <th style={{ textAlign: 'right', color: '#fb7185' }}>4% ▼</th>
                <th style={{ textAlign: 'right' }}>Ratio</th>
                <th style={{ textAlign: 'right', color: '#60a5fa' }}>5D</th>
                <th style={{ textAlign: 'right', color: '#818cf8' }}>10D</th>
                <th style={{ textAlign: 'right' }}>25% ▲ 1M</th>
                <th style={{ textAlign: 'right' }}>25% ▼ 1M</th>
                <th style={{ textAlign: 'right' }}>25% ▲ 3M</th>
                <th style={{ textAlign: 'right' }}>25% ▼ 3M</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, idx) => {
                const lv = row.market_light || row.regime || row.composite_light?.light || '';
                const lc = row.market_light_code || row.composite_light?.light_code || (lv.includes('GREEN') ? 'GREEN' : lv.includes('RED') ? 'RED' : lv.includes('YELLOW') ? 'YELLOW' : null);
                return (
                  <tr key={idx} onClick={() => setAsOfDate(row.date)} style={{ cursor: 'pointer' }} title="Click to view regime as of this date">
                    <td style={{ fontWeight: 600 }}>{row.date}</td>
                    <td style={{ textAlign: 'center' }}>
                      {lc === 'GREEN' ? <span style={{ color: '#34d399', fontWeight: 700, fontSize: '10.5px' }}>🟢 GREEN</span>
                        : lc === 'RED' ? <span style={{ color: '#fb7185', fontWeight: 700, fontSize: '10.5px' }}>🔴 RED</span>
                        : lc === 'YELLOW' ? <span style={{ color: '#fbbf24', fontWeight: 700, fontSize: '10.5px' }}>🟡 YELLOW</span>
                        : <span style={{ color: 'var(--text-muted)' }}>-</span>}
                    </td>
                    <td style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>
                      <span style={{ color: '#34d399' }}>{row.advancers ?? '-'}</span>
                      <span style={{ color: 'var(--text-muted)' }}> / </span>
                      <span style={{ color: '#fb7185' }}>{row.decliners ?? '-'}</span>
                    </td>
                    <td style={{ textAlign: 'right', color: '#34d399', fontFamily: 'var(--font-mono)' }}>{row.new_highs ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#fb7185', fontFamily: 'var(--font-mono)' }}>{row.new_lows ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#34d399', fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{row.gainers_4pct ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#fb7185', fontWeight: 600, fontFamily: 'var(--font-mono)' }}>{row.losers_4pct ?? '-'}</td>
                    <td style={{ textAlign: 'right', fontWeight: 700, fontFamily: 'var(--font-mono)', color: (row.ratio_4pct || 0) >= 1 ? '#34d399' : '#fb7185' }}>
                      {row.ratio_4pct != null ? Number(row.ratio_4pct).toFixed(2) : '-'}
                    </td>
                    <td style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', color: '#60a5fa' }}>{row.ratio_5d != null ? Number(row.ratio_5d).toFixed(2) : '-'}</td>
                    <td style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', color: '#818cf8' }}>{row.ratio_10d != null ? Number(row.ratio_10d).toFixed(2) : '-'}</td>
                    <td style={{ textAlign: 'right', color: '#34d399', fontFamily: 'var(--font-mono)' }}>{row.up_25pct_1m ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#fb7185', fontFamily: 'var(--font-mono)' }}>{row.down_25pct_1m ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#34d399', fontFamily: 'var(--font-mono)' }}>{row.up_25pct_3m ?? '-'}</td>
                    <td style={{ textAlign: 'right', color: '#fb7185', fontFamily: 'var(--font-mono)' }}>{row.down_25pct_3m ?? '-'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  return (
    <div className="cockpit-dashboard-container" style={{ maxWidth: '1440px', margin: '0 auto', paddingBottom: '28px' }}>
      {/* Top Bar: Title + Sub-Tab Toggle + Date & Sync Controls */}
      <div
        className="glass-card"
        style={{
          padding: '12px 18px',
          marginBottom: '14px',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '12px'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '14px', flexWrap: 'wrap' }}>
          <div>
            <h1 style={{ margin: 0, fontSize: '18px', fontWeight: 800, color: '#ffffff', letterSpacing: '-0.01em' }}>
              Market Regime & Depth
            </h1>
            <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', marginTop: '1px' }}>
              As of <strong style={{ color: 'var(--text-secondary)' }}>{latestDate}</strong>
              {isDataStale && <span style={{ color: '#fbbf24', marginLeft: '8px' }}>• Update available</span>}
            </div>
          </div>

          {/* Subpage Switcher: Regime & Depth vs Market Ingest */}
          <div style={{ display: 'flex', background: 'rgba(255,255,255,0.04)', borderRadius: '8px', padding: '3px', border: '1px solid var(--border-color)' }}>
            <button
              type="button"
              onClick={() => handleSubpageChange('cockpit')}
              style={{
                padding: '5px 12px',
                fontSize: '12px',
                fontWeight: 700,
                borderRadius: '6px',
                border: 'none',
                cursor: 'pointer',
                background: activeSubpage !== 'ingest' ? 'rgba(16, 185, 129, 0.2)' : 'transparent',
                color: activeSubpage !== 'ingest' ? '#34d399' : 'var(--text-secondary)'
              }}
            >
              📊 Regime & Depth
            </button>
            <button
              type="button"
              onClick={() => handleSubpageChange('ingest')}
              style={{
                padding: '5px 12px',
                fontSize: '12px',
                fontWeight: 700,
                borderRadius: '6px',
                border: 'none',
                cursor: 'pointer',
                background: activeSubpage === 'ingest' ? 'rgba(56, 189, 248, 0.2)' : 'transparent',
                color: activeSubpage === 'ingest' ? '#38bdf8' : 'var(--text-secondary)',
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px'
              }}
            >
              <span>⚡</span> Market Ingest
              {isSyncing && <span className="spin-icon">⟳</span>}
            </button>
          </div>
        </div>

        {/* Date Picker & Quick Sync */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {activeSubpage !== 'ingest' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px', background: 'rgba(0,0,0,0.28)', padding: '3px 6px', borderRadius: '7px', border: '1px solid var(--border-color)' }}>
              <button
                type="button"
                disabled={!prevDate}
                onClick={() => prevDate && setAsOfDate(prevDate)}
                style={{ background: 'transparent', border: 'none', color: prevDate ? 'var(--text-primary)' : 'var(--text-muted)', cursor: prevDate ? 'pointer' : 'not-allowed', padding: '2px 5px', fontSize: '12px' }}
                title="Previous trading day"
              >
                ◀
              </button>
              <input
                type="date"
                value={curDateStr || ''}
                max={latestDbDate}
                onChange={(e) => setAsOfDate(e.target.value)}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-primary)', fontSize: '12px', fontFamily: 'var(--font-mono)', outline: 'none' }}
              />
              <button
                type="button"
                disabled={!nextDate}
                onClick={() => nextDate && setAsOfDate(nextDate)}
                style={{ background: 'transparent', border: 'none', color: nextDate ? 'var(--text-primary)' : 'var(--text-muted)', cursor: nextDate ? 'pointer' : 'not-allowed', padding: '2px 5px', fontSize: '12px' }}
                title="Next trading day"
              >
                ▶
              </button>
              {asOfDate && (
                <button
                  type="button"
                  onClick={() => setAsOfDate('')}
                  style={{ background: 'rgba(56,189,248,0.18)', border: 'none', color: '#38bdf8', borderRadius: '4px', padding: '2px 6px', fontSize: '10.5px', fontWeight: 700, cursor: 'pointer' }}
                >
                  Latest
                </button>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={handleQuickSync}
            disabled={isSyncing}
            className="btn btn-primary btn-sm"
            style={{ padding: '6px 12px', fontSize: '12px', fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: '5px' }}
          >
            <span className={isSyncing ? 'spin-icon' : ''}>⟳</span>
            <span>{isSyncing ? 'Syncing...' : 'Sync Data'}</span>
          </button>
        </div>
      </div>

      {activeSubpage === 'ingest' ? (
        <SyncDataTab
          syncPrices={syncPrices}
          setSyncPrices={setSyncPrices}
          syncFundamentals={syncFundamentals}
          setSyncFundamentals={setSyncFundamentals}
          syncSponsorship={syncSponsorship}
          setSyncSponsorship={setSyncSponsorship}
          syncSponsorshipUniverse={syncSponsorshipUniverse}
          setSyncSponsorshipUniverse={setSyncSponsorshipUniverse}
          syncPremarket={syncPremarket}
          setSyncPremarket={setSyncPremarket}
          syncHistoryYears={syncHistoryYears}
          setSyncHistoryYears={setSyncHistoryYears}
          syncForceFull={syncForceFull}
          setSyncForceFull={setSyncForceFull}
          syncFixSplits={syncFixSplits}
          setSyncFixSplits={setSyncFixSplits}
          handleTriggerRepairSplits={handleTriggerRepairSplits}
          syncStatus={syncStatus}
          handleTriggerSync={handleTriggerSync}
          summary={summary}
          setActiveTab={setActiveTab}
          onNavigateCockpit={() => handleSubpageChange('cockpit')}
        />
      ) : (
        <>
          {/* BLOCK A: UNIFIED MARKET REGIME BANNER */}
          <div
            className="glass-card"
            style={{
              borderLeft: `5px solid ${lightColor}`,
              boxShadow: `0 8px 26px -10px ${lightGlow}`,
              marginBottom: '14px',
              padding: '18px 22px',
              background: 'linear-gradient(135deg, rgba(17, 24, 39, 0.95) 0%, rgba(15, 23, 42, 0.9) 100%)'
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '12px' }}>
              <div style={{ flex: 1, minWidth: '280px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', marginBottom: '6px' }}>
                  <span
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: '4px 10px',
                      borderRadius: '999px',
                      background: lightColor,
                      color: '#020617',
                      fontSize: '11px',
                      fontWeight: 800,
                      letterSpacing: '0.04em'
                    }}
                  >
                    {lightBadge}
                  </span>
                  <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 800, color: '#ffffff' }}>
                    {compositeLight?.stance || kq?.stance || (loadingMarket ? 'Evaluating Market Regime...' : 'Market Posture')}
                  </h2>
                </div>
                <p style={{ margin: '0 0 10px 0', fontSize: '12.5px', color: 'var(--text-secondary)', lineHeight: 1.45, maxWidth: '760px' }}>
                  {compositeLight?.guidance || kq?.guidance || 'Evaluating trend alignment, institutional distribution, and market breadth.'}
                </p>

                {/* Concise Regime Signals Row */}
                <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                  <span style={{ fontSize: '11px', padding: '3px 9px', borderRadius: '6px', background: 'rgba(16, 185, 129, 0.12)', border: '1px solid rgba(16, 185, 129, 0.3)', color: '#34d399', fontWeight: 700 }}>
                    QQQ Stack: {kq?.stack || '—'}
                    {kq?.dist_ema10_pct != null && ` (${kq.dist_ema10_pct >= 0 ? '+' : ''}${Number(kq.dist_ema10_pct).toFixed(1)}% vs 10E)`}
                  </span>

                  <span style={{ fontSize: '11px', padding: '3px 9px', borderRadius: '6px', background: 'rgba(255,255,255,0.04)', border: `1px solid ${distColor}55`, color: distColor, fontWeight: 700 }}>
                    Distribution Days: {distPressure} / 5
                  </span>

                  <span style={{ fontSize: '11px', padding: '3px 9px', borderRadius: '6px', background: pulse?.has_active_ftd ? 'rgba(16,185,129,0.12)' : 'rgba(255,255,255,0.04)', border: '1px solid var(--border-color)', color: pulse?.has_active_ftd ? '#34d399' : 'var(--text-secondary)', fontWeight: 600 }}>
                    FTD: {pulse?.ftd_status || 'None'}
                  </span>

                  {compositeLight?.safety_overrides?.length > 0 && (
                    <span style={{ fontSize: '11px', padding: '3px 9px', borderRadius: '6px', background: 'rgba(245, 158, 11, 0.14)', border: '1px solid rgba(245, 158, 11, 0.45)', color: '#fbbf24', fontWeight: 700 }}>
                      ⚠️ {compositeLight.safety_overrides[0]}
                    </span>
                  )}
                </div>
              </div>

              {/* Recommended Exposure Pill */}
              <div
                style={{
                  background: 'rgba(0,0,0,0.32)',
                  border: `1px solid ${lightColor}44`,
                  borderRadius: '10px',
                  padding: '10px 14px',
                  textAlign: 'right',
                  minWidth: '185px'
                }}
              >
                <div style={{ fontSize: '10px', fontWeight: 700, color: 'var(--text-muted)', letterSpacing: '0.06em', textTransform: 'uppercase' }}>
                  Recommended Exposure
                </div>
                <div style={{ fontSize: '15px', fontWeight: 800, color: lightColor, marginTop: '3px' }}>
                  {compositeLight?.exposure || kq?.exposure || '25–50% Sizing'}
                </div>
              </div>
            </div>

            {/* Compact Index & Macro Tape */}
            {macroItems.length > 0 && (
              <div
                style={{
                  marginTop: '14px',
                  paddingTop: '12px',
                  borderTop: '1px solid rgba(255,255,255,0.07)',
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(115px, 1fr))',
                  gap: '8px'
                }}
              >
                {macroItems.map((item) => {
                  const chg = item.change_pct;
                  const isPos = chg != null && chg > 0;
                  const isNeg = chg != null && chg < 0;
                  const isVix = item.symbol === 'VIX';
                  const chgColor = chg == null ? 'var(--text-muted)'
                    : isVix ? (isPos ? '#fb7185' : '#34d399')
                    : (isPos ? '#34d399' : isNeg ? '#fb7185' : 'var(--text-secondary)');
                  return (
                    <div
                      key={item.symbol}
                      style={{
                        background: 'rgba(255,255,255,0.025)',
                        border: '1px solid rgba(255,255,255,0.06)',
                        borderRadius: '7px',
                        padding: '6px 9px',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: '6px'
                      }}
                    >
                      <span style={{ fontSize: '11.5px', fontWeight: 800, color: '#e2e8f0' }}>{item.symbol}</span>
                      <div style={{ textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                        <div style={{ fontSize: '11.5px', fontWeight: 700, color: '#ffffff' }}>{formatAssetPrice(item)}</div>
                        <div style={{ fontSize: '10px', fontWeight: 700, color: chgColor }}>
                          {chg != null ? `${chg > 0 ? '+' : ''}${Number(chg).toFixed(2)}%` : '—'}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* BLOCK B: MARKET DEPTH SNAPSHOT (2x2 GRID) */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '12px', marginBottom: '14px' }}>
            {/* Card 1: MA Breadth Depth (% Above 21 / 50 / 200 MA) */}
            <div className="glass-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                <span style={{ fontSize: '11px', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  MA Breadth Depth
                </span>
                <span style={{ fontSize: '10.5px', color: 'var(--text-muted)' }}>
                  % Universe Above MAs
                </span>
              </div>
              {breadthMetrics.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {breadthMetrics.map((m, idx) => {
                    const pct = Number(m.current_pct ?? m.pct ?? m.value ?? 0);
                    const pctile = m.percentile_1y ?? m.percentile;
                    const barColor = pct >= 70 ? '#f59e0b' : pct >= 50 ? '#10b981' : pct <= 25 ? '#38bdf8' : '#fb7185';
                    return (
                      <div key={idx}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '4px' }}>
                          <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-primary)' }}>{m.label || m.name}</span>
                          <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', fontFamily: 'var(--font-mono)' }}>
                            <span style={{ fontSize: '13px', fontWeight: 800, color: barColor }}>{pct.toFixed(1)}%</span>
                            {pctile != null && (
                              <span style={{ fontSize: '10px', color: 'var(--text-muted)' }} title={`1-Year Range: ${m.min_1y ?? 0}% – ${m.max_1y ?? 100}%`}>
                                P{Math.round(pctile)}
                              </span>
                            )}
                          </div>
                        </div>
                        <div style={{ position: 'relative', height: '7px', background: 'rgba(255,255,255,0.07)', borderRadius: '4px', overflow: 'hidden' }}>
                          <div style={{ position: 'absolute', left: '20%', top: 0, bottom: 0, width: '1px', background: 'rgba(255,255,255,0.2)' }} />
                          <div style={{ position: 'absolute', left: '50%', top: 0, bottom: 0, width: '1px', background: 'rgba(255,255,255,0.2)' }} />
                          <div style={{ position: 'absolute', left: '80%', top: 0, bottom: 0, width: '1px', background: 'rgba(255,255,255,0.2)' }} />
                          <div style={{ height: '100%', width: `${Math.min(100, Math.max(0, pct))}%`, background: barColor, borderRadius: '4px' }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div style={{ fontSize: '12px', color: 'var(--text-muted)', padding: '14px 0' }}>
                  {loadingMarket ? 'Loading MA breadth...' : 'No MA breadth metrics available.'}
                </div>
              )}
            </div>

            {/* Card 2: Daily 4% Thrusts & Short-Term Ratios */}
            <div className="glass-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                <span style={{ fontSize: '11px', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  4% Thrust & Momentum Ratio
                </span>
                <span style={{ fontSize: '11px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: ratio4 >= 1 ? '#34d399' : '#fb7185' }}>
                  Ratio: {Number(ratio4).toFixed(2)}x
                </span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '6px' }}>
                <div>
                  <span style={{ fontSize: '20px', fontWeight: 800, color: '#34d399', fontFamily: 'var(--font-mono)' }}>{gainers4}</span>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', marginLeft: '5px' }}>Up 4%+</span>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <span style={{ fontSize: '11px', color: 'var(--text-muted)', marginRight: '5px' }}>Down 4%+</span>
                  <span style={{ fontSize: '20px', fontWeight: 800, color: '#fb7185', fontFamily: 'var(--font-mono)' }}>{losers4}</span>
                </div>
              </div>

              <div style={{ height: '8px', borderRadius: '4px', overflow: 'hidden', display: 'flex', background: 'rgba(255,255,255,0.06)', marginBottom: '12px' }}>
                <div style={{ width: `${gainers4Pct}%`, background: '#10b981' }} />
                <div style={{ width: `${100 - gainers4Pct}%`, background: '#f43f5e' }} />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px' }}>
                <div style={{ background: 'rgba(255,255,255,0.03)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>5D Ratio</div>
                  <div style={{ fontSize: '13px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: (ratio5d || 0) >= 1 ? '#34d399' : '#fb7185' }}>
                    {ratio5d != null ? `${Number(ratio5d).toFixed(2)}x` : '—'}
                  </div>
                </div>
                <div style={{ background: 'rgba(255,255,255,0.03)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>10D Ratio</div>
                  <div style={{ fontSize: '13px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: (ratio10d || 0) >= 1 ? '#34d399' : '#fb7185' }}>
                    {ratio10d != null ? `${Number(ratio10d).toFixed(2)}x` : '—'}
                  </div>
                </div>
                <div style={{ background: 'rgba(255,255,255,0.03)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>5D Net 4%</div>
                  <div style={{ fontSize: '13px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: (net5d4pct || 0) >= 0 ? '#34d399' : '#fb7185' }}>
                    {net5d4pct != null ? `${net5d4pct >= 0 ? '+' : ''}${net5d4pct}` : '—'}
                  </div>
                </div>
              </div>
            </div>

            {/* Card 3: Swing Trend Depth (25% / 50% Movers) */}
            <div className="glass-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                <span style={{ fontSize: '11px', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Swing Follow-Through Depth
                </span>
                <span style={{ fontSize: '10.5px', color: 'var(--text-muted)' }}>
                  25% & 50% Movers
                </span>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                {[
                  { label: '1-Month (±25%)', up: up25_1m, dn: dn25_1m },
                  { label: 'Quarter / 3M (±25%)', up: up25_3m, dn: dn25_3m }
                ].map((row) => {
                  const tot = row.up + row.dn;
                  const upPct = tot > 0 ? Math.round((row.up / tot) * 100) : 50;
                  return (
                    <div key={row.label}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11.5px', marginBottom: '4px' }}>
                        <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{row.label}</span>
                        <span style={{ fontFamily: 'var(--font-mono)' }}>
                          <strong style={{ color: '#34d399' }}>{row.up}▲</strong>
                          <span style={{ color: 'var(--text-muted)' }}> vs </span>
                          <strong style={{ color: '#fb7185' }}>{row.dn}▼</strong>
                        </span>
                      </div>
                      <div style={{ height: '7px', borderRadius: '4px', overflow: 'hidden', display: 'flex', background: 'rgba(255,255,255,0.06)' }}>
                        <div style={{ width: `${upPct}%`, background: '#10b981' }} />
                        <div style={{ width: `${100 - upPct}%`, background: '#f43f5e' }} />
                      </div>
                    </div>
                  );
                })}

                <div style={{ display: 'flex', justifyContent: 'space-between', paddingTop: '6px', borderTop: '1px solid rgba(255,255,255,0.06)', fontSize: '11.5px' }}>
                  <span style={{ color: 'var(--text-muted)' }}>Power Runners (+50%):</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: '#38bdf8' }}>
                    1M: {up50_1m} · 3M: {up50_3m}
                  </span>
                </div>
              </div>
            </div>

            {/* Card 4: Participation, 52W Highs/Lows & Capital Flow */}
            <div className="glass-card" style={{ padding: '14px 16px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '10px' }}>
                <span style={{ fontSize: '11px', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Participation & Highs / Lows
                </span>
                {netCap != null && (
                  <span style={{ fontSize: '11px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: netCap >= 0 ? '#34d399' : '#fb7185' }}>
                    Cap Flow: {formatCapFlow(netCap)}
                  </span>
                )}
              </div>

              {/* Advancers vs Decliners */}
              <div style={{ marginBottom: '12px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11.5px', marginBottom: '4px' }}>
                  <span style={{ color: '#34d399', fontWeight: 700 }}>{advCount.toLocaleString()} Adv ({advPct.toFixed(0)}%)</span>
                  <span style={{ color: '#fb7185', fontWeight: 700 }}>{decCount.toLocaleString()} Dec ({(100 - advPct).toFixed(0)}%)</span>
                </div>
                <div style={{ height: '7px', borderRadius: '4px', overflow: 'hidden', display: 'flex', background: 'rgba(255,255,255,0.06)' }}>
                  <div style={{ width: `${advPct}%`, background: '#10b981' }} />
                  <div style={{ width: `${100 - advPct}%`, background: '#f43f5e' }} />
                </div>
              </div>

              {/* 52W Highs vs Lows */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px' }}>
                <div style={{ background: 'rgba(16, 185, 129, 0.08)', border: '1px solid rgba(16, 185, 129, 0.22)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>52W Highs</div>
                  <div style={{ fontSize: '14px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: '#34d399' }}>{newHighs}</div>
                </div>
                <div style={{ background: 'rgba(244, 63, 94, 0.08)', border: '1px solid rgba(244, 63, 94, 0.22)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>52W Lows</div>
                  <div style={{ fontSize: '14px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: '#fb7185' }}>{newLows}</div>
                </div>
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: '6px', padding: '6px 8px', textAlign: 'center' }}>
                  <div style={{ fontSize: '10px', color: 'var(--text-muted)' }}>Net NH/NL</div>
                  <div style={{ fontSize: '14px', fontWeight: 800, fontFamily: 'var(--font-mono)', color: netHighs >= 0 ? '#34d399' : '#fb7185' }}>
                    {netHighs >= 0 ? `+${netHighs}` : netHighs}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* BLOCK C: UNIFIED HISTORICAL BREADTH VISUALIZER */}
          <div className="glass-card" style={{ padding: '16px 20px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', flexWrap: 'wrap', gap: '10px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <h3 style={{ margin: 0, fontSize: '15px', fontWeight: 700, color: '#ffffff' }}>
                  Historical Breadth & Depth
                </h3>
                <span className="badge badge-outline" style={{ fontSize: '10.5px' }}>
                  {dailyData.length} sessions
                </span>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                <div className="segmented-control">
                  <button
                    className={`segmented-item ${activeChartTab === 'ma_breadth' ? 'active' : ''}`}
                    onClick={() => setActiveChartTab('ma_breadth')}
                  >
                    MA Breadth (21/50/200)
                  </button>
                  <button
                    className={`segmented-item ${activeChartTab === 'daily' ? 'active' : ''}`}
                    onClick={() => setActiveChartTab('daily')}
                  >
                    4% Thrusts
                  </button>
                  <button
                    className={`segmented-item ${activeChartTab === 'trend' ? 'active' : ''}`}
                    onClick={() => setActiveChartTab('trend')}
                  >
                    25% Trend Depth
                  </button>
                  <button
                    className={`segmented-item ${activeChartTab === 'heatmap' ? 'active' : ''}`}
                    onClick={() => setActiveChartTab('heatmap')}
                  >
                    Heatmap
                  </button>
                </div>

                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setShowHistoricalLog(prev => !prev)}
                  style={{ fontSize: '11.5px', padding: '4px 10px' }}
                >
                  {showHistoricalLog ? '▲ Hide Log' : '▼ Historical Log'}
                </button>
              </div>
            </div>

            {loadingMarket && dailyData.length === 0 ? (
              <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '12.5px' }}>
                <span className="spin-icon">⟳</span> Loading market breadth history...
              </div>
            ) : (
              <>
                {activeChartTab === 'ma_breadth' && (
                  pulseHistory.length > 0 ? (
                    <MarketPulseDynamicsChart history={pulseHistory} asOfDate={asOfDate} isEmbedded={true} />
                  ) : (
                    <div style={{ padding: '30px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '12px' }}>
                      No MA breadth history available yet.
                    </div>
                  )
                )}
                {activeChartTab === 'daily' && renderDailyChart()}
                {activeChartTab === 'trend' && renderTrendChart()}
                {activeChartTab === 'heatmap' && renderHeatmap()}
                {showHistoricalLog && renderBreadthTable()}
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
