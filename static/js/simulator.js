(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const types = ['domestic', 'essential', 'commercial'];
  const PAGE = 20;
  const RESULT_PAGE = 15;
  const STORAGE = 'lpg.algorithm-lab.scenarios.v2';
  let bookings = [], datasetPage = 0, decisionPage = 0, result = null, revision = 0, busy = false;

  const today = new Date();
  today.setMinutes(today.getMinutes() - today.getTimezoneOffset());
  $('simulation-date').value = today.toISOString().slice(0, 10);

  function dom(tag, cls = '', text = null) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function message(text, kind = '') {
    $('message').textContent = text;
    $('message').className = 'message ' + kind;
  }

  function integer(value, min = 0, max = 1000000) {
    const n = Number(value);
    if (!String(value).trim() || !Number.isSafeInteger(n) || n < min || n > max) {
      throw Error(`Expected an integer between ${min} and ${max}.`);
    }
    return n;
  }

  function validDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || !Number.isFinite(Date.parse(value + 'T00:00:00Z')) ||
        new Date(value + 'T00:00:00Z').toISOString().slice(0, 10) !== value) {
      throw Error('Use a valid YYYY-MM-DD date.');
    }
    return value;
  }

  function days(date) {
    return Math.round((Date.parse(validDate($('simulation-date').value) + 'T00:00:00Z') - Date.parse(validDate(date) + 'T00:00:00Z')) / 86400000);
  }

  function dateAgo(n) {
    const d = new Date(validDate($('simulation-date').value) + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() - n);
    return d.toISOString().slice(0, 10);
  }

  function changed() {
    revision++;
    result = null;
    $('results').hidden = true;
    $('empty').hidden = false;
    message('Scenario changed.');
  }

  const stockLookup = { agencies: new Map(), listing: false, loading: false, version: 0 };

  function stockLookupMessage(text, kind = '') {
    $('agency-stock-status').textContent = text;
    $('agency-stock-status').className = 'agency-stock-status muted small ' + kind;
  }

  function stockLookupControls() {
    const hasAgency = stockLookup.agencies.has(Number($('stock-agency').value));
    const disabled = stockLookup.listing || stockLookup.loading;
    $('stock-agency').disabled = disabled || !stockLookup.agencies.size;
    $('refresh-stock-agencies').disabled = disabled;
    $('load-agency-stock').disabled = disabled || !hasAgency;
    if ($('load-live-snapshot')) $('load-live-snapshot').disabled = disabled || !hasAgency;
  }

  function stockAgencyId(value) {
    if (!/^\d+$/.test(String(value))) throw Error('Select an authorized agency.');
    return integer(value, 1, 2147483647);
  }

  async function agencyRead(path, token) {
    const response = await fetch(path, {
      method: 'GET',
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
      cache: 'no-store',
    });
    let data;
    try { data = await response.json(); } catch { throw Error('Agency stock service returned an unreadable response.'); }
    if (!response.ok) {
      const detail = typeof data?.detail === 'string'
        ? data.detail
        : response.status === 401
          ? 'Administrator session expired. Sign in again to load agency stock.'
          : response.status === 403
            ? 'Your account cannot access agency stock.'
            : `Agency stock request failed (${response.status}).`;
      throw Error(detail);
    }
    return data;
  }

  async function loadStockAgencies() {
    if (stockLookup.listing || stockLookup.loading) return;
    const version = ++stockLookup.version;
    const previous = $('stock-agency').value;
    stockLookup.agencies.clear();
    $('stock-agency').replaceChildren(new Option('Select an agency', ''));
    $('stock-agency').value = '';
    try {
      const token = localStorage.getItem('lpg_token');
      if (!token) { stockLookupMessage('Administrator sign-in is required for agency stock.'); return; }
      stockLookup.listing = true;
      stockLookupControls();
      stockLookupMessage('Loading authorized agencies...');
      const agencies = new Map();
      let page = 1, loaded = 0, total;
      do {
        const query = new URLSearchParams({ page_size: '100', page: String(page), is_active: 'true' });
        const data = await agencyRead('/agencies/manage?' + query, token);
        if (version !== stockLookup.version || localStorage.getItem('lpg_token') !== token) return;
        if (!Array.isArray(data.results) || !Number.isSafeInteger(data.total) || data.total < 0) {
          throw Error('The authorized agency list could not be read.');
        }
        total = data.total;
        for (const agency of data.results) {
          const id = stockAgencyId(agency.agency_id);
          if (agency.is_active) agencies.set(id, agency);
        }
        loaded += data.results.length;
        if (loaded < total && !data.results.length) throw Error('The authorized agency list is incomplete. Refresh the list.');
        page++;
      } while (loaded < total);
      stockLookup.agencies = agencies;
      for (const [id, agency] of agencies) {
        $('stock-agency').append(new Option(`${agency.agency_name} (#${id})`, String(id)));
      }
      $('stock-agency').value = agencies.has(Number(previous)) ? previous : '';
      stockLookupMessage(agencies.size ? 'Authorized agencies loaded.' : 'No active agencies are available for your account.');
    } catch (error) {
      stockLookup.agencies.clear();
      stockLookupMessage(error.message, 'error');
    } finally {
      stockLookup.listing = false;
      stockLookupControls();
    }
  }

  async function loadAgencyStock() {
    if (stockLookup.listing || stockLookup.loading) return;
    try {
      const token = localStorage.getItem('lpg_token');
      if (!token) throw Error('Administrator sign-in is required for agency stock.');
      const id = stockAgencyId($('stock-agency').value);
      if (!stockLookup.agencies.has(id)) throw Error('Select an authorized agency.');
      const sentRevision = revision, version = ++stockLookup.version;
      stockLookup.loading = true;
      stockLookupControls();
      stockLookupMessage('Loading available cylinders...');
      const rows = await agencyRead('/supply/summary?agency_id=' + encodeURIComponent(id), token);
      if (version !== stockLookup.version || $('stock-agency').value !== String(id) || localStorage.getItem('lpg_token') !== token) {
        stockLookupMessage('Agency selection or session changed. Load stock again.');
        return;
      }
      if (sentRevision !== revision) {
        stockLookupMessage('Scenario changed while stock was loading. Load stock again.');
        return;
      }
      if (!Array.isArray(rows) || rows.length !== 1 || stockAgencyId(rows[0].agency_id) !== id) {
        throw Error('No matching scoped stock summary was returned.');
      }
      const amount = rows[0].total_available;
      if (amount === null || amount === undefined || typeof amount === 'boolean' || !['number', 'string'].includes(typeof amount)) {
        throw Error('The agency stock summary has no valid available-cylinder count.');
      }
      const available = integer(amount, 0, 1000000000);
      $('stock').value = String(available);
      changed();
      stockLookupMessage(`${stockLookup.agencies.get(id).agency_name}: ${available.toLocaleString()} available cylinders copied to this scenario.`, 'success');
    } catch (error) {
      stockLookupMessage(error.message, 'error');
    } finally {
      stockLookup.loading = false;
      stockLookupControls();
    }
  }

  async function loadLiveSnapshot() {
    if (stockLookup.listing || stockLookup.loading) return;
    try {
      const token = localStorage.getItem('lpg_token');
      if (!token) throw Error('Administrator sign-in is required to load live queue snapshots.');
      const id = stockAgencyId($('stock-agency').value);
      if (!stockLookup.agencies.has(id)) throw Error('Select an authorized agency.');
      const version = ++stockLookup.version;
      stockLookup.loading = true;
      stockLookupControls();
      stockLookupMessage('Loading anonymized pending queue and agency policy...');
      const snap = await agencyRead('/allocation/live-snapshot/' + encodeURIComponent(id), token);
      if (version !== stockLookup.version || $('stock-agency').value !== String(id) || localStorage.getItem('lpg_token') !== token) return;
      applyScenario({
        available_stock: snap.available_stock,
        simulation_date: snap.simulation_date,
        ageing_rate: snap.ageing_rate,
        crisis_mode: snap.crisis_mode,
        crisis_caps: snap.crisis_caps,
        bookings: snap.bookings || [],
      });
      stockLookupMessage(
        `${stockLookup.agencies.get(id).agency_name}: loaded ${(snap.bookings || []).length} anonymized pending request(s) and ${Number(snap.available_stock || 0).toLocaleString()} cylinders.`,
        'success'
      );
    } catch (error) {
      stockLookupMessage(error.message, 'error');
    } finally {
      stockLookup.loading = false;
      stockLookupControls();
    }
  }

  $('stock-agency').addEventListener('change', () => {
    stockLookup.version++;
    stockLookupControls();
    stockLookupMessage($('stock-agency').value ? 'Agency selected.' : 'Select an authorized agency.');
  });
  $('refresh-stock-agencies').onclick = loadStockAgencies;
  $('load-agency-stock').onclick = loadAgencyStock;
  if ($('load-live-snapshot')) $('load-live-snapshot').onclick = loadLiveSnapshot;

  function validateBookings(rows, reference) {
    if (!Array.isArray(rows) || rows.length > 5000) throw Error('A dataset can contain at most 5,000 bookings.');
    const ids = new Set();
    return rows.map(row => {
      const id = integer(row.booking_id, 1, 2147483647);
      if (ids.has(id)) throw Error(`Duplicate booking ID ${id}.`);
      ids.add(id);
      const name = String(row.consumer_name ?? '').trim();
      if (!name || name.length > 120) throw Error('Consumer names must contain 1 to 120 characters.');
      if (!types.includes(row.consumer_type)) throw Error('Unknown consumer class.');
      const date = validDate(row.booking_date);
      if (date > reference) throw Error('A booking cannot follow the simulation date.');
      return {
        booking_id: id,
        consumer_name: name,
        consumer_type: row.consumer_type,
        cylinders_requested: integer(row.cylinders_requested, 1),
        booking_date: date,
      };
    });
  }

  function scenario() {
    const reference = validDate($('simulation-date').value);
    const rate = Number($('ageing').value);
    if (!$('ageing').value.trim() || !Number.isFinite(rate) || rate < 0 || rate > 10) {
      throw Error('Ageing rate must be between 0 and 10.');
    }
    return {
      available_stock: integer($('stock').value, 0, 1000000000),
      simulation_date: reference,
      ageing_rate: rate,
      starvation_threshold_days: integer($('aged').value, 1, 365000),
      crisis_mode: $('crisis').checked,
      fcfs_partial: $('fcfs-partial').checked,
      smart_partial: $('smart-partial').checked,
      crisis_caps: Object.fromEntries(types.map(t => [t, integer($('cap-' + t).value)])),
      bookings: validateBookings(bookings, reference),
    };
  }

  function applyScenario(value) {
    const reference = validDate(value.simulation_date || $('simulation-date').value);
    const rows = validateBookings(value.bookings, reference);
    const stock = integer(value.available_stock ?? 16, 0, 1000000000);
    const rate = Number(value.ageing_rate ?? 0.02);
    if (!Number.isFinite(rate) || rate < 0 || rate > 10) throw Error('Invalid ageing rate.');
    const caps = Object.fromEntries(types.map(t => [t, integer(value.crisis_caps?.[t] ?? (t === 'commercial' ? 0 : 2))]));
    const threshold = integer(value.starvation_threshold_days ?? 50, 1, 365000);
    $('simulation-date').value = reference;
    $('stock').value = stock;
    $('ageing').value = rate;
    $('aged').value = threshold;
    $('crisis').checked = !!value.crisis_mode;
    $('fcfs-partial').checked = !!value.fcfs_partial;
    $('smart-partial').checked = value.smart_partial !== false;
    types.forEach(t => { $('cap-' + t).value = caps[t]; });
    bookings = rows;
    datasetPage = 0;
    $('booking-date').value = reference;
    $('caps').hidden = !$('crisis').checked;
    changed();
    renderDataset();
  }

  function renderDataset() {
    datasetPage = Math.min(datasetPage, Math.max(0, Math.ceil(bookings.length / PAGE) - 1));
    const start = datasetPage * PAGE;
    const rows = bookings.slice(start, start + PAGE);
    $('count').textContent = `${bookings.length.toLocaleString()} requests / ${bookings.reduce((n, b) => n + b.cylinders_requested, 0).toLocaleString()} cylinders`;

    const tbody = $('dataset');
    tbody.replaceChildren();
    if (!rows.length) {
      const tr = tbody.insertRow();
      const td = tr.insertCell();
      td.colSpan = 7;
      td.className = 'muted';
      td.textContent = 'No bookings';
    } else {
      for (const b of rows) {
        const tr = tbody.insertRow();
        tr.dataset.id = String(b.booking_id);

        const idCell = tr.insertCell();
        idCell.textContent = String(b.booking_id);

        const nameCell = tr.insertCell();
        const nameInput = document.createElement('input');
        nameInput.setAttribute('aria-label', `Consumer ${b.booking_id} name`);
        nameInput.dataset.field = 'consumer_name';
        nameInput.value = b.consumer_name;
        nameInput.maxLength = 120;
        nameCell.append(nameInput);

        const typeCell = tr.insertCell();
        const typeSelect = document.createElement('select');
        typeSelect.setAttribute('aria-label', `Consumer ${b.booking_id} class`);
        typeSelect.dataset.field = 'consumer_type';
        for (const t of types) {
          const opt = new Option(t[0].toUpperCase() + t.slice(1), t);
          opt.selected = b.consumer_type === t;
          typeSelect.append(opt);
        }
        typeCell.append(typeSelect);

        const qtyCell = tr.insertCell();
        const qtyInput = document.createElement('input');
        qtyInput.setAttribute('aria-label', `Booking ${b.booking_id} cylinders`);
        qtyInput.dataset.field = 'cylinders_requested';
        qtyInput.type = 'number';
        qtyInput.min = '1';
        qtyInput.max = '1000000';
        qtyInput.value = String(b.cylinders_requested);
        qtyCell.append(qtyInput);

        const dateCell = tr.insertCell();
        const dateInput = document.createElement('input');
        dateInput.setAttribute('aria-label', `Booking ${b.booking_id} date`);
        dateInput.dataset.field = 'booking_date';
        dateInput.type = 'date';
        dateInput.max = $('simulation-date').value;
        dateInput.value = b.booking_date;
        dateCell.append(dateInput);

        const waitCell = tr.insertCell();
        waitCell.className = 'num';
        waitCell.textContent = String(days(b.booking_date));

        const remCell = tr.insertCell();
        const remBtn = dom('button', 'icon remove');
        remBtn.type = 'button';
        remBtn.title = `Remove booking ${b.booking_id}`;
        remBtn.setAttribute('aria-label', `Remove booking ${b.booking_id}`);
        const glyph = dom('i', 'ti ti-x');
        glyph.setAttribute('aria-hidden', 'true');
        remBtn.append(glyph);
        remCell.append(remBtn);
      }
    }

    $('dataset-range').textContent = bookings.length ? `${start + 1}-${Math.min(start + PAGE, bookings.length)} of ${bookings.length}` : '0 bookings';
    $('previous').disabled = datasetPage === 0;
    $('next').disabled = start + PAGE >= bookings.length;
  }

  $('dataset').addEventListener('change', event => {
    const input = event.target;
    if (!input.dataset.field) return;
    const row = input.closest('tr');
    const booking = bookings.find(b => b.booking_id === Number(row.dataset.id));
    const previous = booking[input.dataset.field];
    try {
      booking[input.dataset.field] = input.dataset.field === 'cylinders_requested' ? integer(input.value, 1) : input.value;
      validateBookings(bookings, validDate($('simulation-date').value));
      changed();
      renderDataset();
    } catch (error) {
      booking[input.dataset.field] = previous;
      input.value = previous;
      message(error.message, 'error');
    }
  });

  $('dataset').addEventListener('click', event => {
    const button = event.target.closest('.remove');
    if (!button) return;
    bookings = bookings.filter(b => b.booking_id !== Number(button.closest('tr').dataset.id));
    changed();
    renderDataset();
  });

  $('add').addEventListener('submit', event => {
    event.preventDefault();
    try {
      const count = integer($('bulk').value, 1, 5000);
      if (bookings.length + count > 5000) throw Error('Maximum 5,000 bookings.');
      const base = bookings.reduce((n, b) => Math.max(n, b.booking_id), 0) + 1;
      const extra = Array.from({ length: count }, (_, i) => ({
        booking_id: base + i,
        consumer_name: $('name').value.trim() + (count > 1 ? ' ' + (i + 1) : ''),
        consumer_type: $('type').value,
        cylinders_requested: integer($('quantity').value, 1),
        booking_date: $('booking-date').value,
      }));
      bookings = validateBookings([...bookings, ...extra], $('simulation-date').value);
      datasetPage = Math.floor((bookings.length - 1) / PAGE);
      changed();
      renderDataset();
    } catch (error) {
      message(error.message, 'error');
    }
  });

  for (const id of ['stock', 'ageing', 'aged', 'crisis', 'fcfs-partial', 'smart-partial', 'cap-domestic', 'cap-essential', 'cap-commercial']) {
    $(id).addEventListener('change', () => { changed(); $('caps').hidden = !$('crisis').checked; });
  }
  $('simulation-date').addEventListener('change', () => {
    changed();
    try { validDate($('simulation-date').value); renderDataset(); } catch (error) { message(error.message, 'error'); }
  });
  $('previous').onclick = () => { datasetPage--; renderDataset(); };
  $('next').onclick = () => { datasetPage++; renderDataset(); };

  function preset() {
    const name = $('preset').value;
    let rows = [];
    if (name === 'stress') {
      rows = Array.from({ length: 5000 }, (_, i) => ({
        booking_id: i + 1,
        consumer_name: 'Stress consumer ' + (i + 1),
        consumer_type: types[i % 3],
        cylinders_requested: 1 + (i * 17 % 10),
        booking_date: dateAgo(i * 13 % 181),
      }));
    } else {
      const data = name === 'ageing'
        ? [['Old commercial', 'commercial', 5, 151], ['New domestic', 'domestic', 2, 1], ['Essential clinic', 'essential', 4, 10], ['Domestic household', 'domestic', 2, 20]]
        : [['Asha household', 'domestic', 2, 4], ['District clinic', 'essential', 5, 8], ['Market kitchen', 'commercial', 8, 12], ['Ravi household', 'domestic', 2, 2], ['Community hospital', 'essential', 3, 6], ['Neighbourhood bakery', 'commercial', 4, 9]];
      rows = data.map((r, i) => ({ booking_id: i + 1, consumer_name: r[0], consumer_type: r[1], cylinders_requested: r[2], booking_date: dateAgo(r[3]) }));
    }
    applyScenario({
      bookings: rows,
      available_stock: ({ zero: 0, shortage: 5, crisis: 12, stress: 13000, oversupply: 60, ageing: 6 })[name] ?? 16,
      simulation_date: $('simulation-date').value,
      crisis_mode: name === 'crisis',
      ageing_rate: 0.02,
      fcfs_partial: false,
      smart_partial: true,
    });
    message('Preset loaded.');
  }

  $('load-preset').onclick = () => { try { preset(); } catch (error) { message(error.message, 'error'); } };
  $('clear').onclick = () => {
    if (bookings.length && !window.confirm('Clear this simulation dataset?')) return;
    bookings = [];
    changed();
    renderDataset();
  };

  const format = value => value === null || value === undefined ? 'Not defined' : Number.isInteger(value) ? value.toLocaleString() : Number(value).toFixed(3);

  function buildAlgorithmPanel(key, label) {
    const data = result[key], m = data.metrics;
    const article = dom('article', 'algorithm');

    const title = dom('div', 'algorithm-title');
    title.append(dom('h3', '', label), dom('span', 'muted small', data.partial_splitting ? 'Partial splitting' : 'All-or-nothing'));

    const metricsGrid = dom('div', 'metrics');
    for (const [val, lbl] of [[m.fully_served, 'Fully served bookings'], [m.partially_served, 'Partially served bookings'], [m.unserved, 'Unserved bookings']]) {
      const card = dom('div', 'metric');
      card.append(dom('strong', '', String(val)), dom('span', '', lbl));
      metricsGrid.append(card);
    }

    const util = dom('div', 'utilization');
    const bar = dom('div', 'bar');
    const fill = document.createElement('span');
    fill.style.width = `${(m.utilization * 100).toFixed(2)}%`;
    bar.append(fill);
    util.append(dom('span', '', 'Utilization'), bar, dom('strong', '', `${(m.utilization * 100).toFixed(1)}%`));

    const summary = dom('div', 'toolbar small');
    summary.append(
      dom('span', '', `${m.allocated_qty.toLocaleString()} allocated / ${m.requested_qty.toLocaleString()} requested`),
      dom('span', 'muted', `${data.remaining_stock.toLocaleString()} idle`)
    );

    const chartHeading = dom('h3', '', 'Allocation order');
    chartHeading.style.marginTop = '20px';

    const canvas = document.createElement('canvas');
    canvas.id = `timeline-${key}`;
    canvas.setAttribute('aria-label', `${label} allocation order chart`);
    canvas.setAttribute('role', 'img');

    const legend = dom('div', 'legend');
    for (const [color, text] of [['var(--teal)', 'Full'], ['var(--gold)', 'Partial'], ['var(--red)', 'Unserved']]) {
      const span = document.createElement('span');
      const sw = dom('i', 'swatch');
      sw.style.background = color;
      span.append(sw, document.createTextNode(text));
      legend.append(span);
    }
    legend.append(dom('span', '', `${Math.min(120, data.decisions.length)} of ${data.decisions.length} requests`));

    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = thead.insertRow();
    for (const [col, num] of [['Class', false], ['Requested', true], ['Allocated', true], ['Unfulfilled', true]]) {
      const th = dom('th', num ? 'num' : '', col);
      headRow.append(th);
    }
    const tbody = document.createElement('tbody');
    for (const t of types) {
      const c = m.per_class[t];
      const tr = tbody.insertRow();
      tr.append(dom('td', '', t), dom('td', 'num', c.requested_qty), dom('td', 'num', c.allocated_qty), dom('td', 'num', c.unserved_qty));
    }
    table.append(thead, tbody);

    article.append(title, metricsGrid, util, summary, chartHeading, canvas, legend, table);
    return article;
  }

  function drawTimeline(key) {
    const canvas = $('timeline-' + key), box = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.round(box.width * dpr));
    canvas.height = 104 * dpr;
    const ctx = canvas.getContext('2d');
    ctx.scale(dpr, dpr);
    const rows = result[key].decisions.slice(0, 120), width = box.width;
    if (!rows.length) {
      ctx.fillStyle = '#aeb9b5';
      ctx.font = '12px Segoe UI';
      ctx.fillText('No bookings', 12, 45);
      return;
    }
    const slot = width / rows.length, max = Math.max(...rows.map(r => r.requested_qty));
    rows.forEach((r, i) => {
      const h = 65 * r.requested_qty / max;
      ctx.fillStyle = '#424a47';
      ctx.fillRect(i * slot + 1, 78 - h, Math.max(1, slot - 2), h);
      ctx.fillStyle = r.status === 'full' ? '#54cbb1' : r.status === 'partial' ? '#f1c56f' : '#ef9696';
      const allocatedH = r.allocated_qty ? 65 * r.allocated_qty / max : 3;
      ctx.fillRect(i * slot + 1, 78 - allocatedH, Math.max(1, slot - 2), allocatedH);
      if (rows.length <= 15) {
        ctx.fillStyle = '#aeb9b5';
        ctx.font = '10px Segoe UI';
        ctx.fillText('#' + r.booking_id, i * slot + 2, 95, slot - 3);
      }
    });
  }

  function renderDecisions() {
    const start = decisionPage * RESULT_PAGE;
    const total = Math.max(result.fcfs.decisions.length, result.smart.decisions.length);
    const panels = ['fcfs', 'smart'].map(key => {
      const article = dom('article', 'algorithm');
      article.append(dom('h3', '', key === 'fcfs' ? 'FCFS' : 'Smart Priority'));
      const wrap = dom('div', 'table-wrap');
      const table = dom('table', 'decision-table');
      const thead = document.createElement('thead');
      const headRow = thead.insertRow();
      for (const [col, cls] of [['Order / consumer', ''], ['Class', ''], ['Wait', 'num'], ['Got / req', 'num'], ['Decision', '']]) {
        headRow.append(dom('th', cls, col));
      }
      const tbody = document.createElement('tbody');
      const slice = result[key].decisions.slice(start, start + RESULT_PAGE);
      if (!slice.length) {
        const td = tbody.insertRow().insertCell();
        td.colSpan = 5;
        td.textContent = 'No requests';
      } else {
        slice.forEach((d, i) => {
          const tr = tbody.insertRow();
          const c1 = tr.insertCell();
          c1.append(document.createTextNode(`${start + i + 1}. ${d.consumer_name}`), document.createElement('br'), dom('span', 'muted', `#${d.booking_id} / ${d.booking_date}`));
          tr.append(c1, dom('td', '', d.consumer_type), dom('td', 'num', `${d.waiting_days}d`), dom('td', `num ${d.status}`, `${d.allocated_qty} / ${d.requested_qty}`));
          const c5 = tr.insertCell();
          const reason = dom('div', 'reason');
          reason.append(document.createTextNode(d.reason), document.createElement('br'), document.createTextNode(`Score ${d.effective_priority_score}; stock after ${d.stock_after}`));
          c5.append(dom('span', d.status, d.status), reason);
          tr.append(c5);
        });
      }
      table.append(thead, tbody);
      wrap.append(table);
      article.append(wrap);
      return article;
    });

    $('decision-panels').replaceChildren(...panels);
    $('decision-range').textContent = total ? `${start + 1}-${Math.min(start + RESULT_PAGE, total)} of ${total}` : '0 requests';
    $('decision-previous').disabled = decisionPage === 0;
    $('decision-next').disabled = start + RESULT_PAGE >= total;
  }

  function renderResults() {
    $('results').hidden = false;
    $('empty').hidden = true;
    $('comparison-policy').textContent = result.metadata.same_splitting_policy ? 'Same splitting policy' : 'Different splitting policies';
    $('algorithm-panels').replaceChildren(buildAlgorithmPanel('fcfs', 'FCFS'), buildAlgorithmPanel('smart', 'Smart Priority'));

    const definitions = [
      ['Unfulfilled cylinders', '', m => m.unserved_qty],
      ['Fraction-of-demand Jain fairness', 'Fairness across per-booking allocated/requested fractions, undefined if no stock is allocated.', m => m.jain_fairness],
      ['Served requests: mean age (days)', 'Elapsed age at simulation date, not future delivery time.', m => m.waiting.served_mean_days],
      ['Unfulfilled requests: mean age (days)', 'Includes partial and zero allocations.', m => m.waiting.unfulfilled_mean_days],
      ['Oldest unfulfilled age (days)', 'Snapshot only; cannot prove future starvation.', m => m.waiting.unfulfilled_max_days],
      ['Aged unfulfilled requests', 'Unfulfilled requests at or above the configured age threshold. Not a liveness guarantee.', m => m.aged_unfulfilled_count],
    ];
    const details = $('metric-details');
    details.replaceChildren();
    for (const [label, title, get] of definitions) {
      const tr = details.insertRow();
      const td1 = dom('td', '', label);
      if (title) td1.title = title;
      tr.append(td1, dom('td', 'num', format(get(result.fcfs.metrics))), dom('td', 'num', format(get(result.smart.metrics))));
    }

    renderDecisions();
    requestAnimationFrame(() => { drawTimeline('fcfs'); drawTimeline('smart'); });
  }

  $('run').onclick = async () => {
    if (busy) return;
    try {
      const payload = scenario(), sentRevision = revision;
      busy = true;
      $('run').disabled = true;
      $('run').setAttribute('aria-busy', 'true');
      message('Running comparison...');
      const response = await fetch('/allocation/simulate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw Error(Array.isArray(data.detail) ? data.detail.map(e => `${e.loc.join('.')}: ${e.msg}`).join('; ') : data.detail || 'Simulation failed.');
      if (sentRevision !== revision) { message('Scenario changed during comparison. Run again.'); return; }
      result = data;
      decisionPage = 0;
      renderResults();
      message('Comparison complete.', 'success');
    } catch (error) {
      message(error.message, 'error');
    } finally {
      busy = false;
      $('run').disabled = false;
      $('run').removeAttribute('aria-busy');
    }
  };

  $('decision-previous').onclick = () => { decisionPage--; renderDecisions(); };
  $('decision-next').onclick = () => { decisionPage++; renderDecisions(); };
  let resizeTimer;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (result) { drawTimeline('fcfs'); drawTimeline('smart'); } }, 100);
  });

  function savedScenarios() {
    const data = JSON.parse(localStorage.getItem(STORAGE) || '[]');
    if (!Array.isArray(data)) throw Error('Saved scenarios are not readable.');
    return data;
  }

  function renderSaved() {
    try {
      const saved = savedScenarios();
      $('saved').replaceChildren(...(saved.length ? saved.map(s => new Option(s.name, s.id)) : [new Option('No saved scenarios', '')]));
    } catch (error) {
      message(error.message, 'error');
    }
  }

  $('save').onclick = () => {
    try { scenario(); $('save-dialog').showModal(); $('save-name').focus(); } catch (error) { message(error.message, 'error'); }
  };

  $('save-form').addEventListener('submit', event => {
    if (event.submitter?.value !== 'save') return;
    event.preventDefault();
    try {
      const name = $('save-name').value.trim();
      if (!name) throw Error('Enter a scenario name.');
      const saved = savedScenarios();
      if (saved.length >= 30) throw Error('Maximum 30 saved scenarios. Delete one first.');
      saved.push({ id: crypto.randomUUID(), name, data: scenario() });
      localStorage.setItem(STORAGE, JSON.stringify(saved));
      renderSaved();
      $('save-dialog').close();
      message('Scenario saved in this browser.', 'success');
    } catch (error) {
      message(error.message, 'error');
    }
  });

  $('load-saved').onclick = () => {
    try {
      const saved = savedScenarios().find(s => s.id === $('saved').value);
      if (!saved) throw Error('Select a saved scenario.');
      applyScenario(saved.data);
      message('Saved scenario loaded.');
    } catch (error) {
      message(error.message, 'error');
    }
  };

  $('delete-saved').onclick = () => {
    try {
      if (!$('saved').value) return;
      if (!window.confirm('Delete this locally saved scenario?')) return;
      localStorage.setItem(STORAGE, JSON.stringify(savedScenarios().filter(s => s.id !== $('saved').value)));
      renderSaved();
      message('Saved scenario deleted.');
    } catch (error) {
      message(error.message, 'error');
    }
  };

  function parseCSV(text) {
    const rows = [];
    let row = [], field = '', quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (c === '"') {
        if (quoted && text[i + 1] === '"') { field += '"'; i++; }
        else if (quoted) { quoted = false; }
        else if (field === '') { quoted = true; }
        else throw Error('Malformed CSV quote.');
      } else if (c === ',' && !quoted) { row.push(field); field = ''; }
      else if ((c === '\n' || c === '\r') && !quoted) {
        if (c === '\r' && text[i + 1] === '\n') i++;
        row.push(field);
        if (row.some(v => v.trim())) rows.push(row);
        row = [];
        field = '';
      } else {
        field += c;
      }
    }
    if (quoted) throw Error('Unclosed CSV quote.');
    row.push(field);
    if (row.some(v => v.trim())) rows.push(row);
    if (!rows.length) throw Error('CSV is empty.');
    const header = rows.shift().map(v => v.trim().replace(/^\uFEFF/, ''));
    const required = ['booking_id', 'consumer_name', 'consumer_type', 'cylinders_requested', 'booking_date'];
    if (!required.every(k => header.includes(k)) || new Set(header).size !== header.length) {
      throw Error('CSV headers: ' + required.join(','));
    }
    return rows.map(values => {
      if (values.length !== header.length) throw Error('CSV row has an unexpected field count.');
      return Object.fromEntries(header.map((key, i) => [key, values[i]]));
    });
  }

  $('import').onclick = () => $('file').click();
  $('file').addEventListener('change', async () => {
    try {
      const file = $('file').files[0];
      if (!file) return;
      if (file.size > 2000000) throw Error('Import must be smaller than 2 MB.');
      const text = await file.text();
      const parsed = file.name.toLowerCase().endsWith('.csv') ? parseCSV(text) : JSON.parse(text);
      if (Array.isArray(parsed)) applyScenario({ ...scenario(), bookings: parsed });
      else applyScenario(parsed);
      message('Dataset imported.', 'success');
    } catch (error) {
      message(error.message, 'error');
    } finally {
      $('file').value = '';
    }
  });

  function csvCell(value) {
    let text = String(value ?? '');
    if (/^[=+@\-\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  }

  function csv(rows) {
    if (!rows.length) return '';
    const keys = Object.keys(rows[0]);
    return [keys, ...rows.map(row => keys.map(key => row[key]))].map(row => row.map(csvCell).join(',')).join('\r\n');
  }

  function download(name, data, type) {
    const url = URL.createObjectURL(new Blob([data], { type }));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $('export').onclick = () => {
    try {
      const kind = $('export-format').value;
      if (kind === 'scenario') download('lpg-scenario.json', JSON.stringify(scenario(), null, 2), 'application/json');
      else if (kind === 'bookings') download('lpg-bookings.csv', csv(scenario().bookings), 'text/csv');
      else {
        if (!result) throw Error('Run a comparison before exporting results.');
        if (kind === 'results') download('lpg-results.json', JSON.stringify({ scenario: scenario(), ...result }, null, 2), 'application/json');
        else download('lpg-results.csv', csv(['fcfs', 'smart'].flatMap(algorithm => result[algorithm].decisions.map((d, i) => ({
          algorithm, order: i + 1, booking_id: d.booking_id, consumer_name: d.consumer_name, consumer_type: d.consumer_type,
          booking_date: d.booking_date, waiting_days: d.waiting_days, requested_qty: d.requested_qty,
          allocated_qty: d.allocated_qty, unserved_qty: d.unserved_qty, score: d.effective_priority_score, reason: d.reason,
        })))), 'text/csv');
      }
    } catch (error) {
      message(error.message, 'error');
    }
  };

  preset();
  renderSaved();
  message('Ready.');
  loadStockAgencies();
})();
