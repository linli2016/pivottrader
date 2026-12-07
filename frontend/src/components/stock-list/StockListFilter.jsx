import React from 'react';

export default function StockListFilter({
  showIndustryFilter = false,
  selectedIndustry = 'ALL',
  onIndustryChange = () => {},
  industryCounts = [],
  showThemeFilter = false,
  selectedTheme = 'ALL',
  onThemeChange = () => {},
  themeStats = null,
  totalCount = 0,
  filterExtra = null,
  industryLabel = 'All Industry Groups',
  themeLabel = 'All Themes',
  isSelectMode = false,
  toggleSelectMode = () => {},
}) {
  if (!showIndustryFilter && !showThemeFilter && !filterExtra) {
    return null;
  }

  const renderedExtra = typeof filterExtra === 'function'
    ? filterExtra({ isSelectMode, toggleSelectMode })
    : filterExtra;

  const min3Count = industryCounts
    .filter(({ count }) => count >= 3)
    .reduce((sum, { count }) => sum + count, 0);

  const less3Count = industryCounts
    .filter(({ count }) => count < 3)
    .reduce((sum, { count }) => sum + count, 0);

  const themeCounts = themeStats?.counts || [];
  const anyThemeCount = themeStats?.anyThemeCount ?? 0;
  const themeMin3Count = themeStats?.min3Count ?? 0;
  const unthemedCount = themeStats?.unthemedCount ?? 0;

  return (
    <div className="stock-list-filter-bar">
      {showIndustryFilter && (
        <select
          value={selectedIndustry}
          onChange={(e) => onIndustryChange(e.target.value)}
          style={{
            width: '100%',
            padding: '5px 8px',
            background: 'rgba(30, 41, 59, 0.85)',
            color: selectedIndustry !== 'ALL' ? '#38bdf8' : 'var(--text-primary, #f8fafc)',
            border: selectedIndustry !== 'ALL' ? '1px solid #38bdf8' : '1px solid var(--border-color, rgba(255, 255, 255, 0.15))',
            borderRadius: '6px',
            fontSize: '11px',
            fontWeight: selectedIndustry !== 'ALL' ? '600' : '400',
            outline: 'none',
            cursor: 'pointer',
          }}
          title="Filter stocks by industry/group"
        >
          <option value="ALL">
            {industryLabel} ({totalCount})
          </option>
          <option value="MIN_3">
            Industry Groups (≥ 3) ({min3Count})
          </option>
          <option value="LESS_3">
            Industry Groups (&lt; 3) ({less3Count})
          </option>
          {industryCounts.map(({ industry, count }) => (
            <option key={industry} value={industry}>
              {industry} ({count})
            </option>
          ))}
        </select>
      )}

      {showThemeFilter && (
        <select
          value={selectedTheme}
          onChange={(e) => onThemeChange(e.target.value)}
          style={{
            width: '100%',
            padding: '5px 8px',
            background: 'rgba(30, 41, 59, 0.85)',
            color: selectedTheme !== 'ALL' ? '#10b981' : 'var(--text-primary, #f8fafc)',
            border: selectedTheme !== 'ALL' ? '1px solid #10b981' : '1px solid var(--border-color, rgba(255, 255, 255, 0.15))',
            borderRadius: '6px',
            fontSize: '11px',
            fontWeight: selectedTheme !== 'ALL' ? '600' : '400',
            outline: 'none',
            cursor: 'pointer',
          }}
          title="Filter stocks by momentum theme"
        >
          <option value="ALL">
            {themeLabel} ({totalCount})
          </option>
          <option value="ANY">
            Any Theme ({anyThemeCount})
          </option>
          <option value="MIN_3">
            Themes (≥ 3) ({themeMin3Count})
          </option>
          <option value="NONE">
            Unthemed ({unthemedCount})
          </option>
          {themeCounts.map(({ theme, count }) => (
            <option key={theme} value={theme}>
              {theme} ({count})
            </option>
          ))}
        </select>
      )}

      {renderedExtra}
    </div>
  );
}
