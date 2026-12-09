(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let user, page = 1, total = 0, sequence = 0, editing = null, agencies = [], timer;
  const canWrite = () => ['superadmin', 'agency_admin'].includes(user?.role);
  const cell = (tr, value) => { const td = tr.insertCell(); td.textContent = value ?? '-'; return td; };
  function button(parent, icon, title, fn) { const b = document.createElement('button'); b.type = 'button'; b.className = 'btn btn-sm btn-secondary'; b.title = title; b.setAttribute('aria-label', title); const i = document.createElement('i'); i.className = `ti ti-${icon}`; i.setAttribute('aria-hidden', 'true'); b.append(i); b.onclick = fn; parent.append(b); }
  const agencyName = id => agencies.find(a => a.agency_id === id)?.agency_name || `Agency #${id}`;
  function table(rows) {
    const body = $('consumers-tbody'); body.replaceChildren();
    for (const c of rows) { const tr = body.insertRow(); cell(tr, `${c.full_name} (#${c.consumer_id})`); cell(tr, c.phone); cell(tr, c.consumer_type); cell(tr, agencyName(c.agency_id)); cell(tr, c.cylinder_quota); cell(tr, c.kyc_status); cell(tr, c.is_active ? 'Active' : 'Inactive'); const actions = cell(tr, ''); actions.className = 'header-actions'; button(actions, 'eye', 'View consumer', () => detail(c.consumer_id)); if (canWrite()) button(actions, 'pencil', 'Edit consumer', () => openEditor(c)); }
    if (!rows.length) { const td = cell(body.insertRow(), 'No consumers match this view.'); td.colSpan = 8; td.className = 'table-empty'; }
    $('page-info').textContent = `Page ${page} of ${Math.max(1, Math.ceil(total / 20))} | ${total} consumers`; $('previous').disabled = page <= 1; $('next').disabled = page * 20 >= total;
  }
  async function load(reset = false) {
    if (reset) page = 1; const token = ++sequence; $('status').textContent = 'Loading consumers...';
    const q = new URLSearchParams({ page: String(page), page_size: '20' });
    for (const [id, key] of [['search', 'search'], ['filter-type', 'consumer_type'], ['filter-active', 'is_active'], ['filter-agency', 'agency_id']]) if ($(id).value.trim()) q.set(key, $(id).value.trim());
    try { const data = await api.get(`/consumers/?${q}`); if (token !== sequence) return; total = Number(data.total); table(data.results || []); $('status').textContent = ''; } catch (error) { if (token !== sequence) return; total = 0; table([]); $('status').textContent = error.message; }
  }
  function openEditor(c = null) {
    if (!canWrite()) return; editing = c; $('consumer-form').reset(); $('editor-title').textContent = c ? `Edit consumer #${c.consumer_id}` : 'Add consumer'; $('editor-error').textContent = '';
    for (const [id, key] of [['c-name', 'full_name'], ['c-phone', 'phone'], ['c-email', 'email'], ['c-address', 'address']]) $(id).value = c?.[key] || '';
    $('c-type').value = c?.consumer_type || 'domestic'; $('c-type').disabled = Boolean(c); $('c-agency').disabled = Boolean(c); $('c-agency').value = c?.agency_id || user.agency_id || agencies.find(a => a.is_active)?.agency_id || ''; $('c-email').required = !c; $('consumer-editor').showModal();
  }
  async function detail(id) {
    try { const c = await api.get(`/consumers/${Number(id)}`); const list = $('detail-fields'); list.replaceChildren(); $('detail-title').textContent = `Consumer #${c.consumer_id}`;
      for (const [label, value] of [['Name', c.full_name], ['Phone', c.phone], ['Email', c.email], ['Address', c.address], ['Connection', c.consumer_type], ['Agency', agencyName(c.agency_id)], ['Quota', c.cylinder_quota], ['KYC status', c.kyc_status], ['Document reference', c.kyc_doc_num ? `***${String(c.kyc_doc_num).slice(-4)}` : null], ['Registered', fmtDate(c.created_at || c.registered_at)], ['Account', c.is_active ? 'Active' : 'Inactive']]) { const dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = label; dd.textContent = value ?? '-'; dd.style.marginBottom = '12px'; list.append(dt, dd); }
      const actions = $('detail-actions'); actions.replaceChildren(); if (canWrite()) { button(actions, 'pencil', 'Edit consumer', () => { $('consumer-detail').close(); openEditor(c); }); button(actions, c.is_active ? 'player-pause' : 'player-play', c.is_active ? 'Deactivate consumer' : 'Reactivate consumer', async () => { if (!window.confirm(`${c.is_active ? 'Deactivate' : 'Reactivate'} ${c.full_name}?`)) return; try { await api.patch(`/consumers/${Number(id)}`, { is_active: !c.is_active }); $('consumer-detail').close(); await load(); } catch (error) { toast(error.message, 'error'); } }); }
      $('consumer-detail').showModal();
    } catch (error) { $('status').textContent = error.message; }
  }
  $('consumer-form').onsubmit = async event => {
    event.preventDefault(); if (!canWrite()) return; const form = event.currentTarget, fields = new FormData(form); const payload = { name: String(fields.get('name')).trim(), phone: String(fields.get('phone')).trim(), address: String(fields.get('address')).trim() }; if (fields.get('email')) payload.email = String(fields.get('email')).trim();
    if (!editing) { payload.agency_id = Number(fields.get('agency_id')); payload.consumer_type = fields.get('consumer_type'); }
    if (!payload.name || !payload.phone || !payload.address || (!editing && !Number.isSafeInteger(payload.agency_id))) { $('editor-error').textContent = 'Complete all required account fields.'; return; }
    $('save-consumer').disabled = true; $('editor-error').textContent = '';
    try { if (editing) await api.patch(`/consumers/${Number(editing.consumer_id)}`, payload); else await api.post('/consumers/', payload); $('consumer-editor').close(); toast('Consumer saved.', 'success'); await load(); } catch (error) { $('editor-error').textContent = error.message; } finally { $('save-consumer').disabled = false; }
  };
  $('close-editor').onclick = $('cancel-editor').onclick = () => $('consumer-editor').close(); $('close-detail').onclick = () => $('consumer-detail').close(); $('add-consumer').onclick = () => openEditor(); $('refresh').onclick = () => load();
  $('search').oninput = () => { clearTimeout(timer); timer = setTimeout(() => load(true), 250); }; for (const id of ['filter-type', 'filter-active', 'filter-agency']) $(id).onchange = () => load(true);
  $('previous').onclick = () => { if (page > 1) { page--; load(); } }; $('next').onclick = () => { if (page * 20 < total) { page++; load(); } };
  async function init() { if (!requireAuth()) return; try { user = await api.get('/auth/me'); if (!['superadmin', 'agency_admin', 'viewer'].includes(user.role)) throw new Error('Administrator access required.'); renderSidebar('consumers'); $('add-consumer').hidden = !canWrite(); let p = 1, data; do { data = await api.get(`/agencies/manage?page_size=100&page=${p++}`); agencies.push(...data.results); } while (agencies.length < data.total && data.results.length); for (const a of agencies) { $('filter-agency').add(new Option(a.agency_name, a.agency_id)); $('c-agency').add(new Option(a.agency_name + (a.is_active ? '' : ' (suspended)'), a.agency_id)); } await load(); } catch (error) { $('status').textContent = error.message; } }
  init();
})();
