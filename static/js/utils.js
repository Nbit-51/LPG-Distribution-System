/* utils.js — LPG System shared utilities */

/* ── AUTH ── */
function getToken()  { return localStorage.getItem('lpg_token'); }
function getUser()   { try { return JSON.parse(localStorage.getItem('lpg_user') || 'null'); } catch { return null; } }
function setAuth(token, user) { localStorage.setItem('lpg_token', token); localStorage.setItem('lpg_user', JSON.stringify(user)); }
function clearAuth() { localStorage.removeItem('lpg_token'); localStorage.removeItem('lpg_user'); }

function requireAuth() {
  if (!getToken()) { window.location.href = '/login'; return false; }
  return true;
}
function requireConsumerAuth() {
  if (!localStorage.getItem('consumer_token')) { window.location.href = '/consumer-portal'; return false; }
  return true;
}

function logout() { clearAuth(); window.location.href = '/login'; }

/* ── API HELPER ── */
const api = {
  async request(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = getToken();
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    if (res.status === 401) { clearAuth(); window.location.href = '/login'; throw new Error('Your session expired. Sign in again.'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(Array.isArray(data.detail) ? data.detail.map(x=>x.msg).join('; ') : data.detail || data.message || `Error ${res.status}`);
    return data;
  },
  get(path)         { return this.request('GET', path); },
  post(path, body)  { return this.request('POST', path, body); },
  put(path, body)   { return this.request('PUT', path, body); },
  delete(path)      { return this.request('DELETE', path); },
  patch(path, body) { return this.request('PATCH', path, body); },
};

/* Consumer API */
const consumerApi = {
  async request(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    const token = localStorage.getItem('consumer_token');
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    if (res.status === 401) { localStorage.removeItem('consumer_token'); window.location.href = '/login?role=consumer'; throw new Error('Your session expired.'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(Array.isArray(data.detail) ? data.detail.map(x=>x.msg).join('; ') : data.detail || data.message || `Error ${res.status}`);
    return data;
  },
  get(path)        { return this.request('GET', path); },
  post(path, body) { return this.request('POST', path, body); },
};

/* ── TOAST ── */
function toast(msg, type = 'info') {
  let tc = document.getElementById('toast-container');
  if (!tc) { tc = document.createElement('div'); tc.id = 'toast-container'; document.body.appendChild(tc); }
  const t = document.createElement('div');
  t.className = `toast toast-${type}`;
  t.textContent = msg;
  tc.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}

/* ── BADGES ── */
function badge(val) {
  if (!val) return '<span class="text-muted">—</span>';
  const v = String(val).toLowerCase();
  const map = {
    pending:'pending', allocated:'allocated', delivered:'delivered', cancelled:'cancelled',
    active:'active', inactive:'inactive',
    domestic:'domestic', commercial:'commercial', essential:'essential',
  };
  const cls = map[v] || 'allocated';
  return `<span class="badge badge-${cls}">${escapeHtml(val)}</span>`;
}

/* ── DATE FORMAT ── */
function fmtDate(d) {
  if (!d) return '—';
  return new Date(d).toLocaleDateString('en-IN', { day:'2-digit', month:'short', year:'numeric' });
}
function fmtDateTime(d) {
  if (!d) return '—';
  return new Date(d).toLocaleString('en-IN', { day:'2-digit', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit' });
}

/* ── EMPTY ROW ── */
function emptyRow(msg, cols = 7) {
  return `<tr><td colspan="${cols}" class="empty-state" style="padding:30px;text-align:center;color:#94a3b8;">${msg}</td></tr>`;
}

/* ── MODAL HELPERS ── */
function showModal(id) { document.getElementById(id).style.display = 'flex'; }
function hideModal(id) { document.getElementById(id).style.display = 'none'; }
function closeOnOverlay(id) {
  document.getElementById(id).addEventListener('click', e => {
    if (e.target.id === id) hideModal(id);
  });
}

function escapeHtml(unsafe) {
  if (unsafe === undefined || unsafe === null) return '';
  return String(unsafe)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
