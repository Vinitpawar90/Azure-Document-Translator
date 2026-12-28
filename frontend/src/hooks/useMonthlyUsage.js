import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchUsage } from '../services/api.js';

/**
 * Pages this browser has translated this month, and its monthly limit: { pages, limit }.
 * null until loaded; { error: true } when it could not be loaded. Loaded again when the user comes back to the window (a new month may
 * have started, or another tab may have translated something) and through refresh().
 */
export default function useMonthlyUsage() {
  const [usage, setUsage] = useState(null);
  const requestId = useRef(0);

  const refresh = useCallback(async () => {
    const id = ++requestId.current;
    try {
      const data = await fetchUsage();
      if (id === requestId.current) setUsage({ pages: data.pages, limit: data.monthly_page_limit });
    } catch {
      // Keep the last numbers if there are any; otherwise the card says it could not load
      if (id === requestId.current) setUsage((current) => current ?? { error: true });
    }
  }, []);

  useEffect(() => {
    refresh();
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [refresh]);

  return { usage, refresh };
}
