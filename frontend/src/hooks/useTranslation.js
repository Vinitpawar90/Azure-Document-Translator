import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchLanguages, translateDocument } from '../services/api.js';

/**
 * Holds all state for the translate flow:
 * file -> languages -> translate -> download.
 * status: 'idle' | 'loading' | 'success' | 'error'
 *
 * onFinished() is called after every attempt, successful or not (the server has
 * saved it to history by then, so history can refresh).
 */
export default function useTranslation({ onFinished } = {}) {
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  const [languages, setLanguages] = useState([]);
  const [file, setFile] = useState(null);
  const [sourceLang, setSourceLang] = useState('auto');
  const [targetLang, setTargetLang] = useState('hi');
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null); // { url, filename }

  useEffect(() => {
    fetchLanguages()
      .then(setLanguages)
      .catch((err) => {
        setStatus('error');
        setError(`Could not load languages: ${err.message}`);
      });
  }, []);

  // Free the object URL when the result changes or the component unmounts
  useEffect(() => {
    return () => {
      if (result) URL.revokeObjectURL(result.url);
    };
  }, [result]);

  const clearOutcome = () => {
    setResult(null);
    setError('');
    setStatus('idle');
  };

  const selectFile = useCallback((selected) => {
    setFile(selected);
    clearOutcome();
  }, []);

  const swapLanguages = useCallback(() => {
    if (sourceLang === 'auto') return;
    setSourceLang(targetLang);
    setTargetLang(sourceLang);
  }, [sourceLang, targetLang]);

  const translate = useCallback(async () => {
    if (!file || !targetLang) return;
    setStatus('loading');
    setError('');
    setResult(null);
    try {
      const { blob, filename, notice } = await translateDocument(file, targetLang, sourceLang);
      setResult({ url: URL.createObjectURL(blob), filename, notice });
      setStatus('success');
    } catch (err) {
      setError(err.message);
      setStatus('error');
    }
    onFinishedRef.current?.();
  }, [file, targetLang, sourceLang]);

  const reset = useCallback(() => {
    setFile(null);
    clearOutcome();
  }, []);

  return {
    languages,
    file,
    sourceLang,
    targetLang,
    status,
    error,
    result,
    selectFile,
    setSourceLang,
    setTargetLang,
    swapLanguages,
    translate,
    reset,
  };
}
