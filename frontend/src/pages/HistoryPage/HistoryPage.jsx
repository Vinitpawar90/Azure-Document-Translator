import HistoryItem from '../../components/HistoryItem/HistoryItem.jsx';
import { languageName } from '../../utils/formatters.js';
import './HistoryPage.css';

function HistoryPage({ history, languages, onNewTranslation }) {
  const { entries, total, retentionDays, loading, error, loadMore, download, remove, clear } = history;

  const handleClear = () => {
    if (window.confirm('Delete all your translation history? Saved files will be deleted too.')) clear();
  };

  const keepText = retentionDays > 0 ? `Files are kept for ${retentionDays} days.` : 'Files are kept until you delete them.';

  return (
    <section className="history-page">
      <div className="history-page__header">
        <div>
          <h2 className="history-page__title">History</h2>
          <p className="history-page__subtitle">
            Your translations from this browser, saved on the server. {keepText}
          </p>
        </div>
        {entries.length > 0 && (
          <button type="button" className="history-page__clear" onClick={handleClear}>
            Clear all
          </button>
        )}
      </div>

      {error && <p className="history-page__error">{error}</p>}

      {loading ? (
        <p className="history-page__empty-text">Loading history…</p>
      ) : entries.length === 0 ? (
        <div className="history-page__empty">
          <span className="history-page__empty-icon" aria-hidden="true">🕘</span>
          <p className="history-page__empty-text">No translations yet.</p>
          <button type="button" className="history-page__start" onClick={onNewTranslation}>
            Start a translation
          </button>
        </div>
      ) : (
        <>
          <ul className="history-page__list">
            {entries.map((entry) => (
              <HistoryItem
                key={entry.id}
                entry={entry}
                sourceName={languageName(languages, entry.source_language)}
                targetName={languageName(languages, entry.target_language)}
                onDownload={download}
                onDelete={remove}
              />
            ))}
          </ul>
          {entries.length < total && (
            <button type="button" className="history-page__more" onClick={loadMore}>
              Show more ({total - entries.length} left)
            </button>
          )}
        </>
      )}
    </section>
  );
}

export default HistoryPage;
