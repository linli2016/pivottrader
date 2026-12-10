import React, { useState, useEffect, useMemo, useCallback } from 'react';
import MultiTimeframeChart from './stock-view/MultiTimeframeChart';
import StudyChartPane from './trade-study/StudyChartPane';
import TradeStudyModal from './trade-study/TradeStudyModal';
import './TradeStudyTab.css';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

const SETUP_CHIPS = [
  'ALL',
  'PB LONG',
  'PB SHORT',
  'BO',
  'EP',
  'PS',
  'PL',
  'BD',
  'HEDGE',
  'OTHER',
];

const STATUS_CHIPS = ['ALL', 'UNSEEN', 'STUDIED', 'SAVED'];

function extractYoutubeId(url) {
  if (!url) return null;
  try {
    const u = new URL(url.trim());
    const host = u.hostname.toLowerCase();
    if (host.includes('youtu.be')) return u.pathname.replace(/^\//, '').split('/')[0] || null;
    if (host.includes('youtube.com')) {
      if (u.pathname.startsWith('/watch')) return u.searchParams.get('v');
      const parts = u.pathname.split('/').filter(Boolean);
      if (parts.length >= 2) return parts[1];
    }
  } catch {}
  return null;
}

function fmtPrice(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return `$${Number(v).toFixed(2)}`;
}

export default function TradeStudyTab() {
  const [trades, setTrades] = useState([]);
  const [loadingTrades, setLoadingTrades] = useState(true);
  const [selectedId, setSelectedId] = useState(null);

  // Filters & sorting
  const [search, setSearch] = useState('');
  const [traderFilter, setTraderFilter] = useState('');
  const [setupFilter, setSetupFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [sortBy, setSortBy] = useState('date_desc');

  // Chart toolbar state
  const [viewMode, setViewMode] = useState('split'); // 'split' | 'dmw' | 'daily' | '30m' | '5m'
  const [multiChartTopPct, setMultiChartTopPct] = useState(() => {
    try {
      const saved = parseFloat(localStorage.getItem('pt_ts_multi_chart_top_pct'));
      return !Number.isNaN(saved) && saved >= 20 && saved <= 85 ? saved : 62;
    } catch {
      return 62;
    }
  });
  const handleMultiChartTopPctChange = useCallback((pct) => {
    setMultiChartTopPct(pct);
    try {
      localStorage.setItem('pt_ts_multi_chart_top_pct', String(pct));
    } catch {}
  }, []);
  const [showSpyChart, setShowSpyChart] = useState(false);
  const [spyChartPct, setSpyChartPct] = useState(24);
  const [contextSymbol, setContextSymbol] = useState('TICKER'); // 'TICKER' | 'QQQ' | 'SPY' | 'IWM'
  const [blindReplay, setBlindReplay] = useState(false);
  const [showStop, setShowStop] = useState(true);
  const [showAdds, setShowAdds] = useState(true);
  const [showTrims, setShowTrims] = useState(true);
  const [showExits, setShowExits] = useState(true);

  // Collapsible panels state (persisted)
  const [timelineCollapsed, setTimelineCollapsed] = useState(() => {
    try {
      return localStorage.getItem('pt_ts_timeline_collapsed') === 'true';
    } catch {
      return false;
    }
  });
  const [rightPanelCollapsed, setRightPanelCollapsed] = useState(() => {
    try {
      return localStorage.getItem('pt_ts_right_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('pt_ts_timeline_collapsed', String(timelineCollapsed));
    } catch {}
  }, [timelineCollapsed]);

  useEffect(() => {
    try {
      localStorage.setItem('pt_ts_right_collapsed', String(rightPanelCollapsed));
    } catch {}
  }, [rightPanelCollapsed]);

  // Bars data state per timeframe
  const [dailyData, setDailyData] = useState({ bars: [], source: '', loading: false, error: null });
  const [bars30m, setBars30m] = useState({ bars: [], source: '', loading: false, error: null, needsAlpacaKey: false });
  const [bars5m, setBars5m] = useState({ bars: [], source: '', loading: false, error: null, needsAlpacaKey: false });

  // YouTube player seek state
  const [videoState, setVideoState] = useState({ videoId: null, seconds: 0, autoplay: false, seq: 0 });

  // Timeline search & quick-add state
  const [timelineSearch, setTimelineSearch] = useState('');
  const [newNoteTs, setNewNoteTs] = useState('');
  const [newNoteTicker, setNewNoteTicker] = useState('');
  const [newNoteText, setNewNoteText] = useState('');
  const [addingNote, setAddingNote] = useState(false);

  // Notes editor state
  const [draftNotes, setDraftNotes] = useState('');
  const [savingNotes, setSavingNotes] = useState(false);

  // Modals
  const [tradeModalOpen, setTradeModalOpen] = useState(false);
  const [editingTrade, setEditingTrade] = useState(null);
  const [alpacaModalOpen, setAlpacaModalOpen] = useState(false);
  const [alpacaStatus, setAlpacaStatus] = useState({ configured: false, masked_key: '' });
  const [alpacaKeyInput, setAlpacaKeyInput] = useState('');
  const [alpacaSecretInput, setAlpacaSecretInput] = useState('');
  const [savingAlpaca, setSavingAlpaca] = useState(false);

  const fetchTrades = useCallback(async () => {
    setLoadingTrades(true);
    try {
      const res = await fetch(`${API_BASE}/api/trade-study/trades`);
      if (res.ok) {
        const data = await res.json();
        setTrades(Array.isArray(data) ? data : []);
      }
    } catch (e) {
      console.error('Failed to fetch trade studies:', e);
    } finally {
      setLoadingTrades(false);
    }
  }, []);

  const fetchAlpacaStatus = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/trade-study/alpaca-config`);
      if (res.ok) {
        setAlpacaStatus(await res.json());
      }
    } catch {}
  }, []);

  useEffect(() => {
    fetchTrades();
    fetchAlpacaStatus();
  }, [fetchTrades, fetchAlpacaStatus]);

  // Unique trader/style categories with counts
  const traderCategories = useMemo(() => {
    const counts = new Map();
    for (const t of trades) {
      const label = (t.trader || 'Uncategorized').trim();
      counts.set(label, (counts.get(label) || 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [trades]);

  // Keep traderFilter locked to a valid style category
  useEffect(() => {
    if (!traderCategories.length) return;
    if (!traderFilter || !traderCategories.some(([name]) => name === traderFilter)) {
      setTraderFilter(traderCategories[0][0]);
    }
  }, [traderCategories, traderFilter]);

  const filteredTrades = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = trades.filter((t) => {
      if (traderFilter && (t.trader || 'Uncategorized').trim() !== traderFilter) {
        return false;
      }
      if (setupFilter !== 'ALL' && (t.setup_type || '').toUpperCase() !== setupFilter) {
        return false;
      }
      if (statusFilter === 'UNSEEN' && t.study_status !== 'UNSEEN') return false;
      if (statusFilter === 'STUDIED' && t.study_status !== 'STUDIED') return false;
      if (statusFilter === 'SAVED' && !t.saved) return false;
      if (q) {
        const hay = `${t.symbol} ${t.traded_symbol || ''} ${t.setup_type} ${t.trader} ${t.notes || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      if (sortBy === 'gain_desc') return (b.gain_pct ?? -9999) - (a.gain_pct ?? -9999);
      if (sortBy === 'r_desc') return (b.r_multiple ?? -9999) - (a.r_multiple ?? -9999);
      if (sortBy === 'date_asc') return (a.entry_date || '').localeCompare(b.entry_date || '');
      return (b.entry_date || '').localeCompare(a.entry_date || '');
    });
    return list;
  }, [trades, search, traderFilter, setupFilter, statusFilter, sortBy]);

  // Keep selectedId valid
  useEffect(() => {
    if (!filteredTrades.length) {
      setSelectedId(null);
      return;
    }
    if (!selectedId || !filteredTrades.some((t) => t.id === selectedId)) {
      setSelectedId(filteredTrades[0].id);
    }
  }, [filteredTrades, selectedId]);

  const selectedTrade = useMemo(
    () => trades.find((t) => t.id === selectedId) || null,
    [trades, selectedId]
  );

  // Sync draft notes & video state when selected trade changes
  useEffect(() => {
    if (!selectedTrade) {
      setDraftNotes('');
      setVideoState({ videoId: null, seconds: 0, autoplay: false, seq: 0 });
      return;
    }
    setDraftNotes(selectedTrade.notes || '');
    setNewNoteTicker(selectedTrade.symbol || '');
    const vidId = selectedTrade.video_id || extractYoutubeId(selectedTrade.video_url);
    setVideoState((prev) => ({
      videoId: vidId,
      seconds: selectedTrade.video_seconds || 0,
      autoplay: false,
      seq: prev.seq + 1,
    }));
  }, [selectedTrade?.id]);

  // Keyboard navigation (Up/Down)
  useEffect(() => {
    const onKeyDown = (e) => {
      const tag = e.target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (!filteredTrades.length) return;
      const idx = filteredTrades.findIndex((t) => t.id === selectedId);
      if (e.key === 'ArrowDown' && idx < filteredTrades.length - 1) {
        e.preventDefault();
        setSelectedId(filteredTrades[idx + 1].id);
      } else if (e.key === 'ArrowUp' && idx > 0) {
        e.preventDefault();
        setSelectedId(filteredTrades[idx - 1].id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [filteredTrades, selectedId]);

  const activeSymbol =
    contextSymbol === 'TICKER' ? selectedTrade?.symbol || '' : contextSymbol;
  const isBenchmark = contextSymbol !== 'TICKER';

  const fetchBarsForTimeframe = useCallback(
    async (sym, entryDate, tf, forceRefresh = false) => {
      if (!sym || !entryDate) return;
      const setter = tf === 'daily' ? setDailyData : tf === '30m' ? setBars30m : setBars5m;
      setter((prev) => ({ ...prev, loading: true, error: null }));
      try {
        if (tf === 'daily') {
          // Prefer enriched daily bars from PivotTrader's main stock endpoint (includes RS line, ATR, etc.)
          try {
            const stockRes = await fetch(
              `${API_BASE}/api/stocks/${encodeURIComponent(sym)}/prices?limit=3500`
            );
            if (stockRes.ok) {
              const stockBars = await stockRes.json();
              if (Array.isArray(stockBars) && stockBars.length > 0) {
                setter({
                  bars: stockBars,
                  source: 'duckdb',
                  loading: false,
                  error: null,
                  needsAlpacaKey: false,
                });
                return;
              }
            }
          } catch {}
        }

        const params = new URLSearchParams({
          symbol: sym,
          timeframe: tf,
          entry_date: entryDate,
        });
        if (forceRefresh) params.set('force_refresh', 'true');
        const res = await fetch(`${API_BASE}/api/trade-study/bars?${params.toString()}`);
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        setter({
          bars: Array.isArray(data.bars) ? data.bars : [],
          source: data.source || '',
          loading: false,
          error: data.error || null,
          needsAlpacaKey: Boolean(data.needs_alpaca_key),
        });
      } catch (err) {
        setter({
          bars: [],
          source: '',
          loading: false,
          error: err.message,
          needsAlpacaKey: false,
        });
      }
    },
    []
  );

  // Load Daily, 30m, and 5m bars whenever selected trade or context symbol changes
  useEffect(() => {
    if (!selectedTrade || !activeSymbol) return;
    fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, 'daily', false);
    fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '30m', false);
    fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '5m', false);
  }, [selectedTrade?.id, selectedTrade?.entry_date, activeSymbol, fetchBarsForTimeframe]);

  // CRUD Handlers
  const handleSaveTrade = async (payload, existingId) => {
    const url = existingId
      ? `${API_BASE}/api/trade-study/trades/${existingId}`
      : `${API_BASE}/api/trade-study/trades`;
    const method = existingId ? 'PUT' : 'POST';
    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const saved = await res.json();
    if (!res.ok) throw new Error(saved.detail || 'Save failed');

    setTrades((prev) => {
      if (existingId) {
        return prev.map((t) => (t.id === existingId ? saved : t));
      }
      return [saved, ...prev];
    });
    setSelectedId(saved.id);
    if (saved.trader) setTraderFilter(saved.trader.trim());
    setContextSymbol('TICKER');
  };

  const handleQuickPatch = async (tradeId, patch) => {
    const res = await fetch(`${API_BASE}/api/trade-study/trades/${tradeId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
    if (res.ok) {
      const updated = await res.json();
      setTrades((prev) => prev.map((t) => (t.id === tradeId ? updated : t)));
    }
  };

  const handleDeleteTrade = async (tradeId) => {
    if (!window.confirm('Delete this captured trade study?')) return;
    const res = await fetch(`${API_BASE}/api/trade-study/trades/${tradeId}`, {
      method: 'DELETE',
    });
    if (res.ok) {
      setTrades((prev) => prev.filter((t) => t.id !== tradeId));
    }
  };

  const handleSaveNotes = async () => {
    if (!selectedTrade) return;
    setSavingNotes(true);
    try {
      await handleQuickPatch(selectedTrade.id, { notes: draftNotes });
    } finally {
      setSavingNotes(false);
    }
  };

  const handleAddTimelineNote = async (e) => {
    e.preventDefault();
    if (!selectedTrade || !newNoteText.trim()) return;
    setAddingNote(true);
    try {
      const res = await fetch(`${API_BASE}/api/trade-study/trades/${selectedTrade.id}/timeline`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          date: selectedTrade.entry_date,
          timestamp: newNoteTs.trim() || selectedTrade.video_timestamp || '00:00',
          ticker: newNoteTicker.trim().toUpperCase() || selectedTrade.symbol,
          text: newNoteText.trim(),
          video_url: selectedTrade.video_url,
        }),
      });
      if (res.ok) {
        const updated = await res.json();
        setTrades((prev) => prev.map((t) => (t.id === selectedTrade.id ? updated : t)));
        setNewNoteTs('');
        setNewNoteText('');
      }
    } finally {
      setAddingNote(false);
    }
  };

  const handleDeleteTimelineNote = async (noteId) => {
    if (!selectedTrade) return;
    const res = await fetch(
      `${API_BASE}/api/trade-study/trades/${selectedTrade.id}/timeline/${noteId}`,
      { method: 'DELETE' }
    );
    if (res.ok) {
      const updated = await res.json();
      setTrades((prev) => prev.map((t) => (t.id === selectedTrade.id ? updated : t)));
    }
  };

  const handleJumpToTimestamp = (seconds, overrideUrl) => {
    const vidId =
      extractYoutubeId(overrideUrl) ||
      selectedTrade?.video_id ||
      extractYoutubeId(selectedTrade?.video_url);
    if (!vidId) return;
    if (rightPanelCollapsed) {
      setRightPanelCollapsed(false);
    }
    setVideoState((prev) => ({
      videoId: vidId,
      seconds: Number(seconds || 0),
      autoplay: true,
      seq: prev.seq + 1,
    }));
  };

  const handleSaveAlpaca = async (e) => {
    e.preventDefault();
    if (!alpacaKeyInput.trim() || !alpacaSecretInput.trim()) return;
    setSavingAlpaca(true);
    try {
      const res = await fetch(`${API_BASE}/api/trade-study/alpaca-config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          api_key: alpacaKeyInput.trim(),
          api_secret: alpacaSecretInput.trim(),
        }),
      });
      if (res.ok) {
        const status = await res.json();
        setAlpacaStatus(status);
        setAlpacaKeyInput('');
        setAlpacaSecretInput('');
        setAlpacaModalOpen(false);
        if (selectedTrade && activeSymbol) {
          fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '30m', true);
          fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '5m', true);
        }
      }
    } finally {
      setSavingAlpaca(false);
    }
  };

  // Prepare DailyChart (CandlestickChart) data & overlays
  // CandlestickChart expects each bar to have `time` ('YYYY-MM-DD')
  const dailyChartBars = useMemo(() => {
    const raw = dailyData.bars || [];
    if (!raw.length) return [];
    const seen = new Set();
    const normalized = [];
    for (const b of raw) {
      const t = String(b.time || b.date || '').slice(0, 10);
      if (!t || seen.has(t)) continue;
      if (blindReplay && selectedTrade?.entry_date && t > selectedTrade.entry_date) continue;
      seen.add(t);
      normalized.push({
        ...b,
        time: t,
        date: t,
        open: Number(b.open),
        high: Number(b.high),
        low: Number(b.low),
        close: Number(b.close),
        volume: Number(b.volume || 0),
      });
    }
    normalized.sort((a, b) => a.time.localeCompare(b.time));
    return normalized;
  }, [dailyData.bars, blindReplay, selectedTrade?.entry_date]);

  const dailyTradeExecutions = useMemo(() => {
    if (!selectedTrade?.entry_date) return null;
    const isShort = selectedTrade.direction === 'SHORT';
    const entrySide = isShort ? 'SELL' : 'BUY';
    const exitSide = isShort ? 'BUY' : 'SELL';
    const execs = [
      {
        trade_date: selectedTrade.entry_date,
        side: entrySide,
        price: selectedTrade.entry_price,
      },
    ];
    if (!isBenchmark) {
      if (showExits && selectedTrade.exit_date && (!blindReplay || selectedTrade.exit_date <= selectedTrade.entry_date)) {
        execs.push({
          trade_date: selectedTrade.exit_date,
          side: exitSide,
          price: selectedTrade.exit_price,
        });
      }
      if (Array.isArray(selectedTrade.executions)) {
        for (const ex of selectedTrade.executions) {
          const t = (ex.type || '').toUpperCase();
          if (t === 'ADD' && !showAdds) continue;
          if (t === 'TRIM' && !showTrims) continue;
          if (t === 'EXIT' && !showExits) continue;
          if (t === 'ENTRY') continue;
          const d = ex.date || selectedTrade.entry_date;
          if (blindReplay && d > selectedTrade.entry_date) continue;
          execs.push({
            trade_date: d,
            side: t === 'ADD' ? entrySide : exitSide,
            price: ex.price,
          });
        }
      }
    }
    return execs;
  }, [selectedTrade, isBenchmark, blindReplay, showAdds, showTrims, showExits]);

  const dailyTradePriceLines = useMemo(() => {
    if (!selectedTrade || isBenchmark) return null;
    const lines = {};
    if (selectedTrade.entry_price) lines.avg_entry = selectedTrade.entry_price;
    if (showStop && selectedTrade.stop_price) lines.initial_stop = selectedTrade.stop_price;
    if (showExits && selectedTrade.exit_price) lines.avg_exit = selectedTrade.exit_price;
    return Object.keys(lines).length ? lines : null;
  }, [selectedTrade, isBenchmark, showStop, showExits]);

  // Group timeline notes by date
  const groupedTimeline = useMemo(() => {
    const items = selectedTrade?.timeline || [];
    const q = timelineSearch.trim().toLowerCase();
    const filtered = q
      ? items.filter(
          (n) =>
            (n.text || '').toLowerCase().includes(q) ||
            (n.ticker || '').toLowerCase().includes(q) ||
            (n.timestamp || '').includes(q)
        )
      : items;

    const map = new Map();
    for (const item of filtered) {
      const d = item.date || selectedTrade?.entry_date || 'Stream';
      if (!map.has(d)) map.set(d, []);
      map.get(d).push(item);
    }
    return Array.from(map.entries());
  }, [selectedTrade, timelineSearch]);

  const embedUrl = videoState.videoId
    ? `https://www.youtube.com/embed/${videoState.videoId}?start=${videoState.seconds}&autoplay=${
        videoState.autoplay ? 1 : 0
      }&rel=0&modestbranding=1`
    : null;

  return (
    <div className={`ts-root ${rightPanelCollapsed ? 'right-collapsed' : ''}`}>
      {/* LEFT SIDEBAR: Trade Library */}
      <aside className="ts-sidebar">
        <div className="ts-sidebar-header">
          <div className="ts-sidebar-title">
            <span>Trade Study</span>
            <span className="ts-count-badge">{filteredTrades.length}</span>
          </div>
          <div style={{ display: 'flex', gap: 5 }}>
            <button
              className="ts-icon-btn"
              onClick={() => setAlpacaModalOpen(true)}
              title={
                alpacaStatus.configured
                  ? `Alpaca SIP connected (${alpacaStatus.masked_key})`
                  : 'Configure Free Alpaca API Key for 7+ yrs 5m/30m history'
              }
              style={{
                borderColor: alpacaStatus.configured
                  ? 'rgba(16, 185, 129, 0.5)'
                  : 'rgba(245, 158, 11, 0.5)',
                color: alpacaStatus.configured ? '#34d399' : '#fbbf24',
              }}
            >
              🔑
            </button>
            <button
              className="ts-btn-primary ts-btn-sm"
              onClick={() => {
                setEditingTrade(null);
                setTradeModalOpen(true);
              }}
            >
              + Add
            </button>
          </div>
        </div>

        <div className="ts-sidebar-controls">
          <input
            className="ts-input-sm"
            placeholder="Search ticker, setup, notes..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="ts-select-sm"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
          >
            <option value="date_desc">Entry Date (Newest)</option>
            <option value="date_asc">Entry Date (Oldest)</option>
            <option value="gain_desc">% Gain (Highest)</option>
            <option value="r_desc">R-Multiple (Highest)</option>
          </select>

          <div className="ts-chip-group">
            {traderCategories.map(([name, count]) => (
              <button
                key={name}
                className={`ts-chip ts-chip-trader ${traderFilter === name ? 'active' : ''}`}
                onClick={() => setTraderFilter(name)}
              >
                {name} ({count})
              </button>
            ))}
          </div>

          <div className="ts-chip-group">
            {SETUP_CHIPS.map((chip) => (
              <button
                key={chip}
                className={`ts-chip ${setupFilter === chip ? 'active' : ''}`}
                onClick={() => setSetupFilter(chip)}
              >
                {chip}
              </button>
            ))}
          </div>

          <div className="ts-chip-group">
            {STATUS_CHIPS.map((chip) => (
              <button
                key={chip}
                className={`ts-chip ts-chip-status ${statusFilter === chip ? 'active' : ''}`}
                onClick={() => setStatusFilter(chip)}
              >
                {chip}
              </button>
            ))}
          </div>
        </div>

        <div className="ts-trade-list custom-scrollbar">
          {loadingTrades && (
            <div style={{ padding: 16, fontSize: 12, color: '#64748b', textAlign: 'center' }}>
              Loading trades...
            </div>
          )}
          {!loadingTrades && !filteredTrades.length && (
            <div style={{ padding: 16, fontSize: 12, color: '#64748b', textAlign: 'center' }}>
              No trades match filter. Click <strong>+ Add</strong> to capture a stream trade.
            </div>
          )}
          {filteredTrades.map((t) => {
            const isSelected = t.id === selectedId;
            const isShort = t.direction === 'SHORT';
            const gainClass =
              t.gain_pct > 0 ? 'pos' : t.gain_pct < 0 ? 'neg' : 'neutral';
            return (
              <div
                key={t.id}
                className={`ts-trade-card ${isSelected ? 'selected' : ''}`}
                onClick={() => {
                  setSelectedId(t.id);
                  setContextSymbol('TICKER');
                }}
              >
                <div className="ts-trade-card-top">
                  <div className="ts-trade-card-sym">
                    <span>{t.symbol}</span>
                    <span className={`ts-setup-pill ${isShort ? 'short' : 'long'}`}>
                      {t.setup_type}
                    </span>
                    {t.traded_symbol && (
                      <span className="ts-proxy-tag">via {t.traded_symbol}</span>
                    )}
                  </div>
                  <span className={`ts-gain-val ${gainClass}`}>
                    {t.gain_pct !== null && t.gain_pct !== undefined
                      ? `${t.gain_pct > 0 ? '+' : ''}${t.gain_pct.toFixed(1)}%`
                      : t.status}
                  </span>
                </div>
                <div className="ts-trade-card-bottom">
                  <span>
                    {t.entry_date}
                    {t.entry_time ? ` · ${t.entry_time}` : ''}
                  </span>
                  <span className="ts-card-badges">
                    {t.video_timestamp && (
                      <span title="Video timestamp">🎬 {t.video_timestamp}</span>
                    )}
                    {t.study_status === 'STUDIED' && <span title="Studied">✅</span>}
                    {t.saved && <span title="Saved">⭐</span>}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </aside>

      {/* CENTER WORKSPACE */}
      <main className="ts-center">
        {!selectedTrade ? (
          <div className="ts-empty-state">
            <h2>Martin Luk / Stream Trade Study</h2>
            <p style={{ maxWidth: 420, fontSize: 13, lineHeight: 1.5 }}>
              Capture trades from stream videos with their Daily, 30-min, and 5-min charts,
              exact entry timestamps, execution stats, and clickable stream quotes.
            </p>
            <div style={{ display: 'flex', gap: 10 }}>
              <button
                className="ts-btn-primary"
                onClick={() => {
                  setEditingTrade(null);
                  setTradeModalOpen(true);
                }}
              >
                + Capture First Trade
              </button>
              {!alpacaStatus.configured && (
                <button className="ts-btn-ghost" onClick={() => setAlpacaModalOpen(true)}>
                  🔑 Setup Free Alpaca API (7+ yrs 5m/30m)
                </button>
              )}
            </div>
          </div>
        ) : (
          <>
            {/* Top Toolbar */}
            <div className="ts-toolbar">
              <div className="ts-toolbar-group">
                <button
                  className={`ts-seg-btn ${viewMode === 'split' ? 'active' : ''}`}
                  onClick={() => setViewMode('split')}
                >
                  D + 30m + 5m
                </button>
                <button
                  className={`ts-seg-btn ${viewMode === 'dmw' ? 'active' : ''}`}
                  onClick={() => setViewMode('dmw')}
                  title="Daily + Monthly + Weekly (Watchlist layout)"
                >
                  D + M + W
                </button>
                <button
                  className={`ts-seg-btn ${viewMode === 'daily' ? 'active' : ''}`}
                  onClick={() => setViewMode('daily')}
                >
                  D
                </button>
                <button
                  className={`ts-seg-btn ${viewMode === '30m' ? 'active' : ''}`}
                  onClick={() => setViewMode('30m')}
                >
                  30M
                </button>
                <button
                  className={`ts-seg-btn ${viewMode === '5m' ? 'active' : ''}`}
                  onClick={() => setViewMode('5m')}
                >
                  5M
                </button>
                {(viewMode === 'split' || viewMode === 'dmw' || viewMode === 'daily') && (
                  <button
                    className={`ts-seg-btn ${showSpyChart ? 'active-blue' : ''}`}
                    onClick={() => setShowSpyChart((v) => !v)}
                    title="Toggle synced SPY comparison panel above Daily chart"
                  >
                    + SPY
                  </button>
                )}
              </div>

              <div className="ts-toolbar-group">
                {['TICKER', 'QQQ', 'SPY', 'IWM'].map((sym) => (
                  <button
                    key={sym}
                    className={`ts-seg-btn ${contextSymbol === sym ? 'active-blue' : ''}`}
                    onClick={() => setContextSymbol(sym)}
                  >
                    {sym === 'TICKER' ? selectedTrade.symbol : sym}
                  </button>
                ))}
              </div>

              <div className="ts-toolbar-group">
                <button
                  className={`ts-toggle-pill ${showStop ? 'on' : ''}`}
                  onClick={() => setShowStop((v) => !v)}
                >
                  • STOP
                </button>
                <button
                  className={`ts-toggle-pill ${showAdds ? 'on' : ''}`}
                  onClick={() => setShowAdds((v) => !v)}
                >
                  • ADDS
                </button>
                <button
                  className={`ts-toggle-pill ${showTrims ? 'on' : ''}`}
                  onClick={() => setShowTrims((v) => !v)}
                >
                  • TRIMS
                </button>
                <button
                  className={`ts-toggle-pill ${showExits ? 'on' : ''}`}
                  onClick={() => setShowExits((v) => !v)}
                >
                  • EXITS
                </button>
                <button
                  className={`ts-seg-btn ${blindReplay ? 'active-amber' : ''}`}
                  onClick={() => setBlindReplay((v) => !v)}
                  title="Hide bars after entry time for blind chart study"
                >
                  {blindReplay ? '👁 Reveal After Entry' : '🙈 Blind Replay'}
                </button>
              </div>

              <div className="ts-toolbar-group">
                <button
                  className={`ts-seg-btn ${selectedTrade.study_status === 'STUDIED' ? 'active' : ''}`}
                  onClick={() =>
                    handleQuickPatch(selectedTrade.id, {
                      study_status:
                        selectedTrade.study_status === 'STUDIED' ? 'UNSEEN' : 'STUDIED',
                    })
                  }
                >
                  {selectedTrade.study_status === 'STUDIED' ? '✓ Studied' : 'Mark Studied'}
                </button>
                <button
                  className={`ts-seg-btn ${selectedTrade.saved ? 'active-amber' : ''}`}
                  onClick={() =>
                    handleQuickPatch(selectedTrade.id, { saved: !selectedTrade.saved })
                  }
                  title="Bookmark trade"
                >
                  {selectedTrade.saved ? '★' : '☆'}
                </button>
                <button
                  className="ts-seg-btn"
                  onClick={() => {
                    setEditingTrade(selectedTrade);
                    setTradeModalOpen(true);
                  }}
                >
                  Edit
                </button>
                <button
                  className="ts-btn-danger"
                  onClick={() => handleDeleteTrade(selectedTrade.id)}
                >
                  Del
                </button>
                <button
                  className={`ts-seg-btn ${!rightPanelCollapsed ? 'active-blue' : ''}`}
                  onClick={() => setRightPanelCollapsed((v) => !v)}
                  title={rightPanelCollapsed ? 'Expand video & stats panel' : 'Collapse video & stats panel'}
                >
                  {rightPanelCollapsed ? '◀ Video' : 'Video ▶'}
                </button>
              </div>
            </div>

            {/* Charts Area */}
            <div className="ts-charts-area">
              {(viewMode === 'split' || viewMode === 'dmw' || viewMode === 'daily') && (
                <div className="ts-chart-pane ts-daily-stock-pane">
                  <MultiTimeframeChart
                    data={dailyChartBars}
                    symbol={activeSymbol}
                    asOfDate={selectedTrade.entry_date}
                    asOfPositionRatio={0.62}
                    setupName={selectedTrade.setup_type}
                    showMultiCharts={viewMode === 'split' || viewMode === 'dmw'}
                    multiChartTopPct={multiChartTopPct}
                    onMultiChartTopPctChange={handleMultiChartTopPctChange}
                    showSpyChart={showSpyChart}
                    onToggleSpyChart={() => setShowSpyChart((v) => !v)}
                    spyChartPct={spyChartPct}
                    onSpyChartPctChange={setSpyChartPct}
                    loadingPrices={dailyData.loading}
                    showVolumeProfile={viewMode === 'daily'}
                    showYearlyThumbnail={false}
                    showPriceLine={false}
                    tradeExecutions={dailyTradeExecutions}
                    tradePriceLines={dailyTradePriceLines}
                    customBottomCharts={
                      viewMode === 'split' ? (
                        <div
                          style={{
                            display: 'flex',
                            flexDirection: 'row',
                            width: '100%',
                            height: '100%',
                            minHeight: 0,
                            gap: '6px',
                          }}
                        >
                          <StudyChartPane
                            title="30m"
                            timeframe="30m"
                            symbol={activeSymbol}
                            bars={bars30m.bars}
                            source={bars30m.source}
                            loading={bars30m.loading}
                            error={bars30m.error}
                            needsAlpacaKey={bars30m.needsAlpacaKey}
                            onOpenAlpacaConfig={() => setAlpacaModalOpen(true)}
                            onRefresh={() =>
                              fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '30m', true)
                            }
                            trade={selectedTrade}
                            isBenchmark={isBenchmark}
                            blindReplay={blindReplay}
                            showStop={showStop}
                            showAdds={showAdds}
                            showTrims={showTrims}
                            showExits={showExits}
                          />
                          <StudyChartPane
                            title="5m"
                            timeframe="5m"
                            symbol={activeSymbol}
                            bars={bars5m.bars}
                            source={bars5m.source}
                            loading={bars5m.loading}
                            error={bars5m.error}
                            needsAlpacaKey={bars5m.needsAlpacaKey}
                            onOpenAlpacaConfig={() => setAlpacaModalOpen(true)}
                            onRefresh={() =>
                              fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '5m', true)
                            }
                            trade={selectedTrade}
                            isBenchmark={isBenchmark}
                            blindReplay={blindReplay}
                            showStop={showStop}
                            showAdds={showAdds}
                            showTrims={showTrims}
                            showExits={showExits}
                          />
                        </div>
                      ) : null
                    }
                  />
                </div>
              )}

              {viewMode === '30m' && (
                <StudyChartPane
                  title="30m"
                  timeframe="30m"
                  symbol={activeSymbol}
                  bars={bars30m.bars}
                  source={bars30m.source}
                  loading={bars30m.loading}
                  error={bars30m.error}
                  needsAlpacaKey={bars30m.needsAlpacaKey}
                  onOpenAlpacaConfig={() => setAlpacaModalOpen(true)}
                  onRefresh={() =>
                    fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '30m', true)
                  }
                  trade={selectedTrade}
                  isBenchmark={isBenchmark}
                  blindReplay={blindReplay}
                  showStop={showStop}
                  showAdds={showAdds}
                  showTrims={showTrims}
                  showExits={showExits}
                />
              )}

              {viewMode === '5m' && (
                <StudyChartPane
                  title="5m"
                  timeframe="5m"
                  symbol={activeSymbol}
                  bars={bars5m.bars}
                  source={bars5m.source}
                  loading={bars5m.loading}
                  error={bars5m.error}
                  needsAlpacaKey={bars5m.needsAlpacaKey}
                  onOpenAlpacaConfig={() => setAlpacaModalOpen(true)}
                  onRefresh={() =>
                    fetchBarsForTimeframe(activeSymbol, selectedTrade.entry_date, '5m', true)
                  }
                  trade={selectedTrade}
                  isBenchmark={isBenchmark}
                  blindReplay={blindReplay}
                  showStop={showStop}
                  showAdds={showAdds}
                  showTrims={showTrims}
                  showExits={showExits}
                />
              )}
            </div>

            {/* Bottom Stream Timeline */}
            <section className={`ts-timeline-panel ${timelineCollapsed ? 'collapsed' : ''}`}>
              <div className="ts-timeline-header">
                <div className="ts-timeline-title">
                  <button
                    className="ts-collapse-toggle"
                    onClick={() => setTimelineCollapsed((v) => !v)}
                    title={timelineCollapsed ? 'Expand Stream Timeline' : 'Collapse Stream Timeline'}
                  >
                    <span>{timelineCollapsed ? '▸' : '▾'}</span>
                    <span>Stream Timeline</span>
                  </button>
                  <span className="ts-count-badge">
                    {(selectedTrade.timeline || []).length} notes
                  </span>
                </div>
                {!timelineCollapsed && (
                  <input
                    className="ts-input-sm"
                    style={{ maxWidth: 220 }}
                    placeholder="Filter timeline quotes..."
                    value={timelineSearch}
                    onChange={(e) => setTimelineSearch(e.target.value)}
                  />
                )}
              </div>

              {!timelineCollapsed && (
                <>
                  <div className="ts-timeline-list custom-scrollbar">
                    {!groupedTimeline.length && (
                      <div style={{ fontSize: 12, color: '#64748b', padding: '10px 0' }}>
                        No timestamped stream quotes yet. Add one below while watching the stream!
                      </div>
                    )}
                    {groupedTimeline.map(([dateKey, items]) => (
                      <React.Fragment key={dateKey}>
                        <div className="ts-timeline-date-hdr">
                          <span>
                            {dateKey}
                            {dateKey === selectedTrade.entry_date ? ' · Entry Day' : ''}
                          </span>
                          <span style={{ color: '#64748b', fontWeight: 500 }}>
                            {items.length} mention{items.length === 1 ? '' : 's'}
                          </span>
                        </div>
                        {items.map((item) => (
                          <div key={item.id} className="ts-timeline-row">
                            <button
                              className="ts-play-ts-btn"
                              onClick={() => handleJumpToTimestamp(item.seconds, item.video_url)}
                              title="Jump video to this timestamp"
                            >
                              ▶ {item.timestamp || '00:00'}
                            </button>
                            {item.ticker && (
                              <span className="ts-timeline-ticker">{item.ticker}</span>
                            )}
                            <span className="ts-timeline-text">{item.text}</span>
                            <button
                              className="ts-icon-btn"
                              onClick={() => handleDeleteTimelineNote(item.id)}
                              title="Delete note"
                            >
                              ✕
                            </button>
                          </div>
                        ))}
                      </React.Fragment>
                    ))}
                  </div>

                  <form className="ts-timeline-addbar" onSubmit={handleAddTimelineNote}>
                    <input
                      className="ts-input-sm"
                      style={{ width: 82 }}
                      placeholder="1:04:59"
                      value={newNoteTs}
                      onChange={(e) => setNewNoteTs(e.target.value)}
                    />
                    <input
                      className="ts-input-sm"
                      style={{ width: 72 }}
                      placeholder={selectedTrade.symbol}
                      value={newNoteTicker}
                      onChange={(e) => setNewNoteTicker(e.target.value.toUpperCase())}
                    />
                    <input
                      className="ts-input-sm"
                      style={{ flex: 1 }}
                      placeholder="Add timestamped quote or execution commentary..."
                      value={newNoteText}
                      onChange={(e) => setNewNoteText(e.target.value)}
                    />
                    <button
                      type="submit"
                      className="ts-btn-primary ts-btn-sm"
                      disabled={addingNote || !newNoteText.trim()}
                    >
                      + Add Note
                    </button>
                  </form>
                </>
              )}
            </section>
          </>
        )}
      </main>

      {/* RIGHT SIDEBAR: Video + Execution Stats + Study Notes */}
      {!rightPanelCollapsed && (
      <aside className="ts-right custom-scrollbar">
        <div className="ts-right-header">
          <span>Stream Video &amp; Stats</span>
          <button
            className="ts-icon-btn"
            onClick={() => setRightPanelCollapsed(true)}
            title="Collapse right panel"
          >
            »
          </button>
        </div>
        <div className="ts-video-box">
          {embedUrl ? (
            <iframe
              key={`${videoState.videoId}_${videoState.seq}`}
              src={embedUrl}
              title="Stream Video"
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
              allowFullScreen
            />
          ) : (
            <div className="ts-video-placeholder">
              <div style={{ fontSize: 22 }}>🎬</div>
              <div>
                {selectedTrade
                  ? 'No YouTube URL attached. Click Edit to add a stream link.'
                  : 'Select or capture a trade to watch its stream clip.'}
              </div>
            </div>
          )}
        </div>

        {selectedTrade && (
          <>
            <div className="ts-right-section">
              <div className="ts-right-section-hdr">
                <span>Execution Stats</span>
                <span
                  className={`ts-status-pill ${
                    selectedTrade.status === 'STOPPED'
                      ? 'stopped'
                      : selectedTrade.status === 'OPEN'
                      ? 'open'
                      : ''
                  }`}
                >
                  {selectedTrade.status}
                </span>
              </div>

              <div className="ts-stats-grid">
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">Entry</div>
                  <div className="ts-stat-val">{fmtPrice(selectedTrade.entry_price)}</div>
                </div>
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">Stop</div>
                  <div className="ts-stat-val">{fmtPrice(selectedTrade.stop_price)}</div>
                </div>
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">Risk %</div>
                  <div className="ts-stat-val amber">
                    {selectedTrade.risk_pct !== null && selectedTrade.risk_pct !== undefined
                      ? `${selectedTrade.risk_pct.toFixed(2)}%`
                      : '—'}
                  </div>
                </div>
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">Exit</div>
                  <div className="ts-stat-val">{fmtPrice(selectedTrade.exit_price)}</div>
                </div>
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">Gain %</div>
                  <div
                    className={`ts-stat-val ${
                      selectedTrade.gain_pct > 0
                        ? 'pos'
                        : selectedTrade.gain_pct < 0
                        ? 'neg'
                        : ''
                    }`}
                  >
                    {selectedTrade.gain_pct !== null && selectedTrade.gain_pct !== undefined
                      ? `${selectedTrade.gain_pct > 0 ? '+' : ''}${selectedTrade.gain_pct.toFixed(1)}%`
                      : '—'}
                  </div>
                </div>
                <div className="ts-stat-cell">
                  <div className="ts-stat-label">R:R / Hold</div>
                  <div className="ts-stat-val">
                    {selectedTrade.r_multiple !== null && selectedTrade.r_multiple !== undefined
                      ? `${selectedTrade.r_multiple}R`
                      : '—'}
                    {selectedTrade.hold_days !== null && selectedTrade.hold_days !== undefined
                      ? ` · ${selectedTrade.hold_days}d`
                      : ''}
                  </div>
                </div>
              </div>

              {selectedTrade.traded_symbol && (
                <div className="ts-proxy-banner">
                  Prices charted on <strong>{selectedTrade.symbol}</strong>; traded via{' '}
                  <strong>{selectedTrade.traded_symbol}</strong>.
                </div>
              )}

              {selectedTrade.video_url && (
                <div
                  style={{
                    marginTop: 8,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    fontSize: 11,
                  }}
                >
                  <button
                    className="ts-play-ts-btn"
                    onClick={() =>
                      handleJumpToTimestamp(
                        selectedTrade.video_seconds || 0,
                        selectedTrade.video_url
                      )
                    }
                  >
                    ▶ Entry Clip ({selectedTrade.video_timestamp || '00:00'})
                  </button>
                  <a
                    href={selectedTrade.video_url}
                    target="_blank"
                    rel="noreferrer"
                    style={{ color: '#38bdf8', textDecoration: 'none' }}
                  >
                    Open YouTube ↗
                  </a>
                </div>
              )}

              {Array.isArray(selectedTrade.executions) && selectedTrade.executions.length > 0 && (
                <div style={{ marginTop: 10 }}>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#94a3b8', marginBottom: 4 }}>
                    Executions
                  </div>
                  {selectedTrade.executions.map((ex, i) => (
                    <div
                      key={ex.id || i}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        fontSize: 11,
                        padding: '3px 0',
                        borderBottom: '1px solid rgba(148,163,184,0.08)',
                      }}
                    >
                      <span style={{ fontWeight: 700, color: '#e2e8f0' }}>
                        {ex.type} · {ex.date} {ex.time}
                      </span>
                      <span style={{ color: '#94a3b8' }}>
                        {ex.price ? fmtPrice(ex.price) : ''} {ex.note ? `(${ex.note})` : ''}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="ts-right-section" style={{ flex: 1 }}>
              <div className="ts-right-section-hdr">
                <span>Study Notes & Takeaways</span>
                <button
                  className="ts-btn-ghost ts-btn-sm"
                  onClick={handleSaveNotes}
                  disabled={savingNotes || draftNotes === (selectedTrade.notes || '')}
                >
                  {savingNotes
                    ? 'Saving...'
                    : draftNotes === (selectedTrade.notes || '')
                    ? 'Saved'
                    : 'Save Notes'}
                </button>
              </div>
              <textarea
                className="ts-notes-textarea"
                value={draftNotes}
                onChange={(e) => setDraftNotes(e.target.value)}
                onBlur={() => {
                  if (draftNotes !== (selectedTrade.notes || '')) handleSaveNotes();
                }}
                placeholder="Write your breakdown of Martin's entry: daily context, 30m tightness, 5m trigger, stop placement, and lessons..."
              />
            </div>
          </>
        )}
      </aside>
      )}

      {/* Add / Edit Captured Trade Modal */}
      <TradeStudyModal
        isOpen={tradeModalOpen}
        initialTrade={editingTrade}
        existingTraders={traderCategories.map(([name]) => name)}
        onClose={() => {
          setTradeModalOpen(false);
          setEditingTrade(null);
        }}
        onSave={handleSaveTrade}
      />

      {/* Alpaca Free API Config Modal */}
      {alpacaModalOpen && (
        <div className="ts-modal-backdrop" onClick={() => setAlpacaModalOpen(false)}>
          <div className="ts-modal ts-modal-sm" onClick={(e) => e.stopPropagation()}>
            <div className="ts-modal-header">
              <h3>Alpaca Free Market Data API</h3>
              <button className="ts-icon-btn" onClick={() => setAlpacaModalOpen(false)}>
                ✕
              </button>
            </div>
            <form onSubmit={handleSaveAlpaca} className="ts-modal-body">
              <p style={{ margin: 0, fontSize: 12, color: '#94a3b8', lineHeight: 1.5 }}>
                Connect a free Alpaca Paper Trading API key to pull{' '}
                <strong>7+ years (back to 2016)</strong> of consolidated US SIP{' '}
                <strong>5-min &amp; 30-min</strong> historical bars. Bars are cached locally under{' '}
                <code>data/study_intraday/</code>.
              </p>
              {alpacaStatus.configured && (
                <div className="ts-proxy-banner">
                  Currently configured: <strong>{alpacaStatus.masked_key}</strong> (
                  {alpacaStatus.source})
                </div>
              )}
              <label className="ts-field">
                <span>API Key ID</span>
                <input
                  type="text"
                  value={alpacaKeyInput}
                  onChange={(e) => setAlpacaKeyInput(e.target.value)}
                  placeholder="PK..."
                  required
                />
              </label>
              <label className="ts-field">
                <span>API Secret Key</span>
                <input
                  type="password"
                  value={alpacaSecretInput}
                  onChange={(e) => setAlpacaSecretInput(e.target.value)}
                  placeholder="Enter Alpaca secret key"
                  required
                />
              </label>
              <div className="ts-modal-footer">
                <button
                  type="button"
                  className="ts-btn-ghost"
                  onClick={() => setAlpacaModalOpen(false)}
                >
                  Close
                </button>
                <button type="submit" className="ts-btn-primary" disabled={savingAlpaca}>
                  {savingAlpaca ? 'Saving...' : 'Save Alpaca Credentials'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
