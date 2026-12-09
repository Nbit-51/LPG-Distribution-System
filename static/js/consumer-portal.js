(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const state = { tab: 'overview', me: null, addresses: [], notifications: [], bookings: [], page: 1,
    pageSize: 10, total: 0, config: null, order: null, detailId: null, ticketId: null, quote: null,
    quoteVersion: 0, bookingVersion: 0, detailVersion: 0, walletPage: 1, paymentPage: 1, documentUrl: null, documentVersion: 0, action: null, toastTimer: null, otpTimer: null, streamStop: null, streamDebounce: null };
  const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
  const label = (value) => String(value || 'Unavailable').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  const money = (paise) => Number.isSafeInteger(Number(paise)) && paise !== null && paise !== '' && paise !== undefined ? currency.format(Number(paise) / 100) : 'Unavailable';
  const rows = (data) => Array.isArray(data) ? data : (Array.isArray(data?.results) ? data.results : []);
  const day = () => { const now = new Date(); return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`; };
  const asDate = (value) => new Date(typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value) && !/(Z|[+-]\d{2}:?\d{2})$/.test(value) ? `${value}Z` : value);
  const date = (value, withTime = false) => {
    if (!value) return 'Not provided';
    const d = asDate(value);
    if (Number.isNaN(d.getTime())) return 'Not provided';
    return withTime ? d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : d.toLocaleDateString('en-IN', { dateStyle: 'medium' });
  };
  const reference = (booking) => booking.booking_reference || `BK-${booking.booking_id}`;
  const set = (id, value) => { const el = $(id); el.textContent = value; el.classList.remove('cp-skeleton'); return el; };
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }
  const iconFallbacks = { flame: 'L', refresh: '\u21bb', logout: '\u2192', plus: '+', x: '\u00d7', 'arrow-right': '\u2192', 'arrow-up-right': '\u2197', 'chevron-left': '\u2039', 'chevron-right': '\u203a', check: '\u2713', key: '\u26bf', download: '\u2193', star: '\u2606' };
  function icon(name) { const node = el('i', null, `ti ti-${name}`); node.setAttribute('aria-hidden', 'true'); node.dataset.fallback = iconFallbacks[name] || ''; return node; }
  function button(text, callback, name, className = 'cp-button') {
    const node = el('button', null, className); node.type = 'button';
    if (name) node.append(icon(name));
    node.append(document.createTextNode(text));
    node.addEventListener('click', () => Promise.resolve(callback(node)).catch((err) => toast(err.message, true)));
    return node;
  }
  function badge(value) {
    const v = String(value || '').toLowerCase();
    let color = '';
    if (['verified', 'active', 'paid', 'captured', 'delivered', 'approved', 'resolved', 'consumer_approved'].includes(v)) color = ' cp-success';
    else if (['rejected', 'cancelled', 'failed', 'suspended', 'disputed'].includes(v)) color = ' cp-negative';
    else if (['pending', 'unverified', 'assigned', 'agent_accepted', 'created', 'processing'].includes(v)) color = ' cp-amber';
    else if (['allocated', 'out_for_delivery', 'in_progress'].includes(v)) color = ' cp-blue';
    return el('span', label(value), `cp-badge${color}`);
  }
  function definition(items) {
    const list = el('dl', null, 'cp-definition');
    items.forEach(([key, value]) => { list.append(el('dt', key), el('dd', value ?? 'Not provided')); });
    return list;
  }
  function empty(container, title, message) {
    container.classList.remove('cp-loading');
    const content = el('div', null, 'cp-empty');
    content.append(el('h3', title), el('p', message)); container.replaceChildren(content);
  }
  function loading(id, text) { const node = $(id); node.classList.add('cp-loading'); node.replaceChildren(el('p', text)); }
  function errorAt(id, err, retry) {
    const node = $(id); node.classList.remove('cp-loading');
    const box = el('div', null, 'cp-notice cp-error'); box.append(el('p', err.message || 'This service is currently unavailable.'));
    if (retry) box.append(button('Try again', retry, 'refresh', 'cp-text-button'));
    node.replaceChildren(box);
  }
  function toast(message, isError = false) {
    clearTimeout(state.toastTimer); const node = $('toast'); node.textContent = message;
    node.hidden = false; node.style.background = isError ? '#8e3035' : '';
    state.toastTimer = setTimeout(() => { node.hidden = true; }, isError ? 8500 : 5000);
  }
  function token() { return localStorage.getItem('lpg_consumer_token'); }
  function signOut() { localStorage.removeItem('lpg_consumer_token'); localStorage.removeItem('lpg_consumer'); window.location.replace('/login'); }
  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set('Authorization', `Bearer ${token() || ''}`);
    if (options.body !== undefined && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
    let response;
    try { response = await fetch(path, { ...options, headers, cache: 'no-store' }); }
    catch (_) { throw new Error('Unable to reach your agency. Check your connection and try again.'); }
    if (response.status === 401) { signOut(); throw new Error('Your session expired. Please sign in again.'); }
    if (!response.ok) {
      let data = {}; try { data = await response.json(); } catch (_) { /* Non-JSON error responses are intentionally not displayed. */ }
      const detail = Array.isArray(data.detail) ? data.detail.map((item) => item.msg).filter(Boolean).join('; ') : data.detail;
      const message = typeof detail === 'string' ? detail : response.status === 404 ? 'This service is not available yet.' : 'Your request could not be completed. Please try again.';
      const err = new Error(message); err.status = response.status; throw err;
    }
    if (options.blob) return response.blob();
    return response.status === 204 ? {} : response.json();
  }
  const post = (path, body = {}) => api(path, { method: 'POST', body: JSON.stringify(body) });
  const patch = (path, body = {}) => api(path, { method: 'PATCH', body: JSON.stringify(body) });
  function showDialog(id) { const dialog = $(id); if (!dialog.open) dialog.showModal(); }
  function clearDetail() { clearTimeout(state.otpTimer); if (state.detailId !== null) state.detailVersion++; state.detailId = null; $('booking-detail').replaceChildren(); }
  function clearDocument() { state.documentVersion++; if (state.documentUrl) URL.revokeObjectURL(state.documentUrl); state.documentUrl = null; $('document-preview').replaceChildren(); }
  function closeDialog(id) { if (id === 'detail-dialog') clearDetail(); if (id === 'document-dialog') clearDocument(); $(id).close(); }
  async function busy(node, work) { node.disabled = true; node.setAttribute('aria-busy', 'true'); try { return await work(); } finally { node.disabled = false; node.removeAttribute('aria-busy'); } }
  function formData(form) { return Object.fromEntries(new FormData(form).entries()); }
  function table(headers, data, makeCells) {
    const wrap = el('div', null, 'cp-table-wrap'); wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', headers.join(', '));
    const node = el('table', null, 'cp-table'); const head = el('thead'); const tr = el('tr');
    headers.forEach((text) => { const th = el('th', text); th.scope = 'col'; tr.append(th); }); head.append(tr);
    const body = el('tbody');
    data.forEach((item) => { const row = el('tr'); makeCells(item).forEach((value) => { const td = el('td'); td.append(value instanceof Node ? value : document.createTextNode(String(value ?? 'Not provided'))); row.append(td); }); body.append(row); });
    node.append(head, body); wrap.append(node); return wrap;
  }

  async function loadMe() {
    try {
      const data = await api('/consumers/portal/me'); state.me = data;
      const c = data.consumer || {}; const agency = data.agency || {}; const eligible = data.eligibility || {};
      $('account-error').hidden = true;
      const firstName = String(c.full_name || c.name || 'there').trim().split(/\s+/)[0];
      set('welcome', `Welcome back, ${firstName}`); set('header-name', c.full_name || c.name || 'My account');
      set('consumer-reference', `Consumer ${c.consumer_id ?? c.id ?? 'unavailable'}${c.consumer_type ? ` / ${label(c.consumer_type)}` : ''}`);
      set('summary-eligibility', eligible.eligible === true ? 'Eligible for refill' : eligible.eligible === false ? 'Not eligible yet' : 'Unavailable');
      set('eligibility-detail', eligible.next_eligible_date ? `Next eligible: ${date(eligible.next_eligible_date)}` : (eligible.reasons || []).join(' ') || 'Agency policy applies.');
      set('summary-kyc', label(c.kyc_status)); set('account-state', c.is_active === false || c.is_active === 0 ? 'Account inactive' : 'Consumer account');
      const agencyNode = $('agency-details'); agencyNode.classList.remove('cp-loading');
      if (agency.agency_name || agency.name) {
        agencyNode.replaceChildren(el('h3', agency.agency_name || agency.name), definition([['Address', agency.address], ['Phone', agency.contact_number || agency.phone], ['Email', agency.email], ['Agency ID', agency.agency_id ?? c.agency_id]]));
      } else empty(agencyNode, 'Agency details unavailable', 'Contact details have not been supplied for this account.');
      $('profile-name').value = c.full_name || c.name || ''; $('profile-email').value = c.email || ''; $('profile-phone').value = c.phone || '';
      set('kyc-description', `Status: ${label(c.kyc_status)}. Submissions require agency review; submitting does not approve your account.`);
      $('kyc-form').hidden = ['verified', 'pending'].includes(String(c.kyc_status || '').toLowerCase());
      const preferences = data.preferences || {};
      ['in_app', 'email', 'sms', 'refill_reminders'].forEach((key) => { $('preferences-form').elements[key].checked = !!preferences[key]; });
      document.querySelectorAll('[data-action="new-booking"]').forEach((node) => { node.disabled = false; });
      if (data.wallet) updateBalance(data.wallet);
      set('last-updated', `Updated ${new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`);
    } catch (err) {
      $('account-error').hidden = false; set('account-error', `Account unavailable. ${err.message}`);
      ['summary-eligibility', 'summary-kyc'].forEach((id) => set(id, 'Unavailable'));
      errorAt('agency-details', err, loadMe);
      document.querySelectorAll('[data-action="new-booking"]').forEach((node) => { node.disabled = true; });
    }
  }
  function updateBalance(wallet) { set('summary-balance', money(wallet.balance_paise)); set('wallet-balance', money(wallet.balance_paise)); }
  function bookingCard(booking) {
    const node = el('article', null, 'cp-booking-item'); const info = el('div');
    info.append(el('h3', reference(booking)), el('p', `${booking.cylinders_requested ?? booking.quantity ?? '-'} cylinder(s) / ${date(booking.booking_date || booking.requested_date)}`));
    const status = el('div', null, 'cp-item-status'); status.append(badge(booking.status), el('p', `Delivery: ${label(booking.delivery_status || 'pending')}`));
    node.append(info, status, button('Details', () => openBooking(booking.booking_id), 'arrow-up-right')); return node;
  }
  async function loadBookings() {
    const version = ++state.bookingVersion; loading('booking-list', 'Loading bookings...');
    const query = new URLSearchParams({ page: state.page, page_size: state.pageSize });
    if ($('booking-filter').value) query.set('status', $('booking-filter').value);
    $('booking-prev').disabled = true; $('booking-next').disabled = true;
    try {
      const data = await api(`/bookings/?${query}`); if (version !== state.bookingVersion) return;
      state.bookings = rows(data); state.total = Number(data.total ?? state.bookings.length);
      const list = $('booking-list'); list.classList.remove('cp-loading'); list.replaceChildren(...state.bookings.map(bookingCard));
      if (!state.bookings.length) empty(list, 'No bookings here', 'Your refill bookings will appear here after confirmation.');
      set('booking-total', `${state.total} booking${state.total === 1 ? '' : 's'}`);
      set('booking-page', `Page ${state.page} of ${Math.max(1, Math.ceil(state.total / state.pageSize))}`);
      $('booking-prev').disabled = state.page <= 1; $('booking-next').disabled = state.page * state.pageSize >= state.total;
    } catch (err) { if (version === state.bookingVersion) errorAt('booking-list', err, loadBookings); }
  }
  async function loadLatest() {
    try {
      const data = await api('/bookings/?page=1&page_size=1'); const booking = rows(data)[0]; const target = $('latest-booking'); target.classList.remove('cp-loading');
      if (!booking) { empty(target, 'Ready for your next refill?', 'No bookings have been placed on this account.'); return; }
      const block = el('article', null, 'cp-latest'); const heading = el('div', null, 'cp-latest-header');
      heading.append(el('strong', reference(booking), 'cp-latest-ref'), badge(booking.delivery_status === 'delivered' ? 'delivered' : booking.status));
      block.append(heading, definition([['Requested', date(booking.booking_date || booking.requested_date)], ['Quantity', `${booking.cylinders_requested ?? booking.quantity ?? '-'} cylinder(s)`], ['Delivery', label(booking.delivery_status || 'pending')], ['Delivery window', booking.estimated_delivery_window || 'Not provided by agency']]));
      const actions = el('div', null, 'cp-actions'); actions.append(button('View delivery & booking', () => openBooking(booking.booking_id), 'package')); block.append(actions); target.replaceChildren(block);
    } catch (err) { errorAt('latest-booking', err, loadLatest); }
  }
  function pagination(page, total, size, onChange) {
    const node = el('div', null, 'cp-pagination');
    const prev = button('', () => onChange(page - 1), 'chevron-left', 'cp-icon-button'); prev.title = 'Previous page'; prev.setAttribute('aria-label', 'Previous page'); prev.disabled = page <= 1;
    const next = button('', () => onChange(page + 1), 'chevron-right', 'cp-icon-button'); next.title = 'Next page'; next.setAttribute('aria-label', 'Next page'); next.disabled = page * size >= total;
    node.append(prev, el('span', `Page ${page} of ${Math.max(1, Math.ceil(total / size))}`), next); return node;
  }
  function renderLedger(data) {
    const list = rows(data); const target = $('wallet-ledger'); target.classList.remove('cp-loading');
    if (!list.length) { empty(target, 'No wallet transactions', 'Sandbox credits, booking debits and refund credits appear in this ledger.'); return; }
    target.replaceChildren(table(['Reference', 'Date', 'Description', 'Status', 'Amount'], list, (item) => {
      const amount = el('span', `${item.direction === 'debit' ? '-' : '+'}${money(item.amount_paise)}`, item.direction === 'debit' ? 'cp-debit' : 'cp-credit');
      return [item.reference || item.ledger_id, date(item.created_at, true), item.description || label(item.category), badge(item.status), amount];
    }));
    if (Number(data.total) > 50) target.append(pagination(state.walletPage, Number(data.total), 50, async (page) => { state.walletPage = page; await loadLedgerPage(); }));
  }
  async function loadLedgerPage() {
    loading('wallet-ledger', 'Loading ledger entries...');
    try { renderLedger(await api(`/consumers/portal/wallet/history?page=${state.walletPage}&page_size=50`)); }
    catch (err) { errorAt('wallet-ledger', err, loadLedgerPage); }
  }
  async function loadWallet() {
    try {
      const data = await api('/consumers/wallet/me'); updateBalance(data);
      if (state.walletPage === 1) renderLedger({ results: data.transactions, total: data.total }); else await loadLedgerPage();
    } catch (err) { set('summary-balance', 'Unavailable'); set('wallet-balance', 'Unavailable'); errorAt('wallet-ledger', err, loadWallet); }
  }
  async function loadConfig() {
    try {
      const config = await api('/payments/config'); state.config = config;
      const valid = config.sandbox === true && config.real_money_enabled === false && ['sandbox', 'razorpay_test'].includes(config.mode);
      $('topup-open').disabled = !valid;
      set('payment-mode', valid ? config.mode === 'razorpay_test' ? 'Razorpay TEST mode. No real-money stored value. Checkout payments are verified on the server.' : 'Server sandbox mode. No real money is charged or held.' : 'Payment configuration is unsupported. Payments are disabled.');
    } catch (err) { state.config = null; $('topup-open').disabled = true; set('payment-mode', `Payments unavailable. ${err.message}`); }
  }
  async function loadInvoices() {
    try {
      const data = rows(await api('/invoices/my')); const target = $('invoice-list'); target.classList.remove('cp-loading');
      const unpaid = data.filter((item) => ['pending', 'unpaid', 'failed'].includes(item.payment_status));
      const complete = unpaid.every((item) => Number.isSafeInteger(Number(item.total_paise)) && item.total_paise != null);
      set('summary-pending', complete ? money(unpaid.reduce((sum, item) => sum + Number(item.total_paise), 0)) : 'Unavailable');
      set('pending-detail', `${unpaid.length} unpaid invoice${unpaid.length === 1 ? '' : 's'} / sandbox`);
      if (!data.length) { empty(target, 'No invoices yet', 'Invoices appear after a booking is confirmed.'); return; }
      target.replaceChildren(table(['Invoice', 'Booking', 'Issued', 'Total', 'Payment', 'Download'], data, (item) => [item.invoice_number, `BK-${item.booking_id}`, date(item.issued_at), money(item.total_paise), badge(item.payment_status), button('PDF', (node) => busy(node, () => downloadInvoice(item)), 'download')]));
    } catch (err) { set('summary-pending', 'Unavailable'); set('pending-detail', 'Invoice service unavailable'); errorAt('invoice-list', err, loadInvoices); }
  }
  async function downloadInvoice(invoice) {
    const blob = await api(`/invoices/${encodeURIComponent(invoice.invoice_id)}/pdf`, { blob: true });
    const url = URL.createObjectURL(blob); const link = el('a'); link.href = url;
    link.download = `${String(invoice.invoice_number || `invoice-${invoice.invoice_id}`).replace(/[^a-z0-9_-]/gi, '_')}.pdf`;
    document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  async function loadPayments() {
    try {
      const response = await api(`/payments/my?page=${state.paymentPage}&page_size=50`); const data = rows(response); const target = $('payment-orders'); target.classList.remove('cp-loading');
      if (!data.length) empty(target, 'No payment orders', 'Pending, verified and failed test payments will appear here.');
      else target.replaceChildren(table(['Order', 'Purpose', 'Amount', 'Status', 'Created'], data, (item) => {
        const status = el('div'); status.append(badge(item.status)); if (item.failure_reason) status.append(el('p', item.failure_reason, 'cp-error-text'));
        return [item.order_id || item.gateway_order_id || item.payment_id, label(item.purpose), money(item.amount_paise), status, date(item.created_at, true)];
      }));
      if (Number(response.total) > 50) target.append(pagination(state.paymentPage, Number(response.total), 50, async (page) => { state.paymentPage = page; await loadPayments(); }));
      if (rows(response.refunds).length) {
        target.append(el('h3', 'Refunds'), table(['Reference', 'Booking', 'Amount', 'Status', 'Updated'], rows(response.refunds), (item) => [item.reference || item.refund_id, `BK-${item.booking_id}`, money(item.amount_paise), badge(item.status), date(item.processed_at || item.created_at, true)]));
      }
    } catch (err) { errorAt('payment-orders', err, loadPayments); }
  }
  function unread(item) { return !item.is_read && !item.read_at; }
  function notificationNode(item, compact = false) {
    const node = el('article', null, `cp-notification${unread(item) ? ' cp-unread' : ''}`); const info = el('div');
    info.append(el('h3', item.title || 'Account update'), el('p', item.message || ''), el('small', date(item.created_at, true))); node.append(info);
    if (!compact && unread(item)) node.append(button('Mark read', (btn) => busy(btn, async () => { await patch(`/notifications/${item.notification_id ?? item.id}/read`); await loadNotifications(); }), 'check', 'cp-text-button'));
    if (!compact && item.booking_id) info.append(button(`View BK-${item.booking_id}`, () => openBooking(item.booking_id), null, 'cp-text-button'));
    return node;
  }
  function renderNotifications() {
    const all = $('notification-list'); all.classList.remove('cp-loading');
    const filtered = $('unread-only').checked ? state.notifications.filter(unread) : state.notifications;
    all.replaceChildren(...filtered.map((item) => notificationNode(item)));
    if (!filtered.length) empty(all, 'You are up to date', 'There are no updates matching this view.');
    const recent = $('recent-updates'); recent.classList.remove('cp-loading'); recent.replaceChildren(...state.notifications.slice(0, 3).map((item) => notificationNode(item, true)));
    if (!state.notifications.length) empty(recent, 'No new updates', 'Your booking and delivery notifications will appear here.');
    const count = state.notifications.filter(unread).length; $('unread-count').hidden = !count; set('unread-count', count > 99 ? '99+' : count);
  }
  async function loadNotifications() {
    try { state.notifications = rows(await api('/notifications')); renderNotifications(); }
    catch (err) { errorAt('notification-list', err, loadNotifications); errorAt('recent-updates', err, loadNotifications); }
  }

  async function loadAddresses() {
    try {
      state.addresses = rows(await api('/consumers/portal/addresses')); const node = $('address-list'); node.classList.remove('cp-loading');
      node.replaceChildren(...state.addresses.map((item) => {
        const article = el('article', null, 'cp-address'); const info = el('div');
        const title = el('h3', item.label || 'Address'); if (item.is_default) title.append(document.createTextNode(' '), badge('default'));
        info.append(title, el('p', [item.address_line, item.city, item.postal_code].filter(Boolean).join(', ')));
        const actions = el('div', null, 'cp-actions'); actions.append(button('Edit', () => editAddress(item), 'edit', 'cp-text-button'), button('Remove', () => confirmAction('Remove address?', 'Past booking addresses will remain unchanged.', false, async () => { await api(`/consumers/portal/addresses/${item.address_id}`, { method: 'DELETE' }); await loadAddresses(); }), 'trash', 'cp-text-button'));
        article.append(info, actions); return article;
      }));
      if (!state.addresses.length) empty(node, 'No saved addresses', 'Add a delivery address before placing your refill booking.');
      fillAddresses(); return true;
    } catch (err) { errorAt('address-list', err, loadAddresses); $('book-address').replaceChildren(new Option('Addresses unavailable', '')); return false; }
  }
  function fillAddresses() {
    const select = $('book-address'); const selected = select.value;
    select.replaceChildren(new Option('Select service address', ''), ...state.addresses.map((item) => new Option(`${item.label || 'Address'}: ${item.address_line}, ${item.city || ''}`, String(item.address_id))));
    const preferred = state.addresses.find((item) => String(item.address_id) === selected) || state.addresses.find((item) => item.is_default);
    if (preferred) select.value = String(preferred.address_id);
  }
  function editAddress(address = null) {
    const form = $('address-form'); form.reset();
    if (address) ['address_id', 'label', 'address_line', 'city', 'postal_code'].forEach((key) => { form.elements[key].value = address[key] || ''; });
    form.elements.is_default.checked = !!address?.is_default; set('address-error', ''); showDialog('address-dialog');
  }
  async function loadDocuments() {
    try {
      const data = rows(await api('/documents/')); const node = $('document-list'); node.classList.remove('cp-loading');
      if (!data.length) { empty(node, 'No uploaded photos', 'Photo upload is optional and requires separate agency review.'); return; }
      node.replaceChildren(...data.map((item) => {
        const entry = el('article', null, 'cp-address'); const info = el('div');
        info.append(el('h3', label(item.document_type || 'identity_photo')), el('p', `Photo ${item.document_id ?? item.id} / ${date(item.created_at || item.uploaded_at)}`, 'cp-muted'), badge(item.review_status || 'submitted'));
        entry.append(info, button('View privately', (btn) => busy(btn, () => previewDocument(item)), 'eye', 'cp-text-button')); return entry;
      }));
    } catch (err) { errorAt('document-list', err, loadDocuments); }
  }
  async function previewDocument(document) {
    clearDocument(); const version = state.documentVersion; showDialog('document-dialog'); loading('document-preview', 'Loading private photo...');
    try {
      const blob = await api(`/documents/${encodeURIComponent(document.document_id ?? document.id)}/file`, { blob: true });
      if (version !== state.documentVersion || !$('document-dialog').open) return;
      if (!['image/jpeg', 'image/png'].includes(blob.type) || blob.size > 4 * 1024 * 1024) throw new Error('Only JPEG or PNG identity photos up to 4 MiB can be previewed.');
      state.documentUrl = URL.createObjectURL(blob); const image = el('img', null, 'cp-private-photo');
      image.src = state.documentUrl; image.alt = 'Private identity photo';
      image.addEventListener('error', () => { if (version === state.documentVersion) errorAt('document-preview', new Error('This photo could not be displayed.')); });
      const node = $('document-preview'); node.classList.remove('cp-loading'); node.replaceChildren(image, el('p', 'Private document. Agency review is separate from photo upload.', 'cp-muted'));
    } catch (err) { if (version === state.documentVersion) errorAt('document-preview', err); }
  }
  async function openNewBooking() {
    if (!state.me) { toast('Your account must load before booking.', true); return; }
    const eligibility = state.me.eligibility;
    if (eligibility?.eligible === false) { toast((eligibility.reasons || []).join(' ') || 'Your account is not eligible for a new refill yet.', true); return; }
    $('booking-form').reset(); set('booking-form-error', ''); $('book-date').min = day(); $('book-date').value = day();
    const maxQty = Math.max(1, Math.min(10, Number(state.me.consumer?.cylinder_quota || 5)));
    $('book-quantity').max = String(maxQty);
    $('waitlist-wrap').hidden = state.me.stock?.available !== 0;
    $('book-waitlist').checked = false;
    const type = state.me.consumer?.consumer_type || 'domestic';
    if (!Array.from($('book-type').options).some((option) => option.value === type)) $('book-type').append(new Option(label(type), type));
    $('book-type').value = type; Array.from($('book-type').options).forEach((option) => { option.disabled = option.value !== type; }); $('book-date').max = day();
    $('book-submit').disabled = true; showDialog('booking-dialog');
    await loadAddresses(); await updateQuote();
    if (!state.addresses.length) set('booking-form-error', 'Add a service address under Account, then return to book a refill.');
  }
  async function updateQuote() {
    const version = ++state.quoteVersion; state.quote = null; $('book-submit').disabled = true;
    const maxQty = Math.max(1, Number($('book-quantity').max || 5));
    const quantity = Number($('book-quantity').value);
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > maxQty) { set('booking-quote', `Choose a whole quantity from 1 to ${maxQty}.`); return; }
    set('booking-quote', 'Checking current charges...');
    try {
      const query = new URLSearchParams({ quantity, cylinder_type: $('book-type').value, delivery_tier: 'standard' });
      const quote = await api(`/consumers/portal/quote?${query}`); if (version !== state.quoteVersion) return;
      if (!Number.isSafeInteger(quote.total_paise)) throw new Error('The agency returned an invalid charge quote. Booking is unavailable.');
      state.quote = quote; const node = $('booking-quote');
      node.replaceChildren(el('strong', `Estimated total: ${money(quote.total_paise)} / sandbox`), definition([['Refill', money(quote.subtotal_paise)], ['CGST', money(quote.cgst_paise)], ['SGST', money(quote.sgst_paise)], ['Delivery', money(quote.delivery_fee_paise)]]));
      const stock = state.me?.stock; if (stock?.available != null) node.append(el('p', `${stock.available} cylinder(s) currently available at agency. Allocation is not guaranteed until approved.`));
      $('book-submit').disabled = !state.addresses.length;
    } catch (err) { if (version === state.quoteVersion) set('booking-quote', `Charges unavailable. ${err.message}`); }
  }
  function idempotency(prefix) { return `${prefix}-${crypto.randomUUID()}`; }
  async function submitBooking(event) {
    event.preventDefault(); const form = event.currentTarget; const node = $('book-submit');
    if (!state.quote) return; set('booking-form-error', '');
    await busy(node, async () => {
      try {
        const data = formData(form); data.quantity = Number(data.quantity); data.address_id = Number(data.address_id);
        data.allow_waitlist = Boolean($('book-waitlist').checked);
        const fingerprint = JSON.stringify(data);
        data.idempotency_key = form.dataset.requestFingerprint === fingerprint && form.dataset.requestKey ? form.dataset.requestKey : idempotency('booking');
        form.dataset.requestKey = data.idempotency_key; form.dataset.requestFingerprint = fingerprint;
        const result = await post('/consumers/portal/book', data); const booking = result.booking || result;
        if (!booking.booking_id) throw new Error('Booking response is incomplete. Refresh your history before trying again.');
        delete form.dataset.requestKey; closeDialog('booking-dialog'); toast(`Booking ${reference(booking)} confirmed.`);
        await refreshFinancials();
        if (data.payment_method === 'razorpay') await startPayment({ purpose: 'booking', booking_id: booking.booking_id }, `booking-${booking.booking_id}`);
        else await openBooking(booking.booking_id);
      } catch (err) { set('booking-form-error', err.message); if (!$('booking-dialog').open) toast(err.message, true); }
    });
  }
  async function loadCheckoutScript() {
    if (typeof window.Razorpay === 'function') return;
    await new Promise((resolve, reject) => {
      const script = document.createElement('script'); script.src = 'https://checkout.razorpay.com/v1/checkout.js'; script.async = true;
      script.onload = resolve; script.onerror = () => { script.remove(); reject(new Error('Test checkout could not load. Check your connection or try again later.')); }; document.head.append(script);
    });
  }
  async function startPayment(request, key) {
    await loadConfig(); const config = state.config;
    if (!config || config.sandbox !== true || config.real_money_enabled !== false || !['sandbox', 'razorpay_test'].includes(config.mode)) throw new Error('Only configured sandbox and Razorpay TEST payments are supported.');
    const order = await post('/payments/orders', { ...request, idempotency_key: key || idempotency(request.purpose) });
    state.order = order;
    if (!order.order_id || !Number.isSafeInteger(order.amount_paise)) throw new Error('The server did not return a valid payment order.');
    if (config.mode === 'sandbox') {
      set('sandbox-order', `Order ${order.order_id}`); set('sandbox-amount', money(order.amount_paise)); set('sandbox-error', ''); showDialog('payment-dialog'); return;
    }
    const keyId = order.key_id || config.key_id;
    if (!keyId || !keyId.startsWith('rzp_test_')) throw new Error('A Razorpay TEST key is required. Live checkout is disabled.');
    await loadCheckoutScript();
    const checkout = new window.Razorpay({ key: keyId, order_id: order.order_id, amount: order.amount_paise,
      currency: 'INR', name: 'LPG Distribution - TEST', description: 'Sandbox payment. No real-money stored value.',
      prefill: { name: state.me?.consumer?.full_name || '', email: state.me?.consumer?.email || '', contact: state.me?.consumer?.phone || '' },
      handler: async (response) => {
        try {
          await post('/payments/verify', { order_id: order.order_id, razorpay_payment_id: response.razorpay_payment_id, razorpay_signature: response.razorpay_signature });
          delete $('topup-form').dataset.requestKey; delete $('topup-form').dataset.requestAmount;
          toast('Test payment verified by the server.'); await refreshFinancials();
        } catch (err) { toast(`Payment not confirmed: ${err.message} Refresh payment history before retrying.`, true); await loadPayments(); }
      }, modal: { ondismiss: () => { toast('Checkout closed. The order may remain pending.'); loadPayments(); } }, theme: { color: '#17664e' }
    });
    checkout.on('payment.failed', (response) => { toast(response.error?.description || 'Test payment failed. No wallet credit has been granted.', true); loadPayments(); });
    checkout.open();
  }
  async function captureSandbox(node) {
    await busy(node, async () => {
      try {
        if (state.config?.mode !== 'sandbox' || !state.order?.order_id) throw new Error('No valid sandbox order is selected.');
        await post(`/payments/sandbox/orders/${encodeURIComponent(state.order.order_id)}/capture`);
        state.order = null; delete $('topup-form').dataset.requestKey; delete $('topup-form').dataset.requestAmount;
        closeDialog('payment-dialog'); toast('Sandbox settlement confirmed by the server.'); await refreshFinancials();
      } catch (err) { set('sandbox-error', err.message); }
    });
  }

  async function openBooking(id) {
    const version = ++state.detailVersion; state.detailId = id; clearTimeout(state.otpTimer);
    set('detail-title', `Booking BK-${id}`); loading('booking-detail', 'Loading booking and delivery...'); showDialog('detail-dialog');
    try {
      const booking = await api(`/bookings/${id}`); if (version !== state.detailVersion) return;
      const node = $('booking-detail'); node.classList.remove('cp-loading'); set('detail-title', reference(booking));
      const statuses = el('div', null, 'cp-actions'); statuses.append(badge(booking.status), badge(booking.delivery_status || 'pending'));
      node.replaceChildren(statuses, definition([['Requested', date(booking.booking_date || booking.requested_date)], ['Quantity', booking.cylinders_requested ?? booking.quantity], ['Address', booking.service_address || booking.address_snapshot || booking.delivery_address || 'See saved service address'], ['Preference', booking.delivery_preference || booking.delivery_instructions || 'None provided'], ['Payment', label(booking.payment_status || booking.invoice?.payment_status)], ['Invoice total', money(booking.total_paise ?? booking.invoice?.total_paise)], ['Delivery window', booking.estimated_delivery_window || 'Not provided by agency']]));
      const actions = el('div', null, 'cp-actions');
      if (['pending', 'approved', 'allocated'].includes(booking.status) && [null, undefined, 'pending'].includes(booking.delivery_status) && !booking.agent_id) actions.append(button('Cancel booking', () => confirmAction('Cancel this booking?', 'The agency cancellation policy applies. Eligible refunds are recorded by the server.', true, async (reason) => { await post(`/bookings/${id}/cancel`, { cancellation_reason: reason || null }); await refreshFinancials(); await openBooking(id); }), 'x', 'cp-button cp-danger'));
      if (booking.payment_method === 'razorpay' && ['pending', 'unpaid', 'failed'].includes(booking.payment_status || booking.invoice?.payment_status) && booking.status !== 'cancelled') actions.append(button('Pay (test mode)', (btn) => busy(btn, () => startPayment({ purpose: 'booking', booking_id: id }, `booking-${id}`)), 'credit-card'));
      actions.append(button('Raise an issue', () => openTicket(id), 'lifebuoy'));
      if (booking.delivery_status === 'delivered' && !booking.delivery_agent_rating) actions.append(button('Delivery feedback', () => confirmAction('Delivery feedback', 'How was your delivery?', true, async (feedback, rating) => { await post(`/bookings/${id}/rate-agent`, { rating, feedback: feedback || null }); toast('Thank you for your feedback.'); await openBooking(id); }, true), 'star'));
      node.append(actions, el('h3', 'Delivery assignment'));
      const delivery = el('div'); node.append(delivery); const timeline = el('div'); node.append(el('h3', 'Booking timeline'), timeline);
      await Promise.allSettled([loadDelivery(id, delivery, version), loadTimeline(id, timeline, version)]);
    } catch (err) { if (version === state.detailVersion) errorAt('booking-detail', err, () => openBooking(id)); }
  }
  async function loadDelivery(id, node, version) {
    try {
      const delivery = await api(`/consumer/bookings/${id}/delivery`); if (version !== state.detailVersion) return;
      if (!delivery.assignment_id && !delivery.agent) { empty(node, 'No agent assigned yet', 'Your agency will assign an approved delivery agent after allocation.'); return; }
      const agent = delivery.agent || {};
      node.replaceChildren(definition([['Agent', agent.name || agent.full_name || 'Not provided'], ['Agent phone', agent.phone], ['Agent verification', label(agent.approval_status)], ['Delivery state', label(delivery.state)], ['Your decision', label(delivery.consumer_approval || 'pending')], ['Approval deadline', delivery.approval_deadline ? date(delivery.approval_deadline, true) : 'Not provided']]));
      const actions = el('div', null, 'cp-actions');
      const approvalExpired = delivery.approval_deadline && asDate(delivery.approval_deadline).getTime() <= Date.now();
      if (delivery.state === 'agent_accepted' && approvalExpired) node.append(el('p', 'The approval deadline has expired. Contact your agency for reassignment; delivery cannot proceed without approval.', 'cp-notice cp-amber-note'));
      if (delivery.state === 'agent_accepted' && delivery.consumer_approval !== 'approved' && !approvalExpired) {
        actions.append(button('Approve agent', () => confirmAction('Approve this delivery agent?', `Approve ${agent.name || agent.full_name || 'the assigned agent'} for this booking.`, false, async () => { await post(`/consumer/bookings/${id}/agent-approval`, { approved: true }); toast('Agent approved.'); await openBooking(id); await loadNotifications(); }), 'check', 'cp-button cp-primary'));
        actions.append(button('Request another agent', () => confirmAction('Request another agent?', 'Your agency will be notified to reassign this delivery. A reason is optional.', true, async (reason) => { await post(`/consumer/bookings/${id}/agent-approval`, { approved: false, reason: reason || null }); toast('Reassignment requested.'); await openBooking(id); }), 'user-x', 'cp-button cp-danger'));
      } else if (delivery.state === 'assigned') node.append(el('p', 'Awaiting agent acceptance. Consumer approval opens after the agent accepts.', 'cp-muted'));
      if (delivery.state === 'out_for_delivery') actions.append(button('Get delivery verification code', (btn) => busy(btn, () => issueVerification(id, node, version)), 'key', 'cp-button cp-primary'));
      if (delivery.state === 'delivered') actions.append(button('Dispute delivery', () => confirmAction('Dispute this delivery?', 'Describe the problem. The agency will review the delivery verification and your report.', true, async (reason) => { if (!reason.trim()) throw new Error('Please describe the delivery issue.'); await post(`/consumer/bookings/${id}/dispute`, { reason }); toast('Delivery dispute submitted.'); await openBooking(id); }), 'alert-triangle', 'cp-button cp-danger'));
      node.append(actions, el('p', 'Live location tracking is not available. Delivery dates and states above come from your agency.', 'cp-muted'));
      if (rows(delivery.events).length) {
        const events = el('ol', null, 'cp-timeline');
        delivery.events.forEach((event) => { const item = el('li'); item.append(el('strong', label(event.to_state)), el('p', event.reason || ''), el('time', date(event.created_at, true))); events.append(item); }); node.append(el('h3', 'Delivery events'), events);
      }
      if (['assigned', 'agent_accepted', 'consumer_approved'].includes(delivery.state)) {
        const form = el('form', null, 'cp-form'); const field = el('label', 'Delivery instructions'); const input = el('textarea'); input.maxLength = 1000; input.rows = 2; input.value = delivery.delivery_instructions || ''; field.append(input);
        const submit = el('button', 'Save instructions', 'cp-button'); submit.type = 'submit'; form.append(field, submit);
        form.addEventListener('submit', async (event) => { event.preventDefault(); try { await busy(submit, () => patch(`/consumer/bookings/${id}/instructions`, { delivery_instructions: input.value })); toast('Delivery instructions saved.'); } catch (err) { toast(err.message, true); } }); node.append(form);
      }
    } catch (err) { if (version === state.detailVersion) node.replaceChildren(el('p', `Delivery details unavailable. ${err.message}`, 'cp-notice cp-error')); }
  }
  async function issueVerification(id, node, version) {
    const [result, qr] = await Promise.all([
      post(`/consumer/bookings/${id}/verification`),
      api(`/qr/${id}`).catch(() => null),
    ]);
    if (version !== state.detailVersion || !$('detail-dialog').open) return;
    const previous = node.querySelector('[data-verification]'); if (previous) previous.remove();
    const box = el('div', null, 'cp-notice'); box.dataset.verification = 'true';
    box.append(el('strong', 'Delivery verification'), el('p', 'Share this code with the assigned agent only after receiving your cylinder.'), el('div', result.otp, 'cp-otp'), el('p', `Expires ${date(result.expires_at, true)}. This code is single use and private to your account.`));
    if (qr && typeof qr.png_b64 === 'string' && qr.png_b64) {
      const qrWrap = el('div', null, 'cp-qr-wrap');
      const qrImg = el('img', null, 'cp-qr-img');
      qrImg.src = `data:image/png;base64,${qr.png_b64}`;
      qrImg.alt = 'Delivery confirmation QR code';
      qrWrap.append(qrImg, el('p', 'Agent can scan this QR code directly during handover.', 'cp-muted'));
      box.append(qrWrap);
    }
    node.append(box);
    clearTimeout(state.otpTimer); const remaining = new Date(result.expires_at).getTime() - Date.now();
    state.otpTimer = setTimeout(() => { box.replaceChildren(el('strong', 'This verification code has expired. Request a new code when you receive the cylinder.')); }, Math.max(0, Math.min(remaining || 0, 2147483647)));
  }
  async function loadTimeline(id, node, version) {
    try {
      const events = rows(await api(`/bookings/${id}/timeline`)); if (version !== state.detailVersion) return;
      if (!events.length) { empty(node, 'No timeline events yet', 'Booking events are recorded as the agency processes your refill.'); return; }
      const list = el('ol', null, 'cp-timeline');
      events.forEach((event) => { const item = el('li'); item.append(el('strong', event.title || label(event.action || event.event_type || event.status)), el('p', event.message || event.description || ''), el('time', date(event.created_at || event.timestamp, true))); list.append(item); }); node.replaceChildren(list);
    } catch (err) { if (version === state.detailVersion) node.replaceChildren(el('p', `Timeline unavailable. ${err.message}`, 'cp-muted')); }
  }
  function confirmAction(title, description, withReason, action, withRating = false) {
    $('action-form').reset(); state.action = action; set('action-title', title); set('action-description', description); set('action-error', '');
    $('action-reason-label').hidden = !withReason; $('action-rating-label').hidden = !withRating; showDialog('action-dialog');
  }
  async function loadSupport() {
    try {
      const tickets = rows(await api('/support/tickets')); const node = $('support-list'); node.classList.remove('cp-loading');
      if (!tickets.length) { empty(node, 'No open conversations', 'Need help with a booking, payment or delivery? Create a support ticket.'); return; }
      node.replaceChildren(...tickets.map((ticket) => {
        const item = el('article', null, 'cp-ticket'); const info = el('div'); info.append(el('h3', `${ticket.ticket_number || `Ticket ${ticket.ticket_id}`} / ${ticket.subject}`), el('p', ticket.description), el('small', `${label(ticket.category)} / ${date(ticket.created_at, true)}`));
        const actions = el('div'); actions.append(badge(ticket.status), button('Conversation', () => openConversation(ticket), 'messages', 'cp-text-button')); item.append(info, actions); return item;
      }));
    } catch (err) { errorAt('support-list', err, loadSupport); }
  }
  function openTicket(bookingId = null) { $('ticket-form').reset(); if (bookingId) $('ticket-form').elements.booking_id.value = bookingId; set('ticket-error', ''); showDialog('ticket-dialog'); }
  async function openConversation(ticket) {
    state.ticketId = ticket.ticket_id; set('conversation-title', ticket.ticket_number || `Ticket ${ticket.ticket_id}`); $('message-form').reset(); set('message-error', ''); showDialog('conversation-dialog'); await loadConversation();
  }
  async function loadConversation() {
    const id = state.ticketId; loading('conversation-messages', 'Loading messages...');
    try {
      const data = rows(await api(`/support/tickets/${id}/messages`)); if (id !== state.ticketId) return;
      const node = $('conversation-messages'); node.classList.remove('cp-loading'); node.replaceChildren(...data.map((message) => { const item = el('article', null, 'cp-message'); const content = el('div'); content.append(el('strong', message.sender_name || label(message.sender_kind || message.sender_type)), el('p', message.message), el('small', date(message.created_at, true))); item.append(content); return item; }));
      if (!data.length) empty(node, 'No replies yet', 'The agency will respond in this conversation.');
    } catch (err) { if (id === state.ticketId) errorAt('conversation-messages', err, loadConversation); }
  }
  function handleForm(id, errorId, work) {
    $(id).addEventListener('submit', async (event) => { event.preventDefault(); const form = event.currentTarget; const btn = form.querySelector('button[type="submit"]'); set(errorId, '');
      await busy(btn, async () => { try { await work(formData(form), form); } catch (err) { set(errorId, err.message); } });
    });
  }
  async function loadCylinderCadence() {
    try {
      const data = await api('/consumers/cylinder-status');
      const note = $('cadence-note');
      if (data && Number.isFinite(Number(data.avg_cycle_days)) && Number(data.sample_deliveries) >= 2) {
        note.textContent = `Typical refill cadence: every ~${data.avg_cycle_days} days (${data.sample_deliveries} past deliveries).`;
        note.hidden = false;
      } else {
        note.hidden = true;
      }
    } catch (_) {
      $('cadence-note').hidden = true;
    }
  }
  function connectConsumerEvents() {
    if (state.streamStop || !token()) return;
    let stopped = false, controller = null, retryMs = 3000, timer = null;
    async function listen() {
      if (stopped || !token()) return;
      controller = new AbortController();
      try {
        const res = await fetch('/events/stream', {
          headers: { Authorization: `Bearer ${token()}`, Accept: 'text/event-stream' },
          cache: 'no-store',
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          if ([401, 403, 404].includes(res.status)) return;
          throw new Error('stream closed');
        }
        retryMs = 3000;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (!stopped) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let idx;
          while ((idx = buffer.indexOf('\n\n')) !== -1) {
            const chunk = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            if (chunk.includes('data:')) {
              clearTimeout(state.streamDebounce);
              state.streamDebounce = setTimeout(() => { refreshFinancials(); }, 500);
            }
          }
        }
      } catch (err) {
        if (stopped || err?.name === 'AbortError') return;
      }
      if (!stopped) {
        timer = setTimeout(listen, retryMs);
        retryMs = Math.min(30000, retryMs * 2);
      }
    }
    listen();
    state.streamStop = () => { stopped = true; clearTimeout(timer); if (controller) controller.abort(); };
  }
  async function refreshFinancials() { await Promise.allSettled([loadMe(), loadLatest(), loadBookings(), loadWallet(), loadInvoices(), loadPayments(), loadNotifications(), loadCylinderCadence()]); }
  function switchTab(name, focus = false) {
    if (!['overview', 'bookings', 'wallet', 'notifications', 'support', 'account'].includes(name)) name = 'overview';
    state.tab = name;
    document.querySelectorAll('[data-tab]').forEach((node) => { const selected = node.dataset.tab === name; node.setAttribute('aria-selected', String(selected)); node.tabIndex = selected ? 0 : -1; $(`panel-${node.dataset.tab}`).hidden = !selected; });
    if (focus) $(`tab-${name}`).focus();
    history.replaceState(null, '', `#${name}`);
    if (name === 'support') loadSupport();
    if (name === 'account') { loadAddresses(); loadDocuments(); }
  }
  async function refresh() {
    await Promise.allSettled([refreshFinancials(), loadConfig(), loadAddresses(), ...(state.tab === 'support' ? [loadSupport()] : [])]);
  }
  function init() {
    if (!token()) { window.location.replace('/login'); return; }
    document.querySelectorAll('.ti').forEach((node) => { const name = Array.from(node.classList).find((item) => item.startsWith('ti-'))?.slice(3); node.dataset.fallback = iconFallbacks[name] || ''; });
    if (document.fonts) document.fonts.load('20px tabler-icons').then((fonts) => { if (fonts.length) document.body.classList.add('cp-icons-ready'); }).catch(() => {});
    $('signout').addEventListener('click', signOut);
    $('refresh').addEventListener('click', (event) => busy(event.currentTarget, refresh));
    document.querySelectorAll('[data-tab]').forEach((node) => {
      node.addEventListener('click', () => switchTab(node.dataset.tab));
      node.addEventListener('keydown', (event) => {
        const tabs = Array.from(document.querySelectorAll('[data-tab]')); const index = tabs.indexOf(node); let next;
        if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
        if (event.key === 'ArrowLeft') next = (index - 1 + tabs.length) % tabs.length;
        if (event.key === 'Home') next = 0; if (event.key === 'End') next = tabs.length - 1;
        if (next !== undefined) { event.preventDefault(); switchTab(tabs[next].dataset.tab, true); tabs[next].scrollIntoView({ block: 'nearest', inline: 'nearest' }); }
      });
    });
    document.querySelectorAll('[data-go]').forEach((node) => node.addEventListener('click', () => switchTab(node.dataset.go, true)));
    document.querySelectorAll('[data-close]').forEach((node) => node.addEventListener('click', () => closeDialog(node.dataset.close)));
    document.querySelectorAll('[data-action="new-booking"]').forEach((node) => node.addEventListener('click', () => openNewBooking().catch((err) => toast(err.message, true))));
    $('detail-dialog').addEventListener('close', clearDetail);
    $('document-dialog').addEventListener('close', clearDocument);
    window.addEventListener('pagehide', () => { clearDocument(); clearDetail(); if (state.streamStop) state.streamStop(); });
    $('booking-dialog').addEventListener('close', () => { state.quoteVersion++; state.quote = null; });
    $('booking-filter').addEventListener('change', () => { state.page = 1; loadBookings(); });
    $('booking-prev').addEventListener('click', () => { if (state.page > 1) { state.page--; loadBookings(); } });
    $('booking-next').addEventListener('click', () => { if (state.page * state.pageSize < state.total) { state.page++; loadBookings(); } });
    $('unread-only').addEventListener('change', renderNotifications);
    $('topup-open').disabled = true; $('topup-open').addEventListener('click', () => { set('topup-error', ''); showDialog('topup-dialog'); });
    $('sandbox-capture').addEventListener('click', (event) => captureSandbox(event.currentTarget));
    $('address-open').addEventListener('click', () => editAddress()); $('ticket-open').addEventListener('click', () => openTicket());
    $('book-type').addEventListener('change', updateQuote); $('book-quantity').addEventListener('input', updateQuote); $('booking-form').addEventListener('submit', submitBooking);
    handleForm('topup-form', 'topup-error', async (data, form) => {
      if (!/^\d+(\.\d{1,2})?$/.test(data.amount)) throw new Error('Enter a positive amount with up to two decimal places.');
      const [whole, fraction = ''] = data.amount.split('.'); const amount = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
      if (!Number.isSafeInteger(amount) || amount < 100 || amount > 10000000) throw new Error('Enter an amount from INR 1 to INR 100,000.');
      const key = form.dataset.requestAmount === String(amount) && form.dataset.requestKey ? form.dataset.requestKey : idempotency('wallet'); form.dataset.requestKey = key; form.dataset.requestAmount = String(amount);
      await startPayment({ purpose: 'wallet', amount_paise: amount }, key); closeDialog('topup-dialog');
    });
    handleForm('profile-form', 'profile-status', async (data) => { await patch('/consumers/portal/profile', data); await loadMe(); set('profile-status', 'Profile saved.'); });
    handleForm('preferences-form', 'preferences-status', async (_, form) => { const data = {}; ['in_app', 'email', 'sms', 'refill_reminders'].forEach((key) => { data[key] = form.elements[key].checked; }); await patch('/consumers/portal/preferences', data); set('preferences-status', 'Preferences saved. External delivery requires a configured adapter.'); });
    handleForm('kyc-form', 'kyc-result', async (data, form) => { await post('/consumers/kyc/submit', data); form.reset(); await loadMe(); set('kyc-result', 'Submitted for agency review. This is not an approval.'); });
    handleForm('document-form', 'document-status', async (_, form) => {
      const file = form.elements.file.files[0];
      if (!file || !['image/jpeg', 'image/png'].includes(file.type) || !/\.(jpe?g|png)$/i.test(file.name)) throw new Error('Choose a JPEG or PNG photo. PDF and other file types are not accepted.');
      if (file.size === 0 || file.size > 4 * 1024 * 1024) throw new Error('The photo must be non-empty and no larger than 4 MiB.');
      const body = new FormData(); body.append('file', file); body.append('document_type', form.elements.document_type.value);
      await api('/documents/', { method: 'POST', body }); form.reset(); set('document-status', 'Photo uploaded privately for agency review. Your verification status has not been changed.'); await loadDocuments();
    });
    handleForm('address-form', 'address-error', async (data, form) => { const id = data.address_id; delete data.address_id; data.is_default = form.elements.is_default.checked; if (id) await patch(`/consumers/portal/addresses/${id}`, data); else await post('/consumers/portal/addresses', data); closeDialog('address-dialog'); await loadAddresses(); toast('Address saved.'); });
    handleForm('ticket-form', 'ticket-error', async (data) => { data.booking_id = data.booking_id ? Number(data.booking_id) : null; await post('/support/tickets', data); closeDialog('ticket-dialog'); toast('Support ticket submitted.'); switchTab('support', true); });
    handleForm('message-form', 'message-error', async (data, form) => { await post(`/support/tickets/${state.ticketId}/messages`, { message: data.message }); form.reset(); await loadConversation(); });
    handleForm('action-form', 'action-error', async (data) => { if (!state.action) return; await state.action(data.reason || '', Number(data.rating)); closeDialog('action-dialog'); state.action = null; });
    handleForm('reset-confirm-form', 'reset-confirm-status', async (data) => { await post('/auth/password-reset/confirm', data); $('reset-confirm-form').reset(); signOut(); });
    $('password-reset').addEventListener('click', (event) => busy(event.currentTarget, async () => { try { const email = state.me?.consumer?.email; if (!email) throw new Error('Add your registered email before requesting a recovery token.'); const data = await post('/auth/password-reset/request', { account: email, kind: 'consumer' }); set('password-status', data.message || 'Recovery request received. Check your registered email when email delivery is configured.'); } catch (err) { set('password-status', err.message); } }));
    switchTab(window.location.hash.slice(1)); refresh(); connectConsumerEvents();
  }
  init();
}());
