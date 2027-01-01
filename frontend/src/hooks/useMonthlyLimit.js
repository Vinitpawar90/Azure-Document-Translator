import { useCallback, useEffect, useState } from 'react';
import { fetchMonthlyLimit } from '../services/api.js';

/** How much of this month's limit is used; null until loaded. Also read again when the window gets focus. */
export default function useMonthlyLimit() {
  const [limit, setLimit] = useState(null);

  const refresh = useCallback(async () => {
    try {
      setLimit(await fetchMonthlyLimit());
    } catch {
      // keep the last known value: the server checks the limit itself
    }
  }, []);

  useEffect(() => {
    refresh();
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [refresh]);

  return { limit, refresh };
}
