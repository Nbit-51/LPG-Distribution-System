(() => {
  'use strict';
  const invEl = id => document.getElementById(id);

  function buildInventoryTable(columns, rows) {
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
      tbody.append(emptyRowEl('No inventory records.', columns.length));
    } else {
      for (const cells of rows) {
        const tr = tbody.insertRow();
        for (const val of cells) {
          const td = tr.insertCell();
          td.textContent = val ?? '—';
        }
      }
    }
    table.append(thead, tbody);
    return table;
  }

  async function loadInventory() {
    invEl('stock-status').textContent = 'Loading inventory...';
    try {
      const query = invEl('stock-agency').value ? '&agency_id=' + encodeURIComponent(invEl('stock-agency').value) : '';
      const [summary, batches, movements] = await Promise.all([
        api.get('/supply/summary?' + query),
        api.get('/supply/?page_size=100' + query),
        api.get('/supply/movements?page_size=100' + query),
      ]);
      invEl('stock-summary').replaceChildren(buildInventoryTable(
        ['Agency', 'Available', 'Reserved', 'Dispatched', 'Delivered', 'Returned', 'Damaged'],
        summary.map(s => [s.agency_name, s.available_cylinders ?? s.total_available ?? 0, s.reserved || 0, s.dispatched || 0, s.delivered || 0, s.returned || 0, s.damaged || 0])
      ));
      invEl('batch-table').replaceChildren(buildInventoryTable(
        ['Batch', 'Agency', 'Received', 'Available', 'Allocated', 'Supply date', 'Supplier'],
        batches.results.map(s => ['#' + s.stock_id, s.agency_name || '#' + s.agency_id, s.cylinders_received, s.cylinders_available, s.cylinders_allocated, fmtDate(s.supply_date), s.supplier_name || ''])
      ));
      invEl('batch-total').textContent = `Showing ${batches.results.length} of ${batches.total} batches`;
      invEl('movement-table').replaceChildren(buildInventoryTable(
        ['Time', 'Agency', 'Movement', 'Quantity', 'Booking', 'Reference', 'Notes'],
        movements.results.map(m => [fmtDateTime(m.created_at), '#' + m.agency_id, m.movement_type, m.quantity, m.booking_id ? '#' + m.booking_id : '', m.reference || '', m.notes || ''])
      ));
      invEl('stock-status').textContent = 'Updated ' + new Date().toLocaleTimeString('en-IN');
    } catch (e) {
      invEl('stock-status').textContent = e.message;
    }
  }

  async function stockSubmit(event, path) {
    event.preventDefault();
    const form = event.target;
    if (!form.reportValidity()) return;
    const body = Object.fromEntries(new FormData(form));
    for (const key of ['agency_id', 'source_agency_id', 'target_agency_id', 'cylinders_received', 'quantity', 'delta']) {
      if (key in body) body[key] = Number(body[key]);
    }
    if (path !== '/' && !window.confirm('Record this inventory change?')) return;
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      await api.post('/supply' + path, body);
      toast('Inventory updated.', 'success');
      await loadInventory();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      button.disabled = false;
    }
  }

  async function startInventory() {
    if (!requireAuth()) return;
    renderSidebar('supply');
    document.querySelectorAll('[data-stock-tab]').forEach(button => button.addEventListener('click', () => {
      document.querySelectorAll('[data-stock-tab]').forEach(b => b.classList.toggle('active', b === button));
      document.querySelectorAll('.ops-view').forEach(v => { v.hidden = v.id !== button.dataset.stockTab; });
    }));
    invEl('stock-refresh').addEventListener('click', loadInventory);
    invEl('stock-agency').addEventListener('change', loadInventory);
    for (const [id, path] of [['receipt-form', '/'], ['transfer-form', '/transfers'], ['adjustment-form', '/adjustments']]) {
      invEl(id).addEventListener('submit', e => stockSubmit(e, path));
    }
    invEl('receipt-form').elements.supply_date.value = new Date().toLocaleDateString('en-CA');
    try {
      const result = await api.get('/agencies/manage?page_size=100&is_active=true');
      for (const agency of result.results) {
        invEl('stock-agency').add(new Option(agency.agency_name, agency.agency_id));
        document.querySelectorAll('.agency-options').forEach(select => select.add(new Option(agency.agency_name, agency.agency_id)));
      }
    } catch (e) {
      toast(e.message, 'error');
    }
    await loadInventory();
  }

  startInventory();
})();
