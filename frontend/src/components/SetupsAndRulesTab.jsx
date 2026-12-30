import React, { useState, useEffect } from 'react';
import { renderMarkdownWithMath } from '../utils/markdown';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

const PLAYBOOK_DOCS = [
  { id: 'setups', label: '🎯 Setups', filename: 'data/setups.md' },
  { id: 'rules', label: '🛡️ Rules', filename: 'data/rules.md' },
];

export default function SetupsAndRulesTab() {
  const [activeDoc, setActiveDoc] = useState('setups');
  const [content, setContent] = useState('');
  const [isEditing, setIsEditing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [statusMessage, setStatusMessage] = useState(null);

  const currentDocMeta = PLAYBOOK_DOCS.find((d) => d.id === activeDoc) || PLAYBOOK_DOCS[0];

  const fetchContent = async (docId = activeDoc) => {
    setLoading(true);
    setStatusMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/playbook/${docId}`);
      if (res.ok) {
        const data = await res.json();
        setContent(data.content || '');
      } else {
        setStatusMessage({ type: 'error', text: `Failed to load ${docId} from server.` });
      }
    } catch (err) {
      console.error(`Error loading ${docId}:`, err);
      setStatusMessage({ type: 'error', text: 'Network error connecting to backend API.' });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setIsEditing(false);
    fetchContent(activeDoc);
  }, [activeDoc]);

  const handleSave = async () => {
    setSaving(true);
    setStatusMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/playbook/${activeDoc}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content }),
      });
      if (res.ok) {
        setStatusMessage({ type: 'success', text: `✓ Saved successfully to ${currentDocMeta.filename}!` });
        setIsEditing(false);
      } else {
        setStatusMessage({ type: 'error', text: 'Failed to save changes.' });
      }
    } catch (err) {
      console.error(`Error saving ${activeDoc}:`, err);
      setStatusMessage({ type: 'error', text: 'Network error saving changes.' });
    } finally {
      setSaving(false);
    }
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(content);
    setStatusMessage({ type: 'success', text: '✓ Markdown copied to clipboard!' });
    setTimeout(() => setStatusMessage(null), 3000);
  };

  // Convert markdown + LaTeX math to html safely with marked + KaTeX
  const getRenderedHtml = () => renderMarkdownWithMath(content);

  return (
    <div className="setups-rules-page">
      {/* Header Section */}
      <div className="header-section">
        <div className="header-title">
          <div className="header-subtitle-tag">
            <span>PLAYBOOK</span>
            <span>•</span>
            <span>SETUPS & TRADING RULES</span>
          </div>
          <h1>Setups & Execution Rules</h1>
          <p>Central playbook for momentum setups, screening parameters, risk management, and execution discipline</p>
        </div>

        <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
          <div style={{ display: 'flex', gap: '6px', marginRight: '8px' }}>
            {PLAYBOOK_DOCS.map((doc) => (
              <button
                key={doc.id}
                className={`btn ${activeDoc === doc.id ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setActiveDoc(doc.id)}
                disabled={saving}
              >
                {doc.label}
              </button>
            ))}
          </div>

          <button className="btn btn-secondary" onClick={handleCopy} disabled={loading}>
            📋 Copy Markdown
          </button>

          {!isEditing ? (
            <button className="btn btn-primary" onClick={() => setIsEditing(true)} disabled={loading}>
              ✏️ Edit {activeDoc === 'setups' ? 'Setups' : 'Rules'}
            </button>
          ) : (
            <div style={{ display: 'flex', gap: '8px' }}>
              <button className="btn btn-secondary" onClick={() => { setIsEditing(false); fetchContent(activeDoc); }}>
                Cancel
              </button>
              <button className="btn btn-primary" onClick={handleSave} disabled={saving}>
                {saving ? 'Saving...' : '💾 Save Changes'}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Alert Status Banner */}
      {statusMessage && (
        <div className={`query-alert ${statusMessage.type === 'error' ? 'alert-danger' : 'alert-info'}`} style={{ marginBottom: '16px' }}>
          <span>{statusMessage.text}</span>
        </div>
      )}

      {/* Main Content Area */}
      {loading ? (
        <div className="glass-card" style={{ textAlign: 'center', padding: '40px' }}>
          <p style={{ color: 'var(--text-secondary)' }}>Loading {currentDocMeta.filename}...</p>
        </div>
      ) : isEditing ? (
        /* Edit Mode */
        <div className="glass-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
            <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-muted)' }}>
              EDITING: <code style={{ color: '#34d399' }}>{currentDocMeta.filename}</code>
            </span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              Supports Standard GitHub Flavored Markdown
            </span>
          </div>
          <textarea
            className="sql-textarea"
            style={{ minHeight: '600px', fontSize: '13.5px', fontFamily: 'var(--font-mono)' }}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder={`Type your markdown ${activeDoc} here...`}
          />
        </div>
      ) : (
        /* View Mode */
        <div className="glass-card markdown-content-card">
          <div
            className="markdown-body"
            dangerouslySetInnerHTML={{ __html: getRenderedHtml() }}
          />
        </div>
      )}
    </div>
  );
}
