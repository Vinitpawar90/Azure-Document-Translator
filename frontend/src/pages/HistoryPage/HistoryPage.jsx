import { useState } from 'react';
import HistoryItem, { entryStatus, fileKind, STATUS_LABELS } from '../../components/HistoryItem/HistoryItem.jsx';
import { PAGE_SIZE } from '../../hooks/useHistory.js';
import { downloadBlob, formatDate, languageName } from '../../utils/formatters.js';
import './HistoryPage.css';

const DATE_OPTIONS = [
  { value: '', label: 'All time' },
  { value: '1', label: 'Last 24 hours' },
  { value: '7', label: 'Last 7 days' },
  { value: '30', label: 'Last 30 days' },
];

const STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'done', label: 'Done' },
  { value: 'failed', label: 'Failed' },
  { value: 'expired', label: 'Expired' },
];

const COLUMNS = ['File', 'Languages', 'Pages', 'Requested by', 'Status', 'When', 'Actions'];

/** One CSV cell: quoted, and never read by Excel as a formula. */
function csvCell(value) {
  let text = value == null ? '' : String(value);
  if (/^[=+\-@]/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

function HistoryPage({ history, languages, onNewTranslation }) {
  const {
    entries, total, allTotal, usedLanguages, retentionDays, filters, setFilter, resetFilters,
    page, nextPage, previousPage, loading, error, setError, fetchAllMatching, download, remove, clear,
  } = history;
  const [exporting, setExporting] = useState(false);

  const filtered = Boolean(filters.search.trim() || filters.days || filters.language || filters.status);
  const first = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const last = page * PAGE_SIZE + entries.length;

  const keepText = retentionDays > 0
    ? `Files can be downloaded for ${retentionDays} days.`
    : 'Files are kept until you delete them.';

  const handleClear = () => {
    if (window.confirm('Delete all your translation history? Saved files will be deleted too.')) clear();
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const rows = await fetchAllMatching();
      const header = ['File', 'Type', 'Target language', 'Source language', 'Pages', 'Requested by', 'Status', 'When', 'Error'];
      const lines = rows.map((entry) => [
        entry.original_name,
        fileKind(entry),
        languageName(languages, entry.target_language),
        languageName(languages, entry.source_language),
        entry.pages ?? '',
        'You',
        STATUS_LABELS[entryStatus(entry)],
        formatDate(entry.created_at),
        entry.error_message ?? '',
      ]);
      const csv = [header, ...lines].map((line) => line.map(csvCell).join(',')).join('\r\n');
      const stamp = new Date().toISOString().slice(0, 10);
      // The BOM makes Excel read Indian-language text correctly
      downloadBlob(new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' }), `translation-history-${stamp}.csv`);
    } catch (err) {
      setError(`Could not export: ${err.message}`);
    } finally {
      setExporting(false);
    }
  };

  return (
    <section className="history-page">
      <div className="history-page__header">
        <div>
          <h2 className="history-page__title">History</h2>
          <p className="history-page__subtitle">
            Every translation, who ran it and where it stands. {keepText}
          </p>
        </div>
        {allTotal > 0 && (
          <button type="button" className="history-page__clear" onClick={handleClear}>
            Clear all
          </button>
        )}
      </div>

      {error && <p className="history-page__error">{error}</p>}

      {loading ? (
        <p className="history-page__empty-text">Loading history…</p>
      ) : allTotal === 0 ? (
        <div className="history-page__empty">
          <span className="history-page__empty-icon" aria-hidden="true">🕘</span>
          <p className="history-page__empty-text">No translations yet.</p>
          <button type="button" className="history-page__start" onClick={onNewTranslation}>
            Start a translation
          </button>
        </div>
      ) : (
        <>
          <div className="history-page__toolbar">
            <label className="history-page__search">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="11" cy="11" r="7" />
                <path d="m20 20-3.5-3.5" />
              </svg>
              <input
                type="search"
                placeholder="Search by file name"
                aria-label="Search by file name"
                value={filters.search}
                onChange={(e) => setFilter('search', e.target.value)}
              />
            </label>

            <select aria-label="Date range" value={filters.days} onChange={(e) => setFilter('days', e.target.value)}>
              {DATE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>

            <select aria-label="Language" value={filters.language} onChange={(e) => setFilter('language', e.target.value)}>
              <option value="">All languages</option>
              {usedLanguages.map((code) => (
                <option key={code} value={code}>{languageName(languages, code)}</option>
              ))}
            </select>

            <select aria-label="Status" value={filters.status} onChange={(e) => setFilter('status', e.target.value)}>
              {STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>

            <button
              type="button"
              className="history-page__button"
              onClick={handleExport}
              disabled={exporting || total === 0}
            >
              {exporting ? 'Exporting…' : 'Export CSV'}
            </button>
          </div>

          <div className="history-page__card">
            <div className="history-page__scroll">
              <table className="history-page__table">
                <thead>
                  <tr>
                    {COLUMNS.map((column) => (
                      <th
                        key={column}
                        className={column === 'Pages' || column === 'Actions' ? 'history-page__th--end' : undefined}
                      >
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => (
                    <HistoryItem
                      key={entry.id}
                      entry={entry}
                      sourceName={languageName(languages, entry.source_language)}
                      targetName={languageName(languages, entry.target_language)}
                      onDownload={download}
                      onDelete={remove}
                      onRunAgain={onNewTranslation}
                    />
                  ))}
                </tbody>
              </table>

              {entries.length === 0 && (
                <div className="history-page__no-match">
                  <p>No translations match these filters.</p>
                  {filtered && (
                    <button type="button" className="history-page__button" onClick={resetFilters}>
                      Clear filters
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="history-page__footer">
              <span>
                {total === 0 ? 'Showing 0' : `Showing ${first}–${last} of ${total}`}
              </span>
              <div className="history-page__pager">
                <button type="button" className="history-page__button" onClick={previousPage} disabled={page === 0}>
                  Previous
                </button>
                <button type="button" className="history-page__button" onClick={nextPage} disabled={last >= total}>
                  Next
                </button>
              </div>
            </div>
          </div>
        </>
      )}
    </section>
  );
}

export default HistoryPage;
