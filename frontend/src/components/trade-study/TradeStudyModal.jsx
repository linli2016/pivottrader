import React, { useState, useEffect } from 'react';

const SETUP_OPTIONS = [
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

const SHORT_SETUPS = new Set(['PB SHORT', 'PS', 'BD']);
const LAST_VIDEO_KEY = 'pt_trade_study_last_video_url';
const LAST_TRADER_KEY = 'pt_trade_study_last_trader';

const DEFAULT_TRADER_PRESETS = [
  'My Study',
  'Martin Luk',
  'My Trades',
  'Qullamaggie',
  'Minervini',
  'Stockbee',
];

function parseYouTubeTimestampFromUrl(url) {
  if (!url) return '';
  try {
    const u = new URL(url.trim());
    const t = u.searchParams.get('t') || u.searchParams.get('start');
    if (!t) return '';
    let sec = 0;
    if (/^\d+$/.test(t)) {
      sec = parseInt(t, 10);
    } else {
      const m = t.toLowerCase().match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$/);
      if (m) {
        sec =
          parseInt(m[1] || '0', 10) * 3600 +
          parseInt(m[2] || '0', 10) * 60 +
          parseInt(m[3] || '0', 10);
      }
    }
    if (!sec) return '';
    const h = Math.floor(sec / 3600);
    const mins = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (h > 0) return `${h}:${String(mins).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${String(mins).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  } catch {
    return '';
  }
}

export default function TradeStudyModal({
  isOpen,
  initialTrade = null,
  existingTraders = [],
  onClose,
  onSave,
}) {
  const isEditing = Boolean(initialTrade?.id);

  const [symbol, setSymbol] = useState('');
  const [tradedSymbol, setTradedSymbol] = useState('');
  const [trader, setTrader] = useState('My Study');
  const [setupType, setSetupType] = useState('BO');
  const [direction, setDirection] = useState('LONG');
  const [entryDate, setEntryDate] = useState(() => new Date().toLocaleDateString('en-CA'));
  const [entryTime, setEntryTime] = useState('09:35');
  const [entryPrice, setEntryPrice] = useState('');
  const [stopPrice, setStopPrice] = useState('');
  const [exitDate, setExitDate] = useState('');
  const [exitPrice, setExitPrice] = useState('');
  const [status, setStatus] = useState('OPEN');
  const [videoUrl, setVideoUrl] = useState('');
  const [videoTimestamp, setVideoTimestamp] = useState('');
  const [initialQuote, setInitialQuote] = useState('');
  const [notes, setNotes] = useState('');
  const [executions, setExecutions] = useState([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const lastVideoUrl = (() => {
    try {
      return localStorage.getItem(LAST_VIDEO_KEY) || '';
    } catch {
      return '';
    }
  })();

  const lastTrader = (() => {
    try {
      return localStorage.getItem(LAST_TRADER_KEY) || 'Martin Luk';
    } catch {
      return 'Martin Luk';
    }
  })();

  const traderPresets = Array.from(
    new Set([...DEFAULT_TRADER_PRESETS, ...existingTraders.filter(Boolean)])
  );

  useEffect(() => {
    if (!isOpen) return;
    setError('');
    if (initialTrade) {
      setSymbol(initialTrade.symbol || '');
      setTradedSymbol(initialTrade.traded_symbol || '');
      setTrader(initialTrade.trader || 'Martin Luk');
      setSetupType(initialTrade.setup_type || 'BO');
      setDirection(initialTrade.direction || 'LONG');
      setEntryDate(initialTrade.entry_date || new Date().toLocaleDateString('en-CA'));
      setEntryTime(initialTrade.entry_time || '');
      setEntryPrice(initialTrade.entry_price ?? '');
      setStopPrice(initialTrade.stop_price ?? '');
      setExitDate(initialTrade.exit_date || '');
      setExitPrice(initialTrade.exit_price ?? '');
      setStatus(initialTrade.status || 'OPEN');
      setVideoUrl(initialTrade.video_url || '');
      setVideoTimestamp(initialTrade.video_timestamp || '');
      setInitialQuote('');
      setNotes(initialTrade.notes || '');
      setExecutions(Array.isArray(initialTrade.executions) ? initialTrade.executions : []);
    } else {
      setSymbol('');
      setTradedSymbol('');
      setTrader('My Study');
      setSetupType('BO');
      setDirection('LONG');
      setEntryDate(new Date().toLocaleDateString('en-CA'));
      setEntryTime('09:35');
      setEntryPrice('');
      setStopPrice('');
      setExitDate('');
      setExitPrice('');
      setStatus('OPEN');
      setVideoUrl(lastVideoUrl);
      setVideoTimestamp('');
      setInitialQuote('');
      setNotes('');
      setExecutions([]);
    }
  }, [isOpen, initialTrade]);

  if (!isOpen) return null;

  const handleSetupChange = (nextSetup) => {
    setSetupType(nextSetup);
    setDirection(SHORT_SETUPS.has(nextSetup) ? 'SHORT' : 'LONG');
  };

  const handleVideoUrlChange = (val) => {
    setVideoUrl(val);
    const parsedTs = parseYouTubeTimestampFromUrl(val);
    if (parsedTs && !videoTimestamp) {
      setVideoTimestamp(parsedTs);
    }
  };

  const addExecutionRow = () => {
    setExecutions((prev) => [
      ...prev,
      { type: 'TRIM', date: entryDate, time: '', price: '', note: '' },
    ]);
  };

  const updateExecutionRow = (idx, field, val) => {
    setExecutions((prev) =>
      prev.map((row, i) => (i === idx ? { ...row, [field]: val } : row))
    );
  };

  const removeExecutionRow = (idx) => {
    setExecutions((prev) => prev.filter((_, i) => i !== idx));
  };

  // Live preview stats
  const ep = parseFloat(entryPrice);
  const sp = parseFloat(stopPrice);
  const xp = parseFloat(exitPrice);
  const riskPct = ep > 0 && sp > 0 ? (Math.abs(ep - sp) / ep) * 100 : null;
  const gainPct =
    ep > 0 && xp > 0
      ? direction === 'SHORT'
        ? ((ep - xp) / ep) * 100
        : ((xp - ep) / ep) * 100
      : null;
  const rMult = gainPct !== null && riskPct > 0 ? gainPct / riskPct : null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!symbol.trim()) {
      setError('Symbol is required.');
      return;
    }
    if (!entryDate.trim()) {
      setError('Entry date is required.');
      return;
    }

    setSaving(true);
    setError('');
    try {
      if (videoUrl.trim()) {
        try {
          localStorage.setItem(LAST_VIDEO_KEY, videoUrl.trim());
        } catch {}
      }
      if (trader.trim()) {
        try {
          localStorage.setItem(LAST_TRADER_KEY, trader.trim());
        } catch {}
      }

      const payload = {
        symbol: symbol.trim().toUpperCase(),
        traded_symbol: tradedSymbol.trim().toUpperCase() || null,
        trader: trader.trim() || 'My Study',
        setup_type: setupType,
        direction,
        entry_date: entryDate.trim(),
        entry_time: entryTime.trim(),
        entry_price: entryPrice !== '' ? parseFloat(entryPrice) : null,
        stop_price: stopPrice !== '' ? parseFloat(stopPrice) : null,
        exit_date: exitDate.trim() || null,
        exit_price: exitPrice !== '' ? parseFloat(exitPrice) : null,
        status: exitPrice !== '' && status === 'OPEN' ? 'CLOSED' : status,
        video_url: videoUrl.trim() || null,
        video_timestamp: videoTimestamp.trim(),
        notes,
        executions: executions
          .filter((ex) => ex.type)
          .map((ex) => ({
            ...ex,
            price: ex.price !== '' && ex.price !== null ? parseFloat(ex.price) : null,
          })),
      };

      if (!isEditing && initialQuote.trim()) {
        payload.initial_quote = initialQuote.trim();
      }

      await onSave(payload, initialTrade?.id || null);
      onClose();
    } catch (err) {
      setError(err.message || 'Failed to save trade');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="ts-modal-backdrop" onClick={onClose}>
      <div className="ts-modal" onClick={(e) => e.stopPropagation()}>
        <div className="ts-modal-header">
          <h3>{isEditing ? `Edit Trade — ${initialTrade.symbol}` : 'Capture Stream Trade'}</h3>
          <button className="ts-icon-btn" onClick={onClose}>✕</button>
        </div>

        <form onSubmit={handleSubmit} className="ts-modal-body">
          {error && <div className="ts-form-error">{error}</div>}

          <div className="ts-form-grid-3">
            <label className="ts-field">
              <span>Chart Symbol *</span>
              <input
                type="text"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                placeholder="e.g. NVDA, SPCX"
                autoFocus
                required
              />
            </label>

            <label className="ts-field">
              <span>Traded Proxy (optional)</span>
              <input
                type="text"
                value={tradedSymbol}
                onChange={(e) => setTradedSymbol(e.target.value.toUpperCase())}
                placeholder="e.g. SSPC, NVDL"
              />
            </label>

            <label className="ts-field">
              <span>Style / Trader</span>
              <input
                type="text"
                list="ts-trader-presets"
                value={trader}
                onChange={(e) => setTrader(e.target.value)}
                placeholder="Martin Luk, Qullamaggie, My Picks..."
              />
              <datalist id="ts-trader-presets">
                {traderPresets.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </label>
          </div>

          <div className="ts-form-grid-3">
            <label className="ts-field">
              <span>Setup Category</span>
              <select value={setupType} onChange={(e) => handleSetupChange(e.target.value)}>
                {SETUP_OPTIONS.map((opt) => (
                  <option key={opt} value={opt}>{opt}</option>
                ))}
              </select>
            </label>

            <label className="ts-field">
              <span>Direction</span>
              <select value={direction} onChange={(e) => setDirection(e.target.value)}>
                <option value="LONG">LONG</option>
                <option value="SHORT">SHORT</option>
              </select>
            </label>

            <label className="ts-field">
              <span>Status</span>
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="OPEN">OPEN</option>
                <option value="CLOSED">CLOSED</option>
                <option value="STOPPED">STOPPED</option>
              </select>
            </label>
          </div>

          <div className="ts-form-grid-4">
            <label className="ts-field">
              <span>Entry Date *</span>
              <input
                type="date"
                value={entryDate}
                onChange={(e) => setEntryDate(e.target.value)}
                required
              />
            </label>

            <label className="ts-field">
              <span>Entry Time (ET)</span>
              <input
                type="text"
                value={entryTime}
                onChange={(e) => setEntryTime(e.target.value)}
                placeholder="09:35"
              />
            </label>

            <label className="ts-field">
              <span>Entry Price</span>
              <input
                type="number"
                step="0.01"
                value={entryPrice}
                onChange={(e) => setEntryPrice(e.target.value)}
                placeholder="146.50"
              />
            </label>

            <label className="ts-field">
              <span>Initial Stop</span>
              <input
                type="number"
                step="0.01"
                value={stopPrice}
                onChange={(e) => setStopPrice(e.target.value)}
                placeholder="144.20"
              />
            </label>
          </div>

          <div className="ts-form-grid-3">
            <label className="ts-field">
              <span>Exit Date (optional)</span>
              <input
                type="date"
                value={exitDate}
                onChange={(e) => setExitDate(e.target.value)}
              />
            </label>

            <label className="ts-field">
              <span>Exit Price (optional)</span>
              <input
                type="number"
                step="0.01"
                value={exitPrice}
                onChange={(e) => setExitPrice(e.target.value)}
                placeholder="168.00"
              />
            </label>

            <div className="ts-live-preview">
              <span>Live Metrics</span>
              <div className="ts-live-preview-vals">
                <span>Risk: {riskPct !== null ? `${riskPct.toFixed(2)}%` : '—'}</span>
                <span className={gainPct > 0 ? 'pos' : gainPct < 0 ? 'neg' : ''}>
                  Gain: {gainPct !== null ? `${gainPct > 0 ? '+' : ''}${gainPct.toFixed(1)}%` : '—'}
                </span>
                <span>R: {rMult !== null ? `${rMult.toFixed(2)}R` : '—'}</span>
              </div>
            </div>
          </div>

          <div className="ts-form-divider">Stream Video Reference</div>

          <div className="ts-form-grid-video">
            <label className="ts-field">
              <span>
                YouTube Video URL{' '}
                {lastVideoUrl && videoUrl !== lastVideoUrl && (
                  <button
                    type="button"
                    className="ts-link-btn"
                    onClick={() => setVideoUrl(lastVideoUrl)}
                  >
                    (Reuse last stream)
                  </button>
                )}
              </span>
              <input
                type="url"
                value={videoUrl}
                onChange={(e) => handleVideoUrlChange(e.target.value)}
                placeholder="https://www.youtube.com/watch?v=... or youtu.be/...?t=3899"
              />
            </label>

            <label className="ts-field">
              <span>Video Timestamp</span>
              <input
                type="text"
                value={videoTimestamp}
                onChange={(e) => setVideoTimestamp(e.target.value)}
                placeholder="1:04:59 or 29:18"
              />
            </label>
          </div>

          {!isEditing && (
            <label className="ts-field">
              <span>Stream Quote / Entry Commentary (added to Timestamp Timeline)</span>
              <input
                type="text"
                value={initialQuote}
                onChange={(e) => setInitialQuote(e.target.value)}
                placeholder='e.g. "Re-entered at the opening range pullback into anchored VWAP."'
              />
            </label>
          )}

          <label className="ts-field">
            <span>Study Notes / Key Takeaways</span>
            <textarea
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Setup context, daily/30m/5m structure, what made this an A+ entry..."
            />
          </label>

          {/* Optional Multi-leg Executions */}
          <div className="ts-exec-editor">
            <div className="ts-exec-editor-hdr">
              <span>Additional Executions (Adds / Trims / Exits)</span>
              <button type="button" className="ts-btn-ghost ts-btn-sm" onClick={addExecutionRow}>
                + Add Execution
              </button>
            </div>
            {executions.map((ex, idx) => (
              <div key={idx} className="ts-exec-row">
                <select
                  value={ex.type}
                  onChange={(e) => updateExecutionRow(idx, 'type', e.target.value)}
                >
                  <option value="ADD">ADD</option>
                  <option value="TRIM">TRIM</option>
                  <option value="EXIT">EXIT</option>
                </select>
                <input
                  type="date"
                  value={ex.date || ''}
                  onChange={(e) => updateExecutionRow(idx, 'date', e.target.value)}
                />
                <input
                  type="text"
                  value={ex.time || ''}
                  onChange={(e) => updateExecutionRow(idx, 'time', e.target.value)}
                  placeholder="10:15"
                />
                <input
                  type="number"
                  step="0.01"
                  value={ex.price ?? ''}
                  onChange={(e) => updateExecutionRow(idx, 'price', e.target.value)}
                  placeholder="Price"
                />
                <input
                  type="text"
                  value={ex.note || ''}
                  onChange={(e) => updateExecutionRow(idx, 'note', e.target.value)}
                  placeholder="Note"
                />
                <button
                  type="button"
                  className="ts-icon-btn"
                  onClick={() => removeExecutionRow(idx)}
                  title="Remove"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>

          <div className="ts-modal-footer">
            <button type="button" className="ts-btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="ts-btn-primary" disabled={saving}>
              {saving ? 'Saving...' : isEditing ? 'Save Changes' : 'Capture Trade'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
