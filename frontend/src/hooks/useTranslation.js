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
  const [result, setResult] = useState(null); // { url, filename, notice, id, original: { url, filename } }

  const abortRef = useRef(null); // cancels the translation that is running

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
      if (result) {
        URL.revokeObjectURL(result.url);
        URL.revokeObjectURL(result.original.url);
      }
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
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const { blob, filename, notice, id } = await translateDocument(file, targetLang, sourceLang, controller.signal);
      setResult({
        url: URL.createObjectURL(blob),
        filename,
        notice,
        id, // sent with feedback, so a report comes with the files it is about
        // the uploaded file, shown beside the translation
        original: { url: URL.createObjectURL(file), filename: file.name },
      });
      setStatus('success');
    } catch (err) {
      if (err.name === 'AbortError') {
        setStatus('idle'); // cancelled by the user: back to the form, file still chosen
      } else {
        setError(err.message);
        setStatus('error');
      }
    } finally {
      abortRef.current = null;
    }
    onFinishedRef.current?.();
  }, [file, targetLang, sourceLang]);

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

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
    cancel,
    reset,
  };
}
