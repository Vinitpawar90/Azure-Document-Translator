import { useCallback, useEffect, useState } from 'react';
import { clearHistory, deleteHistoryEntry, downloadHistoryFile, fetchHistory } from '../services/api.js';
import { downloadBlob } from '../utils/formatters.js';

const PAGE_SIZE = 50;

/** This browser's translation history, stored in the server database. */
export default function useHistory() {
  const [entries, setEntries] = useState([]);
  const [total, setTotal] = useState(0);
  const [retentionDays, setRetentionDays] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      const data = await fetchHistory(PAGE_SIZE, 0);
      setEntries(data.items);
      setTotal(data.total);
      setRetentionDays(data.retention_days);
      setError('');
    } catch (err) {
      setError(`Could not load history: ${err.message}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const loadMore = useCallback(async () => {
    try {
      const data = await fetchHistory(PAGE_SIZE, entries.length);
      setEntries((current) => [...current, ...data.items]);
      setTotal(data.total);
    } catch (err) {
      setError(`Could not load history: ${err.message}`);
    }
  }, [entries.length]);

  const download = useCallback(async (entry, file = 'translated') => {
    try {
      const { blob, filename } = await downloadHistoryFile(entry.id, file);
      downloadBlob(blob, filename);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  const remove = useCallback(
    async (id) => {
      try {
        await deleteHistoryEntry(id);
      } catch (err) {
        setError(err.message);
      }
      refresh();
    },
    [refresh]
  );

  const clear = useCallback(async () => {
    try {
      await clearHistory();
    } catch (err) {
      setError(err.message);
    }
    refresh();
  }, [refresh]);

  return { entries, total, retentionDays, loading, error, refresh, loadMore, download, remove, clear };
}
