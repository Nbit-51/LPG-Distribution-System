/* utils.js — LPG System shared utilities */

function getToken() { return localStorage.getItem('lpg_token'); }
function getUser() { try { return JSON.parse(localStorage.getItem('lpg_user') || 'null'); } catch { return null; } }
function setAuth(token, user) { localStorage.setItem('lpg_token', token); localStorage.setItem('lpg_user', JSON.stringify(user)); }
function clearAuth() { localStorage.removeItem('lpg_token'); localStorage.removeItem('lpg_user'); }

function requireAuth() {
  if (!getToken()) { window.location.href = '/login?role=admin'; return false; }
  return true;
}

function logout() { clearAuth(); window.location.href = '/login?role=admin'; }

const api = {
  async request(method, path, body) {
    const headers = {};
    const token = getToken();
    if (token) headers['Authorization'] = `Bearer ${token}`;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const res = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, cache: 'no-store' });
    if (res.status === 401) { clearAuth(); window.location.href = '/login?role=admin'; throw new Error('Your session expired. Sign in again.'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(Array.isArray(data.detail) ? data.detail.map(x => x.msg).join('; ') : data.detail || data.message || `Error ${res.status}`);
    return data;
  },
  get(path) { return this.request('GET', path); },
  post(path, body) { return this.request('POST', path, body); },
  put(path, body) { return this.request('PUT', path, body); },
  delete(path) { return this.request('DELETE', path); },
  patch(path, body) { return this.request('PATCH', path, body); },
};

function toast(msg, type = 'info') {
  let tc = document.getElementById('toast-container');
  if (!tc) { tc = document.createElement('div'); tc.id = 'toast-container'; document.body.appendChild(tc); }
  const t = document.createElement('div');
  t.className = `toast toast-${type}`;
  t.textContent = msg;
  tc.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}

function badgeEl(val) {
  if (!val) {
    const empty = document.createElement('span');
    empty.className = 'text-muted';
    empty.textContent = '—';
    return empty;
  }
  const v = String(val).toLowerCase();
  const map = {
    pending: 'pending', allocated: 'allocated', delivered: 'delivered', cancelled: 'cancelled',
    active: 'active', inactive: 'inactive', available: 'active', approved: 'approved',
    verified: 'approved', paid: 'approved', resolved: 'approved', closed: 'approved',
    domestic: 'domestic', commercial: 'commercial', essential: 'essential',
    rejected: 'rejected', suspended: 'suspended', deactivated: 'deactivated', failed: 'failed',
    'low stock': 'warning', warning: 'warning', open: 'pending', in_progress: 'allocated',
    out_for_delivery: 'allocated', agent_accepted: 'allocated', disputed: 'failed',
  };
  const cls = map[v] || 'allocated';
  const span = document.createElement('span');
  span.className = `badge badge-${cls}`;
  span.textContent = String(val).replace(/_/g, ' ');
  return span;
}

function emptyRowEl(msg, cols = 7) {
  const tr = document.createElement('tr');
  const td = document.createElement('td');
  td.colSpan = cols;
  td.className = 'table-empty';
  td.textContent = msg;
  tr.append(td);
  return tr;
}

function fmtDate(d) {
  if (!d) return '—';
  return new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

function fmtDateTime(d) {
  if (!d) return '—';
  return new Date(d).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function showModal(id) { document.getElementById(id).style.display = 'flex'; }
function hideModal(id) { document.getElementById(id).style.display = 'none'; }
function closeOnOverlay(id) {
  document.getElementById(id).addEventListener('click', e => {
    if (e.target.id === id) hideModal(id);
  });
}

function domEl(tag, cls = '', text = null) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function escapeHtml(unsafe) {
  if (unsafe === undefined || unsafe === null) return '';
  return String(unsafe)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function connectEventStream(tokenProvider, onEvent) {
  let controller = null;
  let stopped = false;
  let retryDelay = 2000;
  let retryTimer = null;

  async function open() {
    if (stopped) return;
    const token = typeof tokenProvider === 'function' ? tokenProvider() : tokenProvider;
    if (!token) return;
    controller = new AbortController();
    try {
      const response = await fetch('/events/stream', {
        headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        if (response.status === 401 || response.status === 403) return;
        throw new Error(`Stream unavailable (${response.status})`);
      }
      retryDelay = 2000;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (!stopped) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let splitAt;
        while ((splitAt = buffer.indexOf('\n\n')) !== -1) {
          const chunk = buffer.slice(0, splitAt);
          buffer = buffer.slice(splitAt + 2);
          for (const line of chunk.split('\n')) {
            if (line.startsWith('data:')) {
              try {
                onEvent(JSON.parse(line.slice(5).trim()));
              } catch (_) { /* ignore malformed SSE payload */ }
            }
          }
        }
      }
    } catch (err) {
      if (stopped || err?.name === 'AbortError') return;
    }
    if (!stopped) {
      retryTimer = setTimeout(open, retryDelay);
      retryDelay = Math.min(30000, retryDelay * 2);
    }
  }

  open();
  return () => {
    stopped = true;
    clearTimeout(retryTimer);
    if (controller) controller.abort();
  };
}
