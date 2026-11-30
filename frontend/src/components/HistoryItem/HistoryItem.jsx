import { formatDate, formatSize } from '../../utils/formatters.js';
import './HistoryItem.css';

const IMAGE_TYPES = ['.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.webp'];

function HistoryItem({ entry, sourceName, targetName, onDownload, onDelete }) {
  const failed = entry.status === 'failed';
  const icon = failed ? '⚠️' : IMAGE_TYPES.includes(entry.original_type) ? '🖼️' : '📄';

  return (
    <li className={`history-item${failed ? ' history-item--failed' : ''}`}>
      <span className="history-item__icon" aria-hidden="true">{icon}</span>

      <div className="history-item__info">
        <span className="history-item__name" title={entry.original_name}>
          {entry.original_name}
        </span>
        <span className="history-item__meta">
          <span className="history-item__langs">
            {sourceName} → {targetName}
          </span>
          <span>{formatSize(entry.original_size || 0)}</span>
          {!failed && entry.pages ? <span>{entry.pages} {entry.pages === 1 ? 'page' : 'pages'}</span> : null}
          <span>{formatDate(entry.created_at)}</span>
        </span>
        {failed && (
          <span className="history-item__error" title={entry.error_message}>
            Failed: {entry.error_message}
          </span>
        )}
        {!failed && !entry.files_available && (
          <span className="history-item__expired">File no longer available</span>
        )}
      </div>

      <div className="history-item__actions">
        {!failed && entry.files_available && (
          <>
            <button
              type="button"
              className="history-item__original"
              onClick={() => onDownload(entry, 'original')}
              title={`Download the original ${entry.original_name}`}
            >
              Original
            </button>
            <button
              type="button"
              className="history-item__download"
              onClick={() => onDownload(entry, 'translated')}
              title={`Download ${entry.output_name}`}
            >
              Download
            </button>
          </>
        )}
        <button
          type="button"
          className="history-item__delete"
          onClick={() => onDelete(entry.id)}
          aria-label={`Delete ${entry.original_name} from history`}
          title="Delete"
        >
          ✕
        </button>
      </div>
    </li>
  );
}

export default HistoryItem;
