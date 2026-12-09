(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
  const money = value => value == null || !Number.isFinite(Number(value)) ? 'Unavailable' : currency.format(Number(value));
  const totalAmount = row => row.total_paise == null ? row.total_amount : Number(row.total_paise) / 100;
  const cell = (tr, value) => { const td = tr.insertCell(); td.textContent = value ?? '-'; return td; };
  let page = 1, total = 0, records = [], selected = null, sequence = 0, detailSequence = 0, searchTimer = null;

  function action(parent, icon, title, fn) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn btn-sm btn-secondary';
    b.title = title;
    b.setAttribute('aria-label', title);
    const glyph = document.createElement('i');
    glyph.className = `ti ti-${icon}`;
    glyph.setAttribute('aria-hidden', 'true');
    b.append(glyph);
    b.onclick = () => fn(b);
    parent.append(b);
  }

  function render() {
    const body = $('invoices-tbody');
    body.replaceChildren();
    for (const r of records) {
      const tr = body.insertRow();
      cell(tr, r.invoice_number);
      cell(tr, r.consumer_name);
      cell(tr, r.agency_name);
      cell(tr, `#${r.booking_id}`);
      cell(tr, money(totalAmount(r)));
      cell(tr, r.payment_method);
      cell(tr, r.payment_status);
      cell(tr, fmtDate(r.issued_at));
      const actions = cell(tr, '');
      actions.className = 'header-actions';
      action(actions, 'eye', 'View invoice', () => view(r.invoice_id));
      action(actions, 'download', 'Download invoice PDF', b => download(r.invoice_id, b));
    }
    if (!records.length) {
      const td = cell(body.insertRow(), 'No invoices match this filter.');
      td.colSpan = 9;
      td.className = 'table-empty';
    }
    $('page-info').textContent = `Page ${page} of ${Math.max(1, Math.ceil(total / 20))} | ${total} invoices`;
    $('previous').disabled = page <= 1;
    $('next').disabled = page * 20 >= total;
  }

  async function load(reset = false) {
    if (reset) page = 1;
    const token = ++sequence;
    $('status').textContent = 'Loading invoices...';
    const q = new URLSearchParams({ page: String(page), page_size: '20' });
    if ($('filter-agency').value) q.set('agency_id', $('filter-agency').value);
    if ($('search').value.trim()) q.set('search', $('search').value.trim());
    if ($('filter-status').value) q.set('payment_status', $('filter-status').value);
    try {
      const data = await api.get(`/invoices/admin?${q}`);
      if (token !== sequence) return;
      records = data.results || [];
      total = Number(data.total);
      render();
      $('status').textContent = '';
    } catch (error) {
      if (token !== sequence) return;
      records = [];
      total = 0;
      render();
      $('status').textContent = error.message;
    }
  }

  async function view(id) {
    const token = ++detailSequence;
    selected = null;
    $('invoice-fields').replaceChildren();
    $('invoice-charges').replaceChildren();
    $('detail-status').textContent = 'Loading invoice...';
    $('download-invoice').disabled = true;
    if (!$('invoice-detail').open) $('invoice-detail').showModal();
    try {
      const r = await api.get(`/invoices/${Number(id)}`);
      if (token !== detailSequence) return;
      selected = r;
      $('detail-title').textContent = r.invoice_number;
      for (const [label, value] of [
        ['Consumer', r.consumer_name],
        ['Agency', r.agency_name],
        ['Booking', `#${r.booking_id}`],
        ['Issued', fmtDateTime(r.issued_at)],
        ['Payment', `${r.payment_method} | ${r.payment_status}`],
        ['Quantity', r.quantity ?? 'Legacy / not recorded'],
        ['Unit price', r.unit_price_paise == null ? 'Legacy / not recorded' : money(Number(r.unit_price_paise) / 100)],
      ]) {
        const dt = document.createElement('dt');
        const dd = document.createElement('dd');
        dt.textContent = label;
        dd.textContent = value ?? '-';
        dd.style.marginBottom = '10px';
        $('invoice-fields').append(dt, dd);
      }
      for (const [label, value] of [['Refills', r.amount], ['CGST', r.cgst], ['SGST', r.sgst], ['Delivery', r.delivery_fee], ['Total', totalAmount(r)]]) {
        const tr = $('invoice-charges').insertRow();
        cell(tr, label);
        cell(tr, money(value));
      }
      $('detail-status').textContent = 'Sandbox/test accounting. Not proof of real-money settlement.';
      $('download-invoice').disabled = false;
    } catch (error) {
      if (token === detailSequence) $('detail-status').textContent = error.message;
    }
  }

  async function download(id, button) {
    if (button) button.disabled = true;
    try {
      const response = await fetch(`/invoices/${Number(id)}/pdf`, { headers: { Authorization: `Bearer ${getToken()}` } });
      if (response.status === 401) { clearAuth(); location.assign('/login?role=admin'); throw new Error('Session expired. Sign in again.'); }
      if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(typeof data.detail === 'string' ? data.detail : `Invoice download failed (${response.status}).`); }
      if (!(response.headers.get('content-type') || '').includes('application/pdf')) throw new Error('The server did not return an invoice PDF.');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = `invoice-${Number(id)}.pdf`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) {
      toast(error.message, 'error');
    } finally {
      if (button) button.disabled = false;
    }
  }

  $('download-invoice').onclick = () => { if (selected) download(selected.invoice_id, $('download-invoice')); };
  $('close-detail').onclick = () => { detailSequence++; selected = null; $('invoice-detail').close(); };
  $('invoice-detail').addEventListener('cancel', () => { detailSequence++; selected = null; });
  $('refresh').onclick = () => load();
  $('filter-agency').onchange = () => load(true);
  $('filter-status').onchange = () => load(true);
  $('search').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => load(true), 250); };
  $('previous').onclick = () => { if (page > 1) { page--; load(); } };
  $('next').onclick = () => { if (page * 20 < total) { page++; load(); } };

  async function init() {
    if (!requireAuth()) return;
    try {
      const user = await api.get('/auth/me');
      if (!['superadmin', 'agency_admin', 'viewer'].includes(user.role)) throw new Error('Administrator access required.');
      renderSidebar('invoices');
      let p = 1, loaded = 0, data;
      do {
        data = await api.get(`/agencies/manage?page_size=100&page=${p++}`);
        loaded += data.results.length;
        for (const a of data.results) $('filter-agency').add(new Option(a.agency_name, a.agency_id));
      } while (loaded < data.total && data.results.length);
      await load();
    } catch (error) {
      $('status').textContent = error.message;
    }
  }
  init();
})();
