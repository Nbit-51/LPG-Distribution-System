(() => {
  'use strict';

  const ops = { data: null, forecast: null, tab: 'overview', activeTicketId: null };
  const el = id => document.getElementById(id);
  const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });
  const rupees = value => inr.format(Number(value || 0));

  let streamStop = null;
  let streamDebounce = null;

  function query() {
    const q = new URLSearchParams();
    for (const [id, key] of [['agency', 'agency_id'], ['from', 'start'], ['to', 'end']]) {
      if (el(id).value) q.set(key, el(id).value);
    }
    return '?' + q;
  }

  function tdCell(content) {
    const td = document.createElement('td');
    if (content instanceof Node) td.append(content);
    else if (Array.isArray(content)) td.append(...content);
    else td.textContent = content ?? '—';
    return td;
  }

  function tableSection(title, columns, rows) {
    const frag = document.createDocumentFragment();
    const headingWrap = domEl('div', 'section-heading');
    headingWrap.append(domEl('h2', '', title));

    const tableWrap = domEl('div', 'table-wrap');
    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = thead.insertRow();
    for (const col of columns) {
      const th = document.createElement('th');
      th.textContent = col;
      headRow.append(th);
    }
    const tbody = document.createElement('tbody');
    if (!rows.length) {
      tbody.append(emptyRowEl('No records for this view.', columns.length));
    } else {
      for (const cells of rows) {
        const tr = tbody.insertRow();
        for (const item of cells) tr.append(tdCell(item));
      }
    }
    table.append(thead, tbody);
    tableWrap.append(table);
    frag.append(headingWrap, tableWrap);
    return frag;
  }

  function actionBtn(name, id, label, decision = '') {
    if (getUser()?.role === 'viewer' && !['documents', 'thread'].includes(name)) {
      return domEl('span', 'text-muted', 'Read only');
    }
    const btn = domEl('button', 'btn btn-sm btn-outline', label);
    btn.type = 'button';
    btn.dataset.action = name;
    btn.dataset.id = String(id);
    btn.dataset.decision = String(decision);
    return btn;
  }

  function btnGroup(...nodes) {
    const span = domEl('span', 'header-actions');
    span.append(...nodes);
    return span;
  }

  function renderInsights(forecastData) {
    const mount = el('insights');
    if (!forecastData || !Array.isArray(forecastData.forecast)) {
      mount.hidden = true;
      mount.replaceChildren();
      return;
    }

    mount.hidden = false;
    const forecastCard = domEl('article', 'insight-card');
    forecastCard.append(domEl('h3', '', `7-day demand outlook (${forecastData.shortage_risk} risk)`));

    const summaryText = forecastData.days_of_supply == null
      ? `Projected 7-day demand: ${forecastData.total_projected_demand} cylinders against ${forecastData.available_stock} available.`
      : `Projected 7-day demand: ${forecastData.total_projected_demand} cylinders | Available: ${forecastData.available_stock} (~${forecastData.days_of_supply} days of supply).`;
    forecastCard.append(domEl('p', '', `${summaryText} ${forecastData.recommendation_desc || ''}`));

    const bars = domEl('div', 'forecast-bars');
    const maxVal = Math.max(1, ...forecastData.forecast.map(d => Number(d.predicted_qty ?? d.projected_demand ?? 0)));
    for (const day of forecastData.forecast) {
      const val = Number(day.predicted_qty ?? day.projected_demand ?? 0);
      const col = domEl('div', 'forecast-bar');
      const bar = domEl('span', 'bar');
      const pct = Math.max(8, Math.round((val / maxVal) * 44));
      bar.style.height = `${pct}px`;
      bar.title = `${day.date} (${day.day}): ${val} cylinders`;
      col.append(
        domEl('span', '', String(val)),
        bar,
        domEl('span', '', String(day.day).slice(0, 3))
      );
      bars.append(col);
    }
    forecastCard.append(bars);

    const rebalanceCard = domEl('article', 'insight-card');
    rebalanceCard.append(domEl('h3', '', 'Inter-agency stock rebalancing'));
    const suggestions = Array.isArray(forecastData.rebalance_suggestions) ? forecastData.rebalance_suggestions : [];
    if (!suggestions.length) {
      rebalanceCard.append(domEl('p', '', 'No surplus-to-deficit stock transfers recommended right now.'));
    } else {
      for (const s of suggestions) {
        const row = domEl('div', 'rebalance-item');
        const info = domEl('span', '', `${s.source_agency_name} -> ${s.target_agency_name}: ${s.suggested_quantity} cylinders`);
        row.append(info);
        if (getUser()?.role === 'superadmin') {
          const btn = domEl('button', 'btn btn-sm btn-primary', 'Transfer');
          btn.type = 'button';
          btn.addEventListener('click', async () => {
            if (!window.confirm(`Transfer ${s.suggested_quantity} cylinders from ${s.source_agency_name} to ${s.target_agency_name}?`)) return;
            btn.disabled = true;
            try {
              await api.post('/supply/transfers', {
                source_agency_id: s.source_agency_id,
                target_agency_id: s.target_agency_id,
                quantity: s.suggested_quantity,
                notes: 'Automated demand-forecast rebalancing from operations dashboard',
              });
              toast('Stock transfer recorded.', 'success');
              await loadOperations();
            } catch (err) {
              toast(err.message, 'error');
              btn.disabled = false;
            }
          });
          row.append(btn);
        }
        rebalanceCard.append(row);
      }
    }
    mount.replaceChildren(forecastCard, rebalanceCard);
  }

  async function loadOperations() {
    el('refresh').disabled = true;
    el('status').textContent = 'Loading operations...';
    const agencyQs = el('agency').value ? `?agency_id=${encodeURIComponent(el('agency').value)}` : '';
    try {
      const [overviewRes, forecastRes] = await Promise.allSettled([
        api.get('/operations/overview' + query()),
        api.get('/admin/demand-forecast' + agencyQs),
      ]);
      if (overviewRes.status === 'rejected') throw overviewRes.reason;
      ops.data = overviewRes.value;
      ops.forecast = forecastRes.status === 'fulfilled' ? forecastRes.value : null;

      const t = ops.data.totals;
      const values = [
        ['Bookings', t.booking_volume],
        ['Awaiting allocation', t.pending_bookings],
        ['Available cylinders', t.available_cylinders ?? t.available_stock],
        ['Allocated bookings', t.allocated_bookings],
        ['Dispatched cylinders', t.dispatched_cylinders],
        ['Delivered cylinders', t.delivered_cylinders],
        ['Pending agent approvals', t.pending_agents],
        ['Pending KYC', t.pending_kyc],
        ['Outstanding invoices', rupees(t.outstanding_payments)],
        ['Open support', t.open_support],
        ['Failed deliveries', t.failed_deliveries],
        ['Low stock agencies', ops.data.low_stock.length],
        ['Reserved cylinders', t.reserved_cylinders],
        ['Sandbox wallet liability', rupees((t.wallet_liability_paise || 0) / 100)],
      ];

      const metricsMount = el('metrics');
      metricsMount.replaceChildren(...values.map(([label, value]) => {
        const card = domEl('article', 'ops-metric');
        card.append(domEl('p', '', label), domEl('strong', '', String(value)));
        return card;
      }));

      renderInsights(ops.forecast);
      el('status').textContent = 'Updated ' + new Date().toLocaleTimeString('en-IN');
      await renderOperations();
    } catch (e) {
      el('status').textContent = e.message;
      el('view').textContent = 'Operations could not load. Check database configuration and migrations.';
    } finally {
      el('refresh').disabled = false;
    }
  }

  async function renderOperations() {
    if (!ops.data) return;
    const agency = el('agency').value ? '?agency_id=' + encodeURIComponent(el('agency').value) : '';
    try {
      if (ops.tab === 'overview') {
        const stockTable = tableSection(
          'Agency inventory',
          ['Agency', 'Received', 'Available', 'Reserved', 'Dispatched', 'Delivered', 'Supply', 'Crisis'],
          ops.data.stock_summary.map(s => [
            s.agency_name,
            s.total_received,
            s.available_cylinders,
            s.reserved,
            s.dispatched,
            s.delivered,
            badgeEl(s.available_cylinders <= s.reorder_threshold ? 'low stock' : 'available'),
            s.crisis_active == null
              ? 'Status unavailable'
              : actionBtn('crisis', s.agency_id, s.crisis_active ? 'Resolve crisis' : 'Activate crisis', s.crisis_active ? 'resolve' : 'activate'),
          ])
        );
        const bookingsTable = tableSection(
          'Recent bookings',
          ['Reference', 'Consumer', 'Type', 'Agency', 'Cylinders', 'Booking', 'Delivery', 'Date'],
          ops.data.recent_bookings.map(b => [
            b.booking_reference || ('#' + b.booking_id),
            b.consumer_name,
            badgeEl(b.consumer_type),
            b.agency_name,
            b.cylinders_requested,
            badgeEl(b.status),
            badgeEl(b.delivery_status || 'pending'),
            fmtDate(b.created_at),
          ])
        );
        el('view').replaceChildren(stockTable, bookingsTable);
      } else if (ops.tab === 'approvals') {
        const v = await api.get('/operations/verifications' + agency);
        const consumerTable = tableSection(
          'Consumer verification',
          ['Name', 'Agency', 'Document type', 'Photos', 'Decision'],
          v.consumers.map(c => [
            c.full_name,
            '#' + c.agency_id,
            c.kyc_doc_type || '—',
            actionBtn('documents', c.consumer_id, 'Review', 'consumer'),
            btnGroup(
              actionBtn('kyc', c.consumer_id, 'Approve', 'verified'),
              actionBtn('kyc', c.consumer_id, 'Reject', 'rejected')
            ),
          ])
        );
        const agentTable = tableSection(
          'Agent approval',
          ['Name', 'Agency', 'Phone', 'Photos', 'Decision'],
          v.agents.map(a => [
            a.full_name,
            '#' + a.agency_id,
            a.phone,
            actionBtn('documents', a.agent_id, 'Review', 'agent'),
            btnGroup(
              actionBtn('agent', a.agent_id, 'Approve', 'approved'),
              actionBtn('agent', a.agent_id, 'Reject', 'rejected')
            ),
          ])
        );
        el('view').replaceChildren(consumerTable, agentTable);
      } else if (ops.tab === 'dispatch') {
        const agents = await api.get('/admin/delivery-agents/metrics' + agency);
        const dispatchRows = ops.data.recent_bookings
          .filter(b => b.status === 'allocated' && b.delivery_status !== 'delivered')
          .map(b => {
            const select = document.createElement('select');
            select.id = `assign-${b.booking_id}`;
            select.setAttribute('aria-label', `Agent for booking ${b.booking_id}`);
            select.add(new Option('Select approved available agent', ''));
            for (const a of agents.filter(a => a.approval_status === 'approved' && a.is_active && a.availability && a.agency_id === b.agency_id)) {
              select.add(new Option(`${a.full_name} (${a.active_deliveries || 0} active)`, a.agent_id));
            }
            const controls = domEl('div', 'header-actions');
            controls.append(select, actionBtn('assign', b.booking_id, 'Assign'));
            return [
              '#' + b.booking_id,
              b.consumer_name,
              b.agent_name || 'Unassigned',
              badgeEl(b.delivery_status || 'pending'),
              controls,
            ];
          });
        el('view').replaceChildren(tableSection('Dispatch - latest 50 bookings', ['Booking', 'Consumer', 'Agent', 'State', 'Assignment'], dispatchRows));
      } else if (ops.tab === 'events') {
        const rows = await api.get('/operations/events');
        el('view').replaceChildren(
          tableSection(
            'Operational activity',
            ['Time', 'Actor', 'Action', 'Record'],
            rows.map(r => [
              fmtDateTime(r.created_at),
              `${r.actor_type} #${r.actor_id || 'system'}`,
              r.action,
              `${r.entity_type} #${r.entity_id}`,
            ])
          )
        );
      } else if (ops.tab === 'support') {
        const result = await api.get('/support/tickets' + agency);
        const rows = result.results || result;
        el('view').replaceChildren(
          tableSection(
            'Support queue',
            ['Reference', 'Subject', 'Priority', 'Status', 'Resolution'],
            rows.map(t => [
              t.ticket_number,
              t.subject,
              badgeEl(t.priority),
              badgeEl(t.status),
              btnGroup(
                actionBtn('thread', t.ticket_id, 'History'),
                actionBtn('ticket', t.ticket_id, 'Update', t.status)
              ),
            ])
          )
        );
      } else if (ops.tab === 'payments') {
        const [result, refunds] = await Promise.all([
          api.get('/payments/admin' + agency),
          api.get('/payments/refunds' + agency),
        ]);
        const rows = result.results || result;
        const payTable = tableSection(
          'Test payments and reconciliation',
          ['Reference', 'Consumer', 'Booking', 'Purpose', 'Amount', 'Status', 'Action'],
          rows.map(p => [
            p.reference || p.order_id || p.payment_id,
            '#' + p.consumer_id,
            p.booking_id ? '#' + p.booking_id : '—',
            p.purpose,
            rupees((p.amount_paise || 0) / 100),
            badgeEl(p.status),
            actionBtn('reconcile', p.order_id || p.payment_id, 'Reconcile'),
          ])
        );
        const refundTable = tableSection(
          'Refund review',
          ['Reference', 'Booking', 'Amount', 'Method', 'Status', 'Action'],
          (refunds.results || []).map(r => [
            r.reference,
            '#' + r.booking_id,
            rupees((r.amount_paise || 0) / 100),
            r.method,
            badgeEl(r.status),
            r.status === 'processed' ? 'Complete' : actionBtn('refund', r.refund_id, 'Reconcile'),
          ])
        );
        el('view').replaceChildren(payTable, refundTable);
      }
    } catch (e) {
      el('view').textContent = e.message;
    }
  }

  async function handleOperation(e) {
    const b = e.target.closest('[data-action]');
    if (!b) return;
    const id = b.dataset.id;
    try {
      if (b.dataset.action === 'crisis') {
        if (!window.confirm(`${b.dataset.decision === 'resolve' ? 'Resolve' : 'Activate'} crisis for agency #${id}?`)) return;
        const stock = ops.data.stock_summary.find(s => String(s.agency_id) === id);
        await api.post(`/allocation/crisis/${id}/${b.dataset.decision}`, {
          threshold_cylinders: stock ? stock.reorder_threshold : 50,
          notes: 'Confirmed from operations',
        });
      }
      if (b.dataset.action === 'documents') { await showDocuments(b.dataset.decision, id); return; }
      if (b.dataset.action === 'thread') {
        const result = await api.get(`/support/tickets/${id}/messages`);
        const messages = result.results || result;
        showDetails('Ticket history', messages.map(m => `${fmtDateTime(m.created_at)} | ${m.sender_type}\n${m.message}`).join('\n\n') || 'No responses yet.');
        return;
      }
      if (b.dataset.action === 'ticket') {
        ops.activeTicketId = id;
        el('ticket-status').value = ['open', 'in_progress', 'resolved', 'closed'].includes(b.dataset.decision) ? b.dataset.decision : 'in_progress';
        el('ticket-message').value = '';
        el('ticket-error').textContent = '';
        el('ticket-dialog').showModal();
        return;
      }
      if (b.dataset.action === 'kyc') await api.patch(`/admin/consumers/${id}/kyc`, { status: b.dataset.decision });
      if (b.dataset.action === 'agent') await api.patch(`/admin/delivery-agents/${id}/approval`, { approval_status: b.dataset.decision });
      if (b.dataset.action === 'assign') {
        const selected = el('assign-' + id).value;
        if (!selected) return toast('Select an approved agent.', 'error');
        await api.post(`/admin/bookings/${id}/assign?agent_id=${encodeURIComponent(selected)}`, {});
      }
      if (b.dataset.action === 'reconcile') await api.post(`/payments/${encodeURIComponent(id)}/reconcile`, {});
      if (b.dataset.action === 'refund') await api.post(`/payments/refunds/${id}/reconcile`, {});
      await loadOperations();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  function showDetails(title, text) {
    const dialog = domEl('dialog', 'ops-dialog');
    const heading = domEl('h2', '', title);
    const body = domEl('pre', '', text);
    const close = domEl('button', 'btn btn-secondary', 'Close');
    close.type = 'button';
    close.onclick = () => dialog.close();
    dialog.append(heading, body, close);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
    return dialog;
  }

  async function showDocuments(kind, id) {
    const result = await api.get(`/documents/?actor_type=${encodeURIComponent(kind)}&actor_id=${encodeURIComponent(id)}`);
    const records = result.results || result;
    const dialog = showDetails('Verification photos', records.length ? '' : 'No identity photos uploaded.');
    for (const record of records) {
      const button = domEl('button', 'btn btn-outline', `${record.document_type} | ${fmtDate(record.created_at)}`);
      button.type = 'button';
      button.onclick = async () => {
        try {
          const response = await fetch(`/documents/${record.document_id}/file`, { headers: { Authorization: 'Bearer ' + getToken() } });
          if (!response.ok) throw Error('Photo could not load.');
          const url = URL.createObjectURL(await response.blob());
          const image = document.createElement('img');
          image.src = url;
          image.alt = 'Private verification photo';
          dialog.append(image);
          button.disabled = true;
          dialog.addEventListener('close', () => URL.revokeObjectURL(url), { once: true });
        } catch (e) {
          toast(e.message, 'error');
        }
      };
      dialog.append(button);
    }
  }

  el('ticket-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!ops.activeTicketId) return;
    el('save-ticket').disabled = true;
    el('ticket-error').textContent = '';
    try {
      await api.patch(`/support/tickets/${encodeURIComponent(ops.activeTicketId)}`, {
        status: el('ticket-status').value,
        message: el('ticket-message').value.trim(),
      });
      el('ticket-dialog').close();
      toast('Support ticket updated.', 'success');
      await loadOperations();
    } catch (err) {
      el('ticket-error').textContent = err.message;
    } finally {
      el('save-ticket').disabled = false;
    }
  });

  el('close-ticket-dialog').onclick = el('cancel-ticket-dialog').onclick = () => {
    ops.activeTicketId = null;
    el('ticket-dialog').close();
  };

  async function startOperations() {
    if (!requireAuth()) return;
    renderSidebar('dashboard');
    el('refresh').addEventListener('click', loadOperations);
    el('filters').addEventListener('submit', e => { e.preventDefault(); loadOperations(); });
    el('view').addEventListener('click', handleOperation);
    document.querySelector('.ops-tabs').addEventListener('click', e => {
      const b = e.target.closest('[data-tab]');
      if (!b) return;
      ops.tab = b.dataset.tab;
      document.querySelectorAll('[data-tab]').forEach(t => t.classList.toggle('active', t === b));
      renderOperations();
    });

    const user = getUser();
    if (['superadmin', 'agency_admin'].includes(user?.role)) {
      el('run-sweep').hidden = false;
      el('run-sweep').addEventListener('click', async () => {
        el('run-sweep').disabled = true;
        try {
          const agencyQs = el('agency').value ? `?agency_id=${encodeURIComponent(el('agency').value)}` : '';
          const res = await api.post('/operations/maintenance/sweep' + agencyQs, {});
          toast(`Sweep done: ${(res.expired_approvals || []).length} expired approvals, ${res.shortages_recorded || 0} shortages checked.`, 'success');
          await loadOperations();
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          el('run-sweep').disabled = false;
        }
      });
    }

    try {
      const a = await api.get('/agencies/manage?page_size=100');
      for (const item of a.results || []) el('agency').add(new Option(item.agency_name, item.agency_id));
    } catch (e) {
      el('status').textContent = e.message;
    }
    await loadOperations();

    streamStop = connectEventStream(getToken, () => {
      clearTimeout(streamDebounce);
      streamDebounce = setTimeout(loadOperations, 600);
    });
  }

  window.addEventListener('beforeunload', () => { if (streamStop) streamStop(); });
  startOperations();
})();
