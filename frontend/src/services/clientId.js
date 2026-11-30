/**
 * A random id for this browser, kept in localStorage and sent with every request.
 * The server uses it to keep each browser's history separate until logins exist.
 */
const KEY = 'translatorClientId';

function randomId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
}

export function getClientId() {
  let id = localStorage.getItem(KEY);
  if (!id) {
    id = randomId();
    localStorage.setItem(KEY, id);
  }
  return id;
}
