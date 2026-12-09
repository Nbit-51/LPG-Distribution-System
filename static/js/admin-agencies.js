(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let user, page = 1, total = 0, records = [], stock = new Map(), editing = null, sequence = 0, searchTimer = null;
  const writable = () => ['superadmin', 'agency_admin'].includes(user?.role);
  const cell = (row, text) => { const td = row.insertCell(); td.textContent = text ?? '-'; return td; };

  function action(parent, icon, label, fn) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-sm btn-secondary';
    button.title = label;
    button.setAttribute('aria-label', label);
    const glyph = document.createElement('i');
    glyph.className = `ti ti-${icon}`;
    glyph.setAttribute('aria-hidden', 'true');
    button.append(glyph);
    button.addEventListener('click', fn);
    parent.append(button);
  }

  function render() {
    const tbody = $('agencies-tbody');
    tbody.replaceChildren();
    for (const agency of records) {
      const tr = tbody.insertRow();
      const balance = stock.get(agency.agency_id);
      cell(tr, `${agency.agency_name} (#${agency.agency_id})`);
      cell(tr, [agency.address, agency.coverage_areas, agency.contact_number].filter(Boolean).join(' | '));
      cell(tr, balance?.total_available ?? 'Unavailable');
      cell(tr, balance?.reserved ?? 'Unavailable');
      cell(tr, agency.reorder_threshold);
      cell(tr, agency.is_active ? 'Active' : 'Suspended');
      const tools = cell(tr, '');
      tools.className = 'header-actions';
      if (writable()) {
        action(tools, 'pencil', 'Edit agency', () => openEditor(agency));
        action(tools, agency.is_active ? 'player-pause' : 'player-play', agency.is_active ? 'Suspend agency' : 'Reactivate agency', () => toggle(agency));
      }
      const link = document.createElement('a');
      link.href = `/supply-page?agency_id=${Number(agency.agency_id)}`;
      link.className = 'btn btn-sm btn-secondary';
      link.title = 'Inventory receipts';
      link.setAttribute('aria-label', 'Inventory receipts');
      const icon = document.createElement('i');
      icon.className = 'ti ti-package';
      icon.setAttribute('aria-hidden', 'true');
      link.append(icon);
      tools.append(link);
    }
    if (!records.length) {
      const tr = tbody.insertRow();
      const td = cell(tr, 'No agencies match this view.');
      td.colSpan = 7;
      td.className = 'table-empty';
    }
    $('page-info').textContent = `Page ${page} of ${Math.max(1, Math.ceil(total / 20))} | ${total} agencies`;
    $('previous').disabled = page <= 1;
    $('next').disabled = page * 20 >= total;
  }

  async function load(reset = false) {
    if (reset) page = 1;
    const token = ++sequence;
    $('status').textContent = 'Loading agencies...';
    const params = new URLSearchParams({ page: String(page), page_size: '20' });
    if ($('search').value.trim()) params.set('search', $('search').value.trim());
    if ($('region').value.trim()) params.set('region', $('region').value.trim());
    if ($('active').value) params.set('is_active', $('active').value);
    try {
      const [agencies, balances] = await Promise.allSettled([api.get(`/agencies/manage?${params}`), api.get('/agencies/stock')]);
      if (token !== sequence) return;
      if (agencies.status === 'rejected') throw agencies.reason;
      records = agencies.value.results || [];
      total = Number(agencies.value.total);
      stock = new Map();
      if (balances.status === 'fulfilled') for (const row of balances.value) stock.set(row.agency_id, row);
      render();
      $('status').textContent = balances.status === 'fulfilled' ? '' : `Stock unavailable: ${balances.reason.message}`;
    } catch (error) {
      if (token !== sequence) return;
      records = [];
      total = 0;
      render();
      $('status').textContent = error.message;
    }
  }

  function openEditor(agency = null) {
    if (!writable() || (!agency && user.role !== 'superadmin')) return;
    editing = agency;
    $('agency-form').reset();
    $('editor-title').textContent = agency ? `Edit agency #${agency.agency_id}` : 'Add agency';
    $('editor-error').textContent = '';
    for (const name of ['agency_name', 'address', 'region', 'coverage_areas', 'contact_number', 'email', 'reorder_threshold']) {
      $('agency-form').elements.namedItem(name).value = agency?.[name] ?? (name === 'reorder_threshold' ? 50 : '');
    }
    $('agency-editor').showModal();
  }

  async function toggle(agency) {
    if (!writable() || !window.confirm(`${agency.is_active ? 'Suspend' : 'Reactivate'} ${agency.agency_name}? Existing bookings and inventory will be retained.`)) return;
    try {
      await api.patch(`/agencies/${Number(agency.agency_id)}`, { is_active: !agency.is_active });
      toast('Agency status updated.', 'success');
      await load();
    } catch (error) {
      $('status').textContent = error.message;
    }
  }

  $('agency-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!writable()) return;
    const payload = Object.fromEntries(new FormData(event.currentTarget).entries());
    payload.reorder_threshold = Number(payload.reorder_threshold);
    if (!payload.agency_name.trim() || !payload.address.trim() || !Number.isSafeInteger(payload.reorder_threshold)) {
      $('editor-error').textContent = 'Enter a name, address and whole-cylinder reorder threshold.';
      return;
    }
    $('save-agency').disabled = true;
    $('editor-error').textContent = '';
    try {
      if (editing) await api.patch(`/agencies/${Number(editing.agency_id)}`, payload);
      else await api.post('/agencies/', payload);
      $('agency-editor').close();
      toast('Agency saved.', 'success');
      await load();
    } catch (error) {
      $('editor-error').textContent = error.message;
    } finally {
      $('save-agency').disabled = false;
    }
  });

  $('close-editor').onclick = $('cancel-editor').onclick = () => $('agency-editor').close();
  $('add-agency').onclick = () => openEditor();
  $('refresh').onclick = () => load();
  $('apply').onclick = () => load(true);
  $('active').onchange = () => load(true);
  $('search').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => load(true), 250); };
  $('previous').onclick = () => { if (page > 1) { page--; load(); } };
  $('next').onclick = () => { if (page * 20 < total) { page++; load(); } };

  async function init() {
    if (!requireAuth()) return;
    try {
      user = await api.get('/auth/me');
      if (!['superadmin', 'agency_admin', 'viewer'].includes(user.role)) throw new Error('Administrator access required.');
      renderSidebar('agencies');
      $('add-agency').hidden = user.role !== 'superadmin';
      await load();
    } catch (error) {
      $('status').textContent = error.message;
    }
  }
  init();
})();
