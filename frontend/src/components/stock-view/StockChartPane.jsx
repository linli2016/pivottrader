import React, { forwardRef } from 'react';
import StockInfo from './StockInfo';
import MultiTimeframeChart from './MultiTimeframeChart';

/**
 * StockChartPane - The primary chart area combining StockInfo header and MultiTimeframeChart.
 */
const StockChartPane = forwardRef(function StockChartPane({
  stock,
  stockDetail = null,
  stockPrices = [],
  loadingPrices = false,
  asOfDate = null,
  asOfPositionRatio = null,
  setupName = null,
  marketRegime = null,
  // Watchlist props
  onToggleWatchlist = null,
  isWatchlistSaved = false,
  watchlistFlag = null,
  // Multi-chart toggle & split state
  showMultiCharts = true,
  onToggleMultiCharts = null,
  multiChartTopPct = 62,
  onMultiChartTopPctChange = null,
  // S&P 500 (SPY) overlay panel toggle & split state
  showSpyChart = false,
  onToggleSpyChart = null,
  spyChartPct = 24,
  onSpyChartPctChange = null,
  // Inspector drawer toggle
  isDetailCollapsed = true,
  onToggleDetail = null,
  // Group navigation
  onSelectGroup = null,
  // Header extra elements
  headerExtra = null,
  headerEndExtra = null,
  showEarningsBadge = true,
  // Chart specific props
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
}, ref) {
  const symbol = stock?.symbol || stock?.ticker || (typeof stock === 'string' ? stock : '');
  const companyName = stock?.name || stockDetail?.metadata?.name || symbol;

  return (
    <div className="stock-view-chart-pane">
      {/* Top Header Bar */}
      <StockInfo
        stock={stock}
        stockDetail={stockDetail}
        stockPrices={stockPrices}
        loadingPrices={loadingPrices}
        onToggleWatchlist={onToggleWatchlist}
        isWatchlistSaved={isWatchlistSaved}
        watchlistFlag={watchlistFlag}
        showMultiCharts={showMultiCharts}
        onToggleMultiCharts={onToggleMultiCharts}
        showSpyChart={showSpyChart}
        onToggleSpyChart={onToggleSpyChart}
        isDetailCollapsed={isDetailCollapsed}
        onToggleDetail={onToggleDetail}
        onSelectGroup={onSelectGroup}
        asOfDate={asOfDate}
        setupName={setupName}
        marketRegime={marketRegime}
        headerExtra={headerExtra}
        headerEndExtra={headerEndExtra}
        showEarningsBadge={showEarningsBadge}
      />

      {/* Main Chart Area */}
      <MultiTimeframeChart
        ref={ref}
        data={stockPrices}
        symbol={symbol}
        companyName={companyName}
        asOfDate={asOfDate}
        asOfPositionRatio={asOfPositionRatio}
        setupName={setupName}
        showMultiCharts={showMultiCharts}
        multiChartTopPct={multiChartTopPct}
        onMultiChartTopPctChange={onMultiChartTopPctChange}
        showSpyChart={showSpyChart}
        onToggleSpyChart={onToggleSpyChart}
        spyChartPct={spyChartPct}
        onSpyChartPctChange={onSpyChartPctChange}
        loadingPrices={loadingPrices}
        showVolumeProfile={showVolumeProfile}
        tradeExecutions={tradeExecutions}
        tradePriceLines={tradePriceLines}
        showScreenshotButton={showScreenshotButton}
        onScreenshotSaved={onScreenshotSaved}
        showYearlyThumbnail={showYearlyThumbnail}
        showRsLine={showRsLine}
        showEarnings={showEarnings}
        showSymbol={showSymbol}
        drawings={drawings}
        onDrawingsChange={onDrawingsChange}
      />
    </div>
  );
});

export default StockChartPane;

