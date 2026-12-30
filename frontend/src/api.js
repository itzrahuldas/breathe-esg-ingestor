// src/api.js — central API client
const BASE = import.meta.env.VITE_API_BASE_URL || '';
const TOKEN_KEY = 'breathe-esg-token';

let onSignedOut = () => {};

async function request(path, opts = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const headers = { ...opts.headers };
  if (token) headers.Authorization = `Token ${token}`;
  const res = await fetch(`${BASE}${path}`, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && token) {
    sessionStorage.removeItem(TOKEN_KEY);
    data.detail = 'Your session has ended. Please log in again.';
    onSignedOut(data.detail);
  }
  if (!res.ok) throw new Error(data.error || data.detail || `HTTP ${res.status}`);
  return data;
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

async function startSession(promise) {
  const { token, ...user } = await promise;
  sessionStorage.setItem(TOKEN_KEY, token);
  return user;
}

export const api = {
  hasToken: () => Boolean(sessionStorage.getItem(TOKEN_KEY)),
  setOnSignedOut: (callback) => { onSignedOut = callback; },

  login: (username, password) => startSession(request('/api/login/', json('POST', { username, password }))),
  demoLogin: () => startSession(request('/api/demo-login/', { method: 'POST' })),
  me: () => request('/api/me/'),

  async logout() {
    await request('/api/logout/', { method: 'POST' }).catch(() => {});
    sessionStorage.removeItem(TOKEN_KEY);
    onSignedOut('');
  },

  upload(file, sourceType) {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('source_type', sourceType);
    return request('/api/upload/', { method: 'POST', body: fd });
  },

  rows: (params = {}) => request(`/api/rows/?${new URLSearchParams(params)}`),
  approve: (id) => request(`/api/rows/${id}/approve/`, { method: 'PATCH' }),
  reject: (id, reason) => request(`/api/rows/${id}/reject/`, json('PATCH', { reason })),
  bulkApprove: (rowIds) => request('/api/rows/bulk-approve/', json('POST', { row_ids: rowIds })),
  summary: () => request('/api/summary/'),
  auditLog: (params = {}) => request(`/api/audit-log/?${new URLSearchParams(params)}`),
};
