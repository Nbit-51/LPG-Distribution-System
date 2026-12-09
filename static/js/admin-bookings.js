(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let user, page = 1, total = 0, sequence = 0, detailSequence = 0, selected = null;
  const writable = () => ['superadmin', 'agency_admin'].includes(user?.role);
  const cell = (tr, value) => { const td = tr.insertCell(); td.textContent = value ?? '-'; return td; };

  function action(parent, text, fn, icon = null) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-sm btn-secondary';
    button.title = text;
    if (icon) {
      button.setAttribute('aria-label', text);
      const i = document.createElement('i');
      i.className = `ti ti-${icon}`;
      i.setAttribute('aria-hidden', 'true');
      button.append(i);
    } else {
      button.textContent = text;
    }
    button.onclick = fn;
    parent.append(button);
  }

  function render(rows) {
    const body = $('bookings-tbody');
    body.replaceChildren();
    for (const b of rows) {
      const tr = body.insertRow();
      cell(tr, b.booking_reference || `#${b.booking_id}`);
      cell(tr, `${b.consumer_name} (${b.consumer_type})`);
      cell(tr, b.cylinders_requested);
      cell(tr, b.agency_name);
      cell(tr, b.status);
      cell(tr, b.payment_status || 'Legacy / unconfirmed');
      cell(tr, b.delivery_status || 'pending');
      cell(tr, fmtDate(b.booking_date));
      action(cell(tr, ''), 'View booking', () => view(b.booking_id), 'eye');
    }
    if (!rows.length) {
      const td = cell(body.insertRow(), 'No bookings match this view.');
      td.colSpan = 9;
      td.className = 'table-empty';
    }
    $('page-info').textContent = `Page ${page} of ${Math.max(1, Math.ceil(total / 20))} | ${total} bookings`;
    $('previous').disabled = page <= 1;
    $('next').disabled = page * 20 >= total;
  }

  async function load(reset = false) {
    if (reset) page = 1;
    const token = ++sequence;
    $('status').textContent = 'Loading bookings...';
    const q = new URLSearchParams({ page: String(page), page_size: '20' });
    for (const [id, name] of [['filter-status', 'status'], ['filter-agency', 'agency_id'], ['filter-consumer', 'consumer_id'], ['filter-date', 'booking_date']]) {
      if ($(id).value) q.set(name, $(id).value);
    }
    if ($('filter-consumer').value && (!$('filter-consumer').checkValidity() || !Number.isSafeInteger(Number($('filter-consumer').value)))) {
      $('status').textContent = 'Consumer ID must be a positive whole number.';
      return;
    }
    try {
      const data = await api.get(`/bookings/?${q}`);
      if (token !== sequence) return;
      total = Number(data.total);
      render(data.results || []);
      $('status').textContent = '';
    } catch (error) {
      if (token !== sequence) return;
      total = 0;
      render([]);
      $('status').textContent = error.message;
    }
  }

  async function mutate(path, body, method = 'post') {
    const id = selected?.booking_id;
    if (!id) return;
    $('detail-status').textContent = 'Updating booking...';
    try {
      await api[method](path, body);
      await load();
      if ($('booking-detail').open && selected?.booking_id === id) await view(id);
      toast('Booking updated.', 'success');
    } catch (error) {
      if ($('booking-detail').open) $('detail-status').textContent = error.message;
      else toast(error.message, 'error');
    }
  }

  async function view(id) {
    const token = ++detailSequence;
    $('detail-status').textContent = '';
    $('assignment-form').hidden = true;
    $('cancel-form').hidden = true;
    $('empty-return-form').hidden = true;
    $('booking-actions').replaceChildren();
    $('detail-fields').replaceChildren();
    $('booking-history').replaceChildren();
    if (!$('booking-detail').open) $('booking-detail').showModal();
    $('detail-title').textContent = `Booking #${id}`;
    try {
      const b = await api.get(`/bookings/${Number(id)}`);
      if (token !== detailSequence) return;
      selected = b;
      for (const [label, value] of [
        ['Reference', b.booking_reference],
        ['Consumer', b.consumer_name],
        ['Agency', b.agency_name],
        ['Quantity', b.cylinders_requested],
        ['Reserved cylinders', b.allocated_quantity],
        ['Booking', b.status],
        ['Payment', b.payment_status || 'Legacy / unconfirmed'],
        ['Sandbox total', b.total_paise == null ? 'Legacy invoice' : new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(Number(b.total_paise) / 100)],
        ['Delivery', b.delivery_status],
        ['Service address', b.service_address],
        ['Preference', b.delivery_preference],
        ['Agent ID', b.agent_id],
        ['Booked', fmtDate(b.booking_date)],
      ]) {
        const dt = document.createElement('dt');
        const dd = document.createElement('dd');
        dt.textContent = label;
        dd.textContent = value ?? '-';
        dd.style.marginBottom = '10px';
        $('detail-fields').append(dt, dd);
      }
      const tools = $('booking-actions');
      if (writable() && b.status === 'pending' && b.payment_status === 'paid') {
        action(tools, 'Approve booking', () => mutate(`/bookings/${Number(id)}/status`, { status: 'approved' }, 'patch'));
      }
      if (writable() && ['pending', 'approved', 'allocated'].includes(b.status) && !b.agent_id && [null, undefined, 'pending'].includes(b.delivery_status)) {
        action(tools, 'Cancel booking', () => {
          $('cancel-reason').value = '';
          $('cancel-form').hidden = !$('cancel-form').hidden;
          if (!$('cancel-form').hidden) $('cancel-reason').focus();
        });
      }
      if (writable() && b.delivery_status === 'delivered') {
        action(tools, 'Record empty return', () => {
          $('empty-return-qty').value = String(Math.max(1, Math.min(10, Number(b.cylinders_requested || 1))));
          $('empty-return-form').hidden = !$('empty-return-form').hidden;
        });
      }
      if (writable() && b.status === 'allocated' && b.payment_status === 'paid' && !['out_for_delivery', 'delivered', 'failed', 'disputed'].includes(b.delivery_status)) {
        const agents = await api.get(`/admin/delivery-agents?agency_id=${Number(b.agency_id)}`);
        if (token !== detailSequence) return;
        $('assign-agent').replaceChildren(new Option('Select an agent', ''));
        for (const a of agents.filter(a => a.is_active && a.approval_status === 'approved' && a.availability)) {
          $('assign-agent').add(new Option(`${a.full_name} (#${a.agent_id})`, a.agent_id));
        }
        $('assignment-reason').value = '';
        $('assignment-reason').required = Boolean(b.current_assignment_id);
        $('assign-button').disabled = $('assign-agent').options.length <= 1;
        $('assignment-form').hidden = false;
      }
      try {
        const history = await api.get(`/bookings/${Number(id)}/timeline`);
        if (token !== detailSequence) return;
        for (const item of history.results || []) {
          const li = document.createElement('li');
          li.textContent = `${fmtDateTime(item.created_at)} | ${item.description || item.event}`;
          $('booking-history').append(li);
        }
        if (!$('booking-history').children.length) {
          const li = document.createElement('li');
          li.textContent = 'No recorded booking events.';
          $('booking-history').append(li);
        }
      } catch (error) {
        if (token === detailSequence) $('detail-status').textContent = `History unavailable: ${error.message}`;
      }
    } catch (error) {
      if (token === detailSequence) $('detail-status').textContent = error.message;
    }
  }

  $('cancel-form').onsubmit = async event => {
    event.preventDefault();
    if (!selected || !writable()) return;
    const reason = $('cancel-reason').value.trim();
    if (reason.length < 3 || reason.length > 255) {
      $('detail-status').textContent = 'Enter a cancellation reason between 3 and 255 characters.';
      return;
    }
    $('confirm-cancel').disabled = true;
    await mutate(`/bookings/${Number(selected.booking_id)}/cancel`, { cancellation_reason: reason });
    $('confirm-cancel').disabled = false;
  };
  $('abort-cancel').onclick = () => { $('cancel-form').hidden = true; };

  $('empty-return-form').onsubmit = async event => {
    event.preventDefault();
    if (!selected || !writable()) return;
    const qty = Number($('empty-return-qty').value);
    if (!Number.isSafeInteger(qty) || qty < 1 || qty > 10) {
      $('detail-status').textContent = 'Enter a whole cylinder count between 1 and 10.';
      return;
    }
    $('submit-empty-return').disabled = true;
    await mutate(`/supply/bookings/${Number(selected.booking_id)}/empty-return`, { quantity: qty });
    $('submit-empty-return').disabled = false;
  };

  $('assignment-form').onsubmit = async event => {
    event.preventDefault();
    if (!selected || !writable()) return;
    const reason = $('assignment-reason').value.trim(), agent = Number($('assign-agent').value);
    if (!Number.isSafeInteger(agent) || agent < 1 || (selected.current_assignment_id && reason.length < 3)) {
      $('detail-status').textContent = 'Select an agent and provide a reason for reassignment.';
      return;
    }
    $('assign-button').disabled = true;
    await mutate(`/admin/bookings/${Number(selected.booking_id)}/assign`, { agent_id: agent, reason: reason || null });
    $('assign-button').disabled = false;
  };

  $('close-detail').onclick = () => { detailSequence++; selected = null; $('booking-detail').close(); };
  $('booking-detail').addEventListener('cancel', () => { detailSequence++; selected = null; });
  $('refresh').onclick = () => load();
  $('apply').onclick = () => load(true);
  $('filter-status').onchange = $('filter-agency').onchange = () => load(true);
  $('previous').onclick = () => { if (page > 1) { page--; load(); } };
  $('next').onclick = () => { if (page * 20 < total) { page++; load(); } };

  async function init() {
    if (!requireAuth()) return;
    try {
      user = await api.get('/auth/me');
      if (!['superadmin', 'agency_admin', 'viewer'].includes(user.role)) throw new Error('Administrator access required.');
      renderSidebar('bookings');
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
