import { getClientId } from './clientId.js';

const API_BASE = '/api';

async function readError(response) {
  try {
    const data = await response.json();
    return typeof data.detail === 'string' ? data.detail : `Request failed (${response.status})`;
  } catch {
    if (response.status === 413) return 'The file is too large.';
    return `Request failed (${response.status})`;
  }
}

function filenameFromHeader(header, fallback) {
  if (!header) return fallback;
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) return decodeURIComponent(utf8[1]);
  const plain = header.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
}

function query(params = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, value);
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: { 'X-Client-Id': getClientId(), ...options.headers },
  });
  if (!response.ok) throw new Error(await readError(response));
  return response;
}

const getJson = async (path) => (await request(path)).json();

async function getFile(path, fallbackName) {
  const response = await request(path);
  const blob = await response.blob();
  return { blob, filename: filenameFromHeader(response.headers.get('Content-Disposition'), fallbackName) };
}

// ---------- translation ----------

export async function fetchLanguages() {
  const data = await getJson('/languages');
  return data.languages;
}

// signal: an AbortController's signal, to cancel the request
export async function translateDocument(file, targetLanguage, sourceLanguage, signal) {
  const form = new FormData();
  form.append('file', file);
  form.append('target_language', targetLanguage);
  if (sourceLanguage && sourceLanguage !== 'auto') {
    form.append('source_language', sourceLanguage);
  }

  const response = await request('/translate', { method: 'POST', body: form, signal });
  const blob = await response.blob();
  const filename = filenameFromHeader(
    response.headers.get('Content-Disposition'),
    `translated_${file.name}`
  );
  const notice = response.headers.get('X-Translation-Notice');
  return {
    blob,
    filename,
    id: response.headers.get('X-Translation-Id'),
    notice: notice ? decodeURIComponent(notice) : '',
  };
}

// ---------- history (this browser's) ----------

// params: limit, offset, search, days, language, status (done | failed | expired)
export const fetchHistory = (params = {}) => getJson(`/history${query(params)}`);

export const downloadHistoryFile = (id, file = 'translated') =>
  getFile(`/history/${encodeURIComponent(id)}/download${query({ file })}`, 'translated');

export const deleteHistoryEntry = async (id) =>
  (await request(`/history/${encodeURIComponent(id)}`, { method: 'DELETE' })).json();

export const clearHistory = async () => (await request('/history', { method: 'DELETE' })).json();

// ---------- feedback ----------

// translationId: the translation on screen, if any (its files are kept with the feedback)
export async function sendFeedback(message, page, screenshotBlob, translationId) {
  const form = new FormData();
  form.append('message', message);
  if (page) form.append('page', page);
  if (translationId) form.append('translation_id', translationId);
  if (screenshotBlob) {
    const ext = screenshotBlob.type === 'image/jpeg' ? 'jpg' : 'png';
    form.append('screenshot', screenshotBlob, `screenshot.${ext}`);
  }
  return (await request('/feedback', { method: 'POST', body: form })).json();
}

// ---------- usage (this browser's) ----------

// month: YYYY-MM (default: this month). tz_offset makes days and months follow the user's clock.
export const fetchUsage = (month) =>
  getJson(`/usage${query({ month, tz_offset: -new Date().getTimezoneOffset() })}`);

// { enabled, used_percent, resets_on }
export const fetchMonthlyLimit = () => getJson('/usage/limit');
