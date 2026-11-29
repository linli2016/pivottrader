import React, { useState, useEffect, useRef, useCallback, useMemo, forwardRef } from 'react';
import StockChartPane from './StockChartPane';
import VerticalSplitter from './VerticalSplitter';
import StockDetailPanel from './StockDetailPanel';
import { fetchStockBundle, getCachedStockData } from './stockCache';
import './StockView.css';

/**
 * StockView - Unified, standalone & embedded stock viewer component.
 * Brings together StockChartPane (StockInfo + MultiTimeframeChart),
 * VerticalSplitter, and collapsible StockDetailPanel.
 */
const StockView = forwardRef(function StockView({
  // Stock identity
  stock = null,
  prices: externalPrices = null,
  detail: externalDetail = null,
  peersData: externalPeersData = null,
  loadingPrices: externalLoadingPrices = null,
  loadingDetail: externalLoadingDetail = null,
  // Callbacks
  onSelectStock = null,
  onSelectGroup = null,
  // Watchlist props
  targetWatchlistSymbols: propTargetWatchlistSymbols = null,
  targetWatchlistFlags = null,
  watchlistSymbols: propWatchlistSymbols = null,
  watchlistFlag: propWatchlistFlag = null,
  onToggleWatchlist = null,
  isWatchlistSaved: propIsWatchlistSaved = null,
  // Setup & regime props
  asOfDate = null,
  asOfPositionRatio = null,
  setupName = null,
  marketRegime = null,
  // Optional extra header elements (non-counter)
  headerExtra = null,
  headerEndExtra = null,
  showEarningsBadge = true,
  // Chart props
  tradeExecutions = null,
  tradePriceLines = null,
  showVolumeProfile = true,
  showScreenshotButton = false,
  onScreenshotSaved = null,
  showYearlyThumbnail = null,
  showRsLine = null,
  showEarnings = null,
  showSymbol = null,
  drawings = null,
  onDrawingsChange = null,
  defaultShowSpyChart = false,
  className = '',
  style = {},
}, ref) {
  const symbol = useMemo(() => {
    if (!stock) return '';
    return (stock.symbol || stock.ticker || (typeof stock === 'string' ? stock : '')).toUpperCase().trim();
  }, [stock]);

  // Initial data check from cache for instant 0ms mount
  const cachedBundle = useMemo(() => (symbol ? getCachedStockData(symbol) : null), [symbol]);

  // Data states (fallback to internal if external not provided)
  const [internalPrices, setInternalPrices] = useState(() => externalPrices || cachedBundle?.prices || []);
  const [internalDetail, setInternalDetail] = useState(() => externalDetail || cachedBundle?.detail || null);
  const [internalPeersData, setInternalPeersData] = useState(() => externalPeersData || cachedBundle?.peersData || null);
  const [internalLoadingPrices, setInternalLoadingPrices] = useState(false);
  const [internalLoadingDetail, setInternalLoadingDetail] = useState(false);

  // Sync external props if provided
  useEffect(() => {
    if (externalPrices !== null) setInternalPrices(externalPrices);
  }, [externalPrices]);

  useEffect(() => {
    if (externalDetail !== null) setInternalDetail(externalDetail);
  }, [externalDetail]);

  useEffect(() => {
    if (externalPeersData !== null) setInternalPeersData(externalPeersData);
  }, [externalPeersData]);

  // Auto-fetch data if symbol changes and external prices/detail are omitted
  useEffect(() => {
    if (!symbol) {
      setInternalPrices([]);
      setInternalDetail(null);
      setInternalPeersData(null);
      return;
    }

    const needsPrices = externalPrices === null;
    const needsDetail = externalDetail === null;

    if (!needsPrices && !needsDetail) return;

    const cached = getCachedStockData(symbol);
    if (cached) {
      if (needsPrices) setInternalPrices(cached.prices || []);
      if (needsDetail) {
        setInternalDetail(cached.detail || null);
        setInternalPeersData(cached.peersData || null);
      }
      return;
    }

    if (needsPrices) setInternalLoadingPrices(true);
    if (needsDetail) setInternalLoadingDetail(true);

    let isMounted = true;
    fetchStockBundle(symbol)
      .then((bundle) => {
        if (!isMounted) return;
        if (needsPrices) {
          setInternalPrices(bundle.prices || []);
          setInternalLoadingPrices(false);
        }
        if (needsDetail) {
          setInternalDetail(bundle.detail || null);
          setInternalPeersData(bundle.peersData || null);
          setInternalLoadingDetail(false);
        }
      })
      .catch(() => {
        if (!isMounted) return;
        if (needsPrices) setInternalLoadingPrices(false);
        if (needsDetail) setInternalLoadingDetail(false);
      });

    return () => {
      isMounted = false;
    };
  }, [symbol, externalPrices, externalDetail]);

  // Listen for pt-data-synced to refresh internal prices when externalPrices are not supplied
  useEffect(() => {
    if (!symbol || externalPrices !== null) return;
    let isMounted = true;
    const handleDataSynced = () => {
      fetchStockBundle(symbol, { forceRefresh: true })
        .then((bundle) => {
          if (!isMounted) return;
          setInternalPrices(bundle.prices || []);
          if (externalDetail === null) {
            setInternalDetail(bundle.detail || null);
            setInternalPeersData(bundle.peersData || null);
          }
        })
        .catch(() => {});
    };
    window.addEventListener('pt-data-synced', handleDataSynced);
    return () => {
      isMounted = false;
      window.removeEventListener('pt-data-synced', handleDataSynced);
    };
  }, [symbol, externalPrices, externalDetail]);

  const prices = externalPrices !== null ? externalPrices : internalPrices;
  const detail = externalDetail !== null ? externalDetail : internalDetail;
  const peersData = externalPeersData !== null ? externalPeersData : internalPeersData;
  const loadingPrices = externalLoadingPrices !== null ? externalLoadingPrices : internalLoadingPrices;

  // View state 1: Multi-charts (Daily vs 3-charts)
  const [showMultiCharts, setShowMultiCharts] = useState(() => {
    try {
      const saved = localStorage.getItem('pivot_watchlist_multicharts');
      return saved !== null ? saved === 'true' : true;
    } catch {
      return true;
    }
  });

  const handleToggleMultiCharts = useCallback(() => {
    setShowMultiCharts((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('pivot_watchlist_multicharts', String(next));
      } catch (_) {}
      return next;
    });
  }, []);

  // View state 2: Horizontal split percentage between Daily and Bottom charts
  const [multiChartTopPct, setMultiChartTopPct] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_markets_multichart_top_pct');
      if (saved) {
        const val = parseFloat(saved);
        if (!isNaN(val) && val >= 15 && val <= 85) return val;
      }
    } catch (_) {}
    return 62;
  });

  const handleMultiChartTopPctChange = useCallback((newPct) => {
    setMultiChartTopPct(newPct);
    try {
      localStorage.setItem('pt_markets_multichart_top_pct', String(newPct));
    } catch (_) {}
  }, []);

  // View state 2b: S&P 500 (SPY) overlay panel above DailyChart
  const spyStorageKey = defaultShowSpyChart ? 'pt_study_show_spy_panel' : 'pt_watchlist_show_spy_panel';
  const [showSpyChart, setShowSpyChart] = useState(() => {
    try {
      const saved = localStorage.getItem(spyStorageKey);
      return saved !== null ? saved === 'true' : Boolean(defaultShowSpyChart);
    } catch {
      return Boolean(defaultShowSpyChart);
    }
  });

  const handleToggleSpyChart = useCallback(() => {
    setShowSpyChart((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(spyStorageKey, String(next));
      } catch (_) {}
      return next;
    });
  }, [spyStorageKey]);

  const [spyChartPct, setSpyChartPct] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_spy_chart_height_pct');
      if (saved) {
        const val = parseFloat(saved);
        if (!isNaN(val) && val >= 12 && val <= 55) return val;
      }
    } catch (_) {}
    return 24;
  });

  const handleSpyChartPctChange = useCallback((newPct) => {
    setSpyChartPct(newPct);
    try {
      localStorage.setItem('pt_spy_chart_height_pct', String(newPct));
    } catch (_) {}
  }, []);

  // View state 3: Collapsible Inspector / Stock Detail Panel
  const [isDetailCollapsed, setIsDetailCollapsed] = useState(() => {
    try {
      const saved = localStorage.getItem('pivot_watchlist_right_panel_collapsed');
      return saved !== null ? saved === 'true' : true;
    } catch {
      return true;
    }
  });

  const handleToggleDetail = useCallback(() => {
    setIsDetailCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('pivot_watchlist_right_panel_collapsed', String(next));
      } catch (_) {}
      return next;
    });
  }, []);

  // View state 4: Detail Panel Width
  const [detailWidth, setDetailWidth] = useState(() => {
    try {
      const saved = localStorage.getItem('pt_watchlist_stock_detail_width');
      if (saved) {
        const val = parseInt(saved, 10);
        if (!isNaN(val) && val >= 320 && val <= 700) return val;
      }
    } catch (_) {}
    return 380;
  });

  // Vertical Resizing Splitter Logic
  const [isResizingDetail, setIsResizingDetail] = useState(false);
  const resizeStartXRef = useRef(0);
  const resizeStartWidthRef = useRef(380);

  const startResizingDetail = useCallback(
    (e) => {
      e.preventDefault();
      setIsResizingDetail(true);
      resizeStartXRef.current = e.clientX;
      resizeStartWidthRef.current = detailWidth;
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
    },
    [detailWidth]
  );

  useEffect(() => {
    const handleMouseMove = (e) => {
      if (!isResizingDetail) return;
      const delta = resizeStartXRef.current - e.clientX;
      const newWidth = Math.max(320, Math.min(650, resizeStartWidthRef.current + delta));
      setDetailWidth(newWidth);
    };

    const handleMouseUp = () => {
      if (isResizingDetail) {
        setIsResizingDetail(false);
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        try {
          localStorage.setItem('pt_watchlist_stock_detail_width', String(detailWidth));
        } catch (_) {}
      }
    };

    if (isResizingDetail) {
      window.addEventListener('mousemove', handleMouseMove);
      window.addEventListener('mouseup', handleMouseUp);
    }
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [isResizingDetail, detailWidth]);

  // Watchlist state
  const activeWatchlistSymbols = propTargetWatchlistSymbols || propWatchlistSymbols;
  const [internalTargetSymbols, setInternalTargetSymbols] = useState(() => new Set());

  // Auto-fetch symbols for watchlist when not supplied via prop
  useEffect(() => {
    if (activeWatchlistSymbols) return;
    let cancelled = false;
    const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';
    fetch(`${API_BASE}/api/watchlists/items`)
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => {
        if (!cancelled && Array.isArray(data)) {
          setInternalTargetSymbols(new Set(data.map((i) => (i.symbol || '').toUpperCase())));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [activeWatchlistSymbols]);

  const isWatchlistSaved = useMemo(() => {
    if (!symbol) return false;
    if (propIsWatchlistSaved !== null && propIsWatchlistSaved !== undefined) {
      return Boolean(propIsWatchlistSaved);
    }
    const cleanSym = symbol.toUpperCase().trim();
    const symSet = activeWatchlistSymbols || internalTargetSymbols;
    if (symSet) {
      if (typeof symSet.has === 'function') {
        return symSet.has(cleanSym);
      }
      if (Array.isArray(symSet)) {
        return symSet.some((s) => (s?.symbol || s).toUpperCase() === cleanSym);
      }
    }
    return false;
  }, [symbol, propIsWatchlistSaved, activeWatchlistSymbols, internalTargetSymbols]);

  const watchlistFlag = useMemo(() => {
    if (propWatchlistFlag !== null && propWatchlistFlag !== undefined) {
      return propWatchlistFlag;
    }
    if (stock?.flag_color) {
      return stock.flag_color;
    }
    if (!symbol) return null;
    const cleanSym = symbol.toUpperCase().trim();
    const flags = targetWatchlistFlags;
    if (flags) {
      if (typeof flags.get === 'function') return flags.get(cleanSym) || null;
      if (typeof flags === 'object' && flags[cleanSym]) return flags[cleanSym];
    }
    return null;
  }, [propWatchlistFlag, stock?.flag_color, symbol, targetWatchlistFlags]);

  const handleToggleWatchlistAction = useCallback(
    (sym, flagColor = undefined) => {
      if (!sym) return;
      const cleanSym = sym.toUpperCase().trim();
      if (!propTargetWatchlistSymbols) {
        setInternalTargetSymbols((prev) => {
          const next = new Set(prev);
          if (flagColor === 'REMOVE' || (flagColor === undefined && next.has(cleanSym))) next.delete(cleanSym);
          else next.add(cleanSym);
          return next;
        });
      }
      onToggleWatchlist?.(sym, flagColor);
    },
    [propTargetWatchlistSymbols, onToggleWatchlist]
  );

  const handleInspectTicker = useCallback(
    (targetSymbol) => {
      if (!targetSymbol) return;
      const cleanSym = targetSymbol.toUpperCase().trim();
      if (onSelectStock) {
        onSelectStock({ symbol: cleanSym });
      }
    },
    [onSelectStock]
  );

  return (
    <div
      className={`stock-view-root ${className}`}
      style={style}
    >
      {/* Primary Chart Area */}
      <StockChartPane
        ref={ref}
        stock={stock}
        stockDetail={detail}
        stockPrices={prices}
        loadingPrices={loadingPrices}
        asOfDate={asOfDate}
        asOfPositionRatio={asOfPositionRatio}
        setupName={setupName}
        marketRegime={marketRegime}
        onToggleWatchlist={handleToggleWatchlistAction}
        isWatchlistSaved={isWatchlistSaved}
        watchlistFlag={watchlistFlag}
        showMultiCharts={showMultiCharts}
        onToggleMultiCharts={handleToggleMultiCharts}
        multiChartTopPct={multiChartTopPct}
        onMultiChartTopPctChange={handleMultiChartTopPctChange}
        showSpyChart={showSpyChart}
        onToggleSpyChart={handleToggleSpyChart}
        spyChartPct={spyChartPct}
        onSpyChartPctChange={handleSpyChartPctChange}
        isDetailCollapsed={isDetailCollapsed}
        onToggleDetail={handleToggleDetail}
        onSelectGroup={onSelectGroup}
        headerExtra={headerExtra}
        headerEndExtra={headerEndExtra}
        showEarningsBadge={showEarningsBadge}
        tradeExecutions={tradeExecutions}
        tradePriceLines={tradePriceLines}
        showVolumeProfile={showVolumeProfile}
        showScreenshotButton={showScreenshotButton}
        onScreenshotSaved={onScreenshotSaved}
        showYearlyThumbnail={showYearlyThumbnail}
        showRsLine={showRsLine}
        showEarnings={showEarnings}
        showSymbol={showSymbol}
        drawings={drawings}
        onDrawingsChange={onDrawingsChange}
      />

      {/* Vertical Splitter */}
      {!isDetailCollapsed && symbol && (
        <VerticalSplitter
          isResizing={isResizingDetail}
          onMouseDown={startResizingDetail}
        />
      )}

      {/* Collapsible Stock Detail Inspector Panel */}
      {!isDetailCollapsed && symbol && (
        <StockDetailPanel
          stock={stock}
          stockDetail={detail}
          peersData={peersData}
          width={detailWidth}
          onClose={() => handleToggleDetail()}
          onSelectStock={onSelectStock}
          onInspectTicker={handleInspectTicker}
        />
      )}
    </div>
  );
});

export default StockView;

