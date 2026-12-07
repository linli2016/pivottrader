/**
 * Shared helpers for many-to-many Theme counting and filtering in StockList & tabs.
 */

export function getItemThemes(item) {
  if (!item) return [];
  if (Array.isArray(item.themes) && item.themes.length > 0) {
    const seen = new Set();
    const res = [];
    for (const t of item.themes) {
      const name = typeof t === 'string' ? t.trim() : (t?.name || '').trim();
      if (name && !seen.has(name)) {
        seen.add(name);
        res.push(name);
      }
    }
    return res;
  }
  if (typeof item.theme === 'string' && item.theme.trim()) {
    return [item.theme.trim()];
  }
  return [];
}

/**
 * Compute per-theme counts and deduplicated aggregate counts for a list of items.
 * Returns { counts: [{ theme, count }], anyThemeCount, min3Count, unthemedCount }
 */
export function computeThemeStats(items = []) {
  if (!items || items.length === 0) {
    return { counts: [], anyThemeCount: 0, min3Count: 0, unthemedCount: 0 };
  }

  const map = {};
  let anyThemeCount = 0;
  let unthemedCount = 0;

  for (const item of items) {
    const themes = getItemThemes(item);
    if (themes.length === 0) {
      unthemedCount += 1;
    } else {
      anyThemeCount += 1;
      for (const th of themes) {
        map[th] = (map[th] || 0) + 1;
      }
    }
  }

  const counts = Object.entries(map)
    .map(([theme, count]) => ({ theme, count }))
    .sort((a, b) => b.count - a.count || a.theme.localeCompare(b.theme));

  const min3Themes = new Set(counts.filter((tc) => tc.count >= 3).map((tc) => tc.theme));
  let min3Count = 0;
  if (min3Themes.size > 0) {
    for (const item of items) {
      const themes = getItemThemes(item);
      if (themes.some((th) => min3Themes.has(th))) {
        min3Count += 1;
      }
    }
  }

  return { counts, anyThemeCount, min3Count, unthemedCount };
}

/**
 * Filter items by selectedTheme ('ALL' | 'ANY' | 'MIN_3' | 'NONE' | <themeName>)
 */
export function filterItemsByTheme(items = [], selectedTheme = 'ALL', themeCounts = []) {
  if (!selectedTheme || selectedTheme === 'ALL') {
    return items;
  }
  if (selectedTheme === 'ANY') {
    return items.filter((item) => getItemThemes(item).length > 0);
  }
  if (selectedTheme === 'NONE') {
    return items.filter((item) => getItemThemes(item).length === 0);
  }
  if (selectedTheme === 'MIN_3') {
    const validThemes = new Set(
      themeCounts.filter((tc) => tc.count >= 3).map((tc) => tc.theme)
    );
    return items.filter((item) => getItemThemes(item).some((th) => validThemes.has(th)));
  }
  return items.filter((item) => getItemThemes(item).includes(selectedTheme));
}
