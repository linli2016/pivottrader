import React, { useState, useEffect, useMemo, useRef } from 'react';
import { renderMarkdownWithMath, extractMarkdownSections } from '../utils/markdown';

const API_BASE = window.location.hostname === 'localhost' ? 'http://localhost:8000' : '';

export default function BookGuidesPanel() {
  const [books, setBooks] = useState([]);
  const [selectedSlug, setSelectedSlug] = useState('');
  const [activeBook, setActiveBook] = useState(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingBook, setLoadingBook] = useState(false);
  const [error, setError] = useState(null);
  const [sectionQuery, setSectionQuery] = useState('');
  const [activeSectionId, setActiveSectionId] = useState('');
  const cacheRef = useRef({});
  const contentRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    async function loadBooks() {
      setLoadingList(true);
      setError(null);
      try {
        const res = await fetch(`${API_BASE}/api/books`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;
        const list = data.books || [];
        setBooks(list);
        if (list.length > 0) {
          setSelectedSlug((prev) => prev || list[0].slug);
        }
      } catch (err) {
        if (!cancelled) {
          console.error('Failed to load book guides:', err);
          setError('Unable to load book study guides from the backend API.');
        }
      } finally {
        if (!cancelled) setLoadingList(false);
      }
    }
    loadBooks();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedSlug) return;
    let cancelled = false;

    async function loadBookContent() {
      if (cacheRef.current[selectedSlug]) {
        setActiveBook(cacheRef.current[selectedSlug]);
        setSectionQuery('');
        return;
      }
      setLoadingBook(true);
      setError(null);
      try {
        const res = await fetch(`${API_BASE}/api/books/${encodeURIComponent(selectedSlug)}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;
        cacheRef.current[selectedSlug] = data;
        setActiveBook(data);
        setSectionQuery('');
      } catch (err) {
        if (!cancelled) {
          console.error(`Failed to load book ${selectedSlug}:`, err);
          setError(`Failed to load study guide "${selectedSlug}".`);
        }
      } finally {
        if (!cancelled) setLoadingBook(false);
      }
    }

    loadBookContent();
    return () => {
      cancelled = true;
    };
  }, [selectedSlug]);

  const sections = useMemo(
    () => extractMarkdownSections(activeBook?.content || ''),
    [activeBook?.content]
  );

  const filteredSections = useMemo(() => {
    const q = sectionQuery.trim().toLowerCase();
    if (!q) return sections;
    return sections.filter((s) => s.title.toLowerCase().includes(q));
  }, [sections, sectionQuery]);

  useEffect(() => {
    if (sections.length > 0) {
      setActiveSectionId(sections[0].id);
    } else {
      setActiveSectionId('');
    }
  }, [sections]);

  const renderedHtml = useMemo(
    () => renderMarkdownWithMath(activeBook?.content || ''),
    [activeBook?.content]
  );

  const handleJumpToSection = (sectionId) => {
    setActiveSectionId(sectionId);
    const root = contentRef.current;
    if (!root) return;
    const target = root.querySelector(`#${CSS.escape(sectionId)}`);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  if (loadingList) {
    return (
      <div className="glass-card" style={{ textAlign: 'center', padding: '48px 24px' }}>
        <p style={{ color: 'var(--text-secondary)' }}>Loading book study guides...</p>
      </div>
    );
  }

  if (error && books.length === 0) {
    return (
      <div className="query-alert alert-danger">
        <span>{error}</span>
      </div>
    );
  }

  if (books.length === 0) {
    return (
      <div className="glass-card" style={{ textAlign: 'center', padding: '48px 24px' }}>
        <h3 style={{ marginBottom: '8px' }}>No Book Study Guides Found</h3>
        <p style={{ color: 'var(--text-secondary)' }}>
          Add Markdown study guides to <code>docs/books/*.md</code> and they will automatically appear here.
        </p>
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
      {/* Book Picker Row */}
      <div className="book-picker-row" role="tablist" aria-label="Book Study Guides">
        {books.map((book) => {
          const isSelected = book.slug === selectedSlug;
          return (
            <button
              key={book.slug}
              type="button"
              role="tab"
              aria-selected={isSelected}
              className={`book-picker-card ${isSelected ? 'active' : ''}`}
              onClick={() => setSelectedSlug(book.slug)}
            >
              <span className="book-picker-icon" aria-hidden="true">📘</span>
              <div className="book-picker-meta">
                <span className="book-picker-title">{book.title}</span>
                {book.author && <span className="book-picker-author">{book.author}</span>}
              </div>
            </button>
          );
        })}
      </div>

      {error && (
        <div className="query-alert alert-danger">
          <span>{error}</span>
        </div>
      )}

      {/* Hero Summary Card */}
      {activeBook && (
        <div className="glass-card learn-hero-card">
          <div className="learn-hero-header">
            <div className="learn-hero-badge-group">
              <span className="badge badge-emerald">BOOK STUDY GUIDE</span>
              {activeBook.author && (
                <span className="badge badge-outline">{activeBook.author}</span>
              )}
              <span className="badge badge-outline">READ-ONLY</span>
            </div>
          </div>

          <h1 className="learn-hero-title">{activeBook.title}</h1>
          {activeBook.subtitle && (
            <p className="learn-hero-subtitle">{activeBook.subtitle}</p>
          )}
          {activeBook.thesis && (
            <p className="learn-hero-desc">{activeBook.thesis}</p>
          )}
        </div>
      )}

      {/* Main Two-Column Layout: Sticky TOC + Rendered Markdown */}
      <div className="learn-main-layout">
        <div className="learn-sidebar">
          <div className="glass-card learn-toc-card">
            <div className="learn-toc-header">
              <span className="learn-toc-title">Chapters & Sections</span>
              <span className="badge badge-emerald" style={{ fontSize: '11px' }}>
                {sections.length} Sections
              </span>
            </div>

            <div className="learn-search-box">
              <input
                type="text"
                className="learn-search-input"
                aria-label="Filter sections"
                placeholder="Filter chapters..."
                value={sectionQuery}
                onChange={(e) => setSectionQuery(e.target.value)}
              />
              {sectionQuery && (
                <button
                  type="button"
                  className="learn-search-clear"
                  aria-label="Clear filter"
                  onClick={() => setSectionQuery('')}
                >
                  ✕
                </button>
              )}
            </div>

            <nav className="learn-toc-nav" aria-label="Book sections">
              {filteredSections.map((sec, idx) => (
                <button
                  key={sec.id}
                  type="button"
                  className={`learn-toc-item ${activeSectionId === sec.id ? 'active' : ''}`}
                  onClick={() => handleJumpToSection(sec.id)}
                >
                  <div className="learn-toc-item-left">
                    <span className="learn-toc-num">{String(idx + 1).padStart(2, '0')}</span>
                    <span className="learn-toc-text">{sec.title}</span>
                  </div>
                  {activeSectionId === sec.id && (
                    <span className="learn-toc-active-dot" aria-hidden="true">●</span>
                  )}
                </button>
              ))}
              {filteredSections.length === 0 && (
                <div style={{ padding: '12px', fontSize: '13px', color: 'var(--text-muted)' }}>
                  No matching sections.
                </div>
              )}
            </nav>
          </div>
        </div>

        <div className="learn-content-pane">
          {loadingBook ? (
            <div className="glass-card" style={{ textAlign: 'center', padding: '48px 24px' }}>
              <p style={{ color: 'var(--text-secondary)' }}>Loading study guide...</p>
            </div>
          ) : (
            <div className="glass-card markdown-content-card book-guide-markdown" ref={contentRef}>
              <div
                className="markdown-body"
                dangerouslySetInnerHTML={{ __html: renderedHtml }}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
