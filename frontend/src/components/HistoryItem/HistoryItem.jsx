import { formatDate, formatSize, formatWhen } from '../../utils/formatters.js';
import './HistoryItem.css';

const IMAGE_TYPES = ['.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.webp'];

/** done | failed | expired, and how each is shown. */
export function entryStatus(entry) {
  if (entry.status === 'failed') return 'failed';
  return entry.files_available ? 'done' : 'expired';
}

export const STATUS_LABELS = { done: 'Done', failed: 'Failed', expired: 'Expired' };

/** "PDF · scanned", "DOCX", "Image · scanned" */
export function fileKind(entry) {
  const type = (entry.original_type || '').toLowerCase();
  if (IMAGE_TYPES.includes(type)) return 'Image · scanned';
  const label = type.replace('.', '').toUpperCase() || 'File';
  if (type !== '.pdf' || entry.scanned_pages == null || entry.status === 'failed') return label;
  if (entry.scanned_pages === 0) return `${label} · digital`;
  return entry.pages && entry.scanned_pages < entry.pages ? `${label} · partly scanned` : `${label} · scanned`;
}

/** One row of the history table. */
function HistoryItem({ entry, sourceName, targetName, onDownload, onDelete, onRunAgain }) {
  const status = entryStatus(entry);

  return (
    <tr className="history-row">
      <td className="history-row__file">
        <span className="history-row__name" title={`${entry.original_name} (${formatSize(entry.original_size || 0)})`}>
          {entry.original_name}
        </span>
        <span className="history-row__kind">{fileKind(entry)}</span>
      </td>

      <td title={`${sourceName} → ${targetName}`}>{targetName}</td>

      <td className="history-row__num">{status === 'failed' || !entry.pages ? '–' : entry.pages}</td>

      <td>You</td>

      <td>
        <span
          className={`history-row__status history-row__status--${status}`}
          title={status === 'failed' ? entry.error_message : undefined}
        >
          {STATUS_LABELS[status]}
        </span>
      </td>

      <td className="history-row__when" title={formatDate(entry.created_at)}>
        {formatWhen(entry.created_at)}
      </td>

      <td className="history-row__actions">
        {status === 'done' && (
          <button
            type="button"
            className="history-row__link"
            onClick={() => onDownload(entry, 'translated')}
            title={`Download ${entry.output_name}`}
          >
            Download
          </button>
        )}
        {entry.original_available && (
          <button
            type="button"
            className="history-row__link"
            onClick={() => onDownload(entry, 'original')}
            title={`Download the original, ${entry.original_name}`}
          >
            Original
          </button>
        )}
        {status === 'failed' && (
          <button type="button" className="history-row__link" onClick={onRunAgain} title="Upload the file again">
            Retry
          </button>
        )}
        {status === 'expired' && (
          <button
            type="button"
            className="history-row__link"
            onClick={onRunAgain}
            title="The saved files were deleted. Upload the file again."
          >
            Run again
          </button>
        )}
        <button
          type="button"
          className="history-row__delete"
          onClick={() => onDelete(entry.id)}
          aria-label={`Delete ${entry.original_name} from history`}
          title="Delete from history"
        >
          ✕
        </button>
      </td>
    </tr>
  );
}

export default HistoryItem;
