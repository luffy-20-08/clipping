import { useCallback, useEffect, useRef, useState } from 'react';
import { errorText } from '@/lib/errors';

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (next: T) => void;
}

/**
 * Loads one part of a page and keeps its own error, so one failing request never hides behind an
 * "all clear" message or takes the rest of the page down. A failed refresh keeps the last good data.
 */
export function useLoad<T>(load: () => Promise<T>, everyMs?: number): Loaded<T> {
  const [data, setDataState] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  const turn = useRef(0);

  const reload = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const next = await loadRef.current();
      if (mine !== turn.current) return;
      setDataState(next);
      setError(null);
    } catch (e) {
      if (mine === turn.current) setError(errorText(e));
    } finally {
      if (mine === turn.current) setLoading(false);
    }
  }, []);

  const setData = useCallback((next: T) => {
    turn.current += 1; // an older request that is still running must not overwrite this
    setDataState(next);
    setError(null);
    setLoading(false);
  }, []);

  useEffect(() => {
    const first = window.setTimeout(() => void reload(), 0);
    const timer = everyMs ? window.setInterval(() => void reload(), everyMs) : undefined;
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [reload, everyMs]);

  return { data, error, loading, reload, setData };
}
