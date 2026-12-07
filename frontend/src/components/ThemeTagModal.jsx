import React, { useState, useEffect } from 'react';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

export default function ThemeTagModal({
  isOpen,
  onClose,
  initialSymbols = [],
  onSaved = () => {}
}) {
  const [themes, setThemes] = useState([]);
  const [loadingThemes, setLoadingThemes] = useState(false);
  const [mode, setMode] = useState('existing'); // 'existing' | 'new'
  const [selectedThemeName, setSelectedThemeName] = useState('');
  const [newThemeName, setNewThemeName] = useState('');
  const [newThemeDesc, setNewThemeDesc] = useState('');
  const [symbolsInput, setSymbolsInput] = useState('');
  const [themeSearch, setThemeSearch] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!isOpen) return;
    setError(null);
    setNewThemeName('');
    setNewThemeDesc('');
    setThemeSearch('');
    const syms = (initialSymbols || [])
      .map(s => String(s || '').trim().toUpperCase())
      .filter(Boolean);
    setSymbolsInput(syms.join(', '));

    const loadThemes = async () => {
      setLoadingThemes(true);
      try {
        const res = await fetch(`${API_BASE}/api/themes`);
        if (res.ok) {
          const list = await res.json();
          const sorted = Array.isArray(list)
            ? [...list].sort((a, b) => (a.name || '').localeCompare(b.name || ''))
            : [];
          setThemes(sorted);
          if (sorted.length > 0 && !selectedThemeName) {
            setSelectedThemeName(sorted[0].name);
          }
        }
      } catch (err) {
        console.error('Failed to fetch themes:', err);
      } finally {
        setLoadingThemes(false);
      }
    };
    loadThemes();
  }, [isOpen, initialSymbols]);

  if (!isOpen) return null;

  const parsedSymbols = symbolsInput
    .split(/[\s,;]+/)
    .map(s => s.trim().toUpperCase())
    .filter(Boolean);

  const filteredThemes = themes.filter(t => {
    if (!themeSearch.trim()) return true;
    const q = themeSearch.toLowerCase();
    return (
      (t.name || '').toLowerCase().includes(q) ||
      (t.description || '').toLowerCase().includes(q)
    );
  });

  const handleSave = async (e) => {
    e.preventDefault();
    const targetName = mode === 'new' ? newThemeName.trim() : selectedThemeName.trim();
    if (!targetName) {
      setError('Please select or enter a theme name.');
      return;
    }
    if (parsedSymbols.length === 0) {
      setError('Please enter at least one ticker symbol.');
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/themes/tag`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: targetName,
          description: mode === 'new' ? newThemeDesc.trim() : '',
          symbols: parsedSymbols
        })
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Failed to save theme (${res.status})`);
      }
      const saved = await res.json();
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(err.message || 'Failed to save theme');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(2, 6, 23, 0.78)',
        backdropFilter: 'blur(4px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 2000,
        padding: '16px'
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: '100%',
          maxWidth: '460px',
          background: 'var(--bg-secondary, #0f172a)',
          border: '1px solid var(--border-color, rgba(255,255,255,0.12))',
          borderRadius: '12px',
          padding: '18px 20px',
          boxShadow: '0 20px 50px rgba(0,0,0,0.6)',
          color: 'var(--text-primary, #f8fafc)'
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: '15px', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span>🏷️</span> Tag to Theme
            </h3>
            <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)', marginTop: '2px' }}>
              Saves directly to themes.yaml
            </div>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: 'var(--text-secondary)',
              fontSize: '18px',
              cursor: 'pointer',
              padding: '2px 6px'
            }}
            title="Close"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {/* Mode Toggle */}
          <div style={{ display: 'flex', gap: '6px', background: 'rgba(255,255,255,0.04)', padding: '3px', borderRadius: '8px', border: '1px solid var(--border-color)' }}>
            <button
              type="button"
              onClick={() => setMode('existing')}
              style={{
                flex: 1,
                padding: '6px 10px',
                borderRadius: '6px',
                border: 'none',
                fontSize: '12px',
                fontWeight: 600,
                cursor: 'pointer',
                background: mode === 'existing' ? 'rgba(16, 185, 129, 0.22)' : 'transparent',
                color: mode === 'existing' ? '#34d399' : 'var(--text-secondary)'
              }}
            >
              Add to Existing Theme
            </button>
            <button
              type="button"
              onClick={() => setMode('new')}
              style={{
                flex: 1,
                padding: '6px 10px',
                borderRadius: '6px',
                border: 'none',
                fontSize: '12px',
                fontWeight: 600,
                cursor: 'pointer',
                background: mode === 'new' ? 'rgba(56, 189, 248, 0.22)' : 'transparent',
                color: mode === 'new' ? '#38bdf8' : 'var(--text-secondary)'
              }}
            >
              + Create New Theme
            </button>
          </div>

          {/* Tickers input */}
          <div>
            <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px', textTransform: 'uppercase' }}>
              Tickers ({parsedSymbols.length})
            </label>
            <input
              type="text"
              value={symbolsInput}
              onChange={(e) => setSymbolsInput(e.target.value)}
              placeholder="e.g. RKLB, LUNR, ASTS"
              style={{
                width: '100%',
                boxSizing: 'border-box',
                padding: '8px 10px',
                borderRadius: '7px',
                border: '1px solid var(--border-color)',
                background: 'rgba(0,0,0,0.28)',
                color: 'var(--text-primary)',
                fontSize: '13px',
                fontWeight: 600
              }}
            />
          </div>

          {mode === 'existing' ? (
            <div>
              <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px', textTransform: 'uppercase' }}>
                Select Theme
              </label>
              <input
                type="text"
                value={themeSearch}
                onChange={(e) => setThemeSearch(e.target.value)}
                placeholder="Filter themes..."
                style={{
                  width: '100%',
                  boxSizing: 'border-box',
                  padding: '6px 10px',
                  borderRadius: '7px',
                  border: '1px solid var(--border-color)',
                  background: 'rgba(0,0,0,0.22)',
                  color: 'var(--text-primary)',
                  fontSize: '12px',
                  marginBottom: '6px'
                }}
              />
              <div style={{
                maxHeight: '180px',
                overflowY: 'auto',
                border: '1px solid var(--border-color)',
                borderRadius: '7px',
                background: 'rgba(0,0,0,0.2)'
              }}>
                {loadingThemes ? (
                  <div style={{ padding: '12px', fontSize: '12px', color: 'var(--text-secondary)', textAlign: 'center' }}>Loading themes...</div>
                ) : filteredThemes.length === 0 ? (
                  <div style={{ padding: '12px', fontSize: '12px', color: 'var(--text-secondary)', textAlign: 'center' }}>No matching themes</div>
                ) : (
                  filteredThemes.map((t) => {
                    const isSel = selectedThemeName === t.name;
                    return (
                      <div
                        key={t.name}
                        onClick={() => setSelectedThemeName(t.name)}
                        style={{
                          padding: '7px 10px',
                          cursor: 'pointer',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          background: isSel ? 'rgba(16, 185, 129, 0.18)' : 'transparent',
                          borderBottom: '1px solid rgba(255,255,255,0.04)'
                        }}
                      >
                        <div style={{ minWidth: 0 }}>
                          <div style={{ fontSize: '12.5px', fontWeight: isSel ? 700 : 500, color: isSel ? '#34d399' : 'var(--text-primary)' }}>
                            {t.name}
                          </div>
                          {t.description && (
                            <div style={{ fontSize: '10.5px', color: 'var(--text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '310px' }}>
                              {t.description}
                            </div>
                          )}
                        </div>
                        <span style={{ fontSize: '10.5px', color: 'var(--text-muted)', flexShrink: 0, marginLeft: '8px' }}>
                          {(t.symbols || []).length} syms
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          ) : (
            <>
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px', textTransform: 'uppercase' }}>
                  New Theme Name
                </label>
                <input
                  type="text"
                  value={newThemeName}
                  onChange={(e) => setNewThemeName(e.target.value)}
                  placeholder="e.g. Space & Satellites, Quantum Computing"
                  autoFocus
                  style={{
                    width: '100%',
                    boxSizing: 'border-box',
                    padding: '8px 10px',
                    borderRadius: '7px',
                    border: '1px solid var(--border-color)',
                    background: 'rgba(0,0,0,0.28)',
                    color: 'var(--text-primary)',
                    fontSize: '13px'
                  }}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px', textTransform: 'uppercase' }}>
                  Description (Optional)
                </label>
                <input
                  type="text"
                  value={newThemeDesc}
                  onChange={(e) => setNewThemeDesc(e.target.value)}
                  placeholder="Short thesis or catalyst description"
                  style={{
                    width: '100%',
                    boxSizing: 'border-box',
                    padding: '8px 10px',
                    borderRadius: '7px',
                    border: '1px solid var(--border-color)',
                    background: 'rgba(0,0,0,0.28)',
                    color: 'var(--text-primary)',
                    fontSize: '12.5px'
                  }}
                />
              </div>
            </>
          )}

          {error && (
            <div style={{ fontSize: '12px', color: '#f43f5e', background: 'rgba(244,63,94,0.1)', border: '1px solid rgba(244,63,94,0.3)', borderRadius: '6px', padding: '7px 10px' }}>
              {error}
            </div>
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '4px' }}>
            <button
              type="button"
              onClick={onClose}
              style={{
                padding: '7px 14px',
                borderRadius: '7px',
                border: '1px solid var(--border-color)',
                background: 'transparent',
                color: 'var(--text-secondary)',
                fontSize: '12.5px',
                cursor: 'pointer'
              }}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              style={{
                padding: '7px 16px',
                borderRadius: '7px',
                border: 'none',
                background: '#10b981',
                color: '#022c22',
                fontWeight: 700,
                fontSize: '12.5px',
                cursor: saving ? 'wait' : 'pointer',
                opacity: saving ? 0.7 : 1
              }}
            >
              {saving ? 'Saving...' : mode === 'new' ? 'Create Theme' : 'Add to Theme'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
