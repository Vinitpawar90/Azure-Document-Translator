import { useCallback, useEffect, useRef, useState } from 'react';
import { clearHistory, deleteHistoryEntry, downloadHistoryFile, fetchHistory } from '../services/api.js';
import { downloadBlob } from '../utils/formatters.js';

export const PAGE_SIZE = 10;
const EXPORT_BATCH = 200; // the most the server returns in one request
const SEARCH_DELAY_MS = 300;

export const EMPTY_FILTERS = { search: '', days: '', language: '', status: '' };

/** This browser's translation history, stored in the server database: filtered and paged. */
export default function useHistory() {
  const [entries, setEntries] = useState([]);
  const [total, setTotal] = useState(0); // rows matching the filters
  const [allTotal, setAllTotal] = useState(0); // whole history
  const [usedLanguages, setUsedLanguages] = useState([]);
  const [retentionDays, setRetentionDays] = useState(null);
  const [filters, setFiltersState] = useState(EMPTY_FILTERS);
  const [search, setSearch] = useState(''); // applied after typing pauses
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const requestId = useRef(0);

  // Wait until typing pauses before searching
  useEffect(() => {
    const timer = setTimeout(() => setSearch(filters.search.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [filters.search]);

  const params = useCallback(
    (extra) => ({ search, days: filters.days, language: filters.language, status: filters.status, ...extra }),
    [search, filters.days, filters.language, filters.status]
  );

  const refresh = useCallback(async () => {
    const id = ++requestId.current;
    try {
      const data = await fetchHistory(params({ limit: PAGE_SIZE, offset: page * PAGE_SIZE }));
      if (id !== requestId.current) return; // a newer request has started
      // The page may have become empty (deleted rows): go back one
      if (data.items.length === 0 && page > 0) {
        setPage((current) => Math.max(0, current - 1));
        return;
      }
      setEntries(data.items);
      setTotal(data.total);
      setAllTotal(data.all_total ?? data.total);
      setUsedLanguages(data.languages || []);
      setRetentionDays(data.retention_days);
      setError('');
    } catch (err) {
      if (id === requestId.current) setError(`Could not load history: ${err.message}`);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [params, page]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const setFilter = useCallback((name, value) => {
    setFiltersState((current) => ({ ...current, [name]: value }));
    setPage(0);
  }, []);

  const resetFilters = useCallback(() => {
    setFiltersState(EMPTY_FILTERS);
    setSearch('');
    setPage(0);
  }, []);

  const nextPage = useCallback(() => setPage((current) => current + 1), []);
  const previousPage = useCallback(() => setPage((current) => Math.max(0, current - 1)), []);

  /** Every row matching the current filters, not only the page on screen. */
  const fetchAllMatching = useCallback(async () => {
    const rows = [];
    for (;;) {
      const data = await fetchHistory(params({ limit: EXPORT_BATCH, offset: rows.length }));
      rows.push(...data.items);
      if (data.items.length < EXPORT_BATCH || rows.length >= data.total) return rows;
    }
  }, [params]);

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
      let failure = '';
      try {
        await deleteHistoryEntry(id);
      } catch (err) {
        failure = err.message;
      }
      await refresh();
      if (failure) setError(failure); // after the refresh, which clears the last error
    },
    [refresh]
  );

  const clear = useCallback(async () => {
    let failure = '';
    try {
      await clearHistory();
    } catch (err) {
      failure = err.message;
    }
    setPage(0);
    await refresh();
    if (failure) setError(failure);
  }, [refresh]);

  return {
    entries,
    total,
    allTotal,
    usedLanguages,
    retentionDays,
    filters,
    setFilter,
    resetFilters,
    page,
    nextPage,
    previousPage,
    loading,
    error,
    setError,
    refresh,
    fetchAllMatching,
    download,
    remove,
    clear,
  };
}
