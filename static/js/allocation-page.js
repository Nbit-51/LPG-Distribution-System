(() => {
  'use strict';
  const element = id => document.getElementById(id);
  const PAGE_SIZE = 25;
  const state = {
    user: null, agencies: new Map(), selected: null, ready: false, busy: false,
    crisisActive: null, version: 0, historyVersion: 0, historyPage: 1, historyTotal: 0,
  };
  const value = number => number === null || number === undefined ? 'Not returned' : String(number);

  function message(text, tone = '') {
    element('page-message').textContent = text;
    element('page-message').dataset.tone = tone;
  }

  function agencyId(raw) {
    if (!/^\d+$/.test(String(raw))) throw new Error('Select an authorized agency.');
    const id = Number(raw);
    if (!Number.isSafeInteger(id) || id <= 0) throw new Error('Select an authorized agency.');
    return id;
  }

  function selectedAgency() {
    const id = agencyId(element('agency-select').value);
    if (state.selected !== id || !state.agencies.has(id)) throw new Error('Select an authorized agency.');
    if (state.user.role !== 'superadmin' && agencyId(state.user.agency_id) !== id) {
      throw new Error('This agency is outside your account scope.');
    }
    return { id, name: state.agencies.get(id).agency_name };
  }

  function canWrite() {
    return ['superadmin', 'agency_admin'].includes(state.user?.role);
  }

  function controls() {
    const readable = state.selected !== null;
    const writable = readable && state.ready && canWrite() && !state.busy;
    element('agency-select').disabled = state.busy || !state.agencies.size;
    element('refresh-agency').disabled = !readable || state.busy;
    element('refresh-history').disabled = !readable || state.busy;
    element('run-allocation').disabled = !writable;
    element('activate-crisis').disabled = !writable || state.crisisActive !== false;
    element('resolve-crisis').disabled = !writable || state.crisisActive !== true;
    element('crisis-threshold').disabled = !writable || state.crisisActive !== false;
    element('crisis-reason').disabled = !writable || state.crisisActive !== false;
    element('history-previous').disabled = !readable || state.busy || state.historyPage <= 1;
    element('history-next').disabled = !readable || state.busy || state.historyPage * PAGE_SIZE >= state.historyTotal;
  }

  function emptyRow(id, columns, text) {
    element(id).replaceChildren(emptyRowEl(text, columns));
  }

  function appendCell(tr, text) {
    const td = tr.insertCell();
    td.textContent = text ?? 'Not returned';
    return td;
  }

  function resetAgency() {
    state.ready = false;
    state.crisisActive = null;
    state.historyPage = 1;
    state.historyTotal = 0;
    state.historyVersion++;
    element('allocation-result').hidden = true;
    element('crisis-status').textContent = 'Select an agency.';
    element('crisis-status').dataset.active = '';
    element('crisis-threshold').value = '';
    element('crisis-reason').value = '';
    element('policy-version').textContent = '';
    element('history-range').textContent = '';
    for (const metric of ['demand', 'supply', 'shortage']) element('metric-' + metric).textContent = 'Not loaded';
    emptyRow('policy-body', 4, 'Select an agency.');
    emptyRow('history-body', 7, 'Select an agency.');
    controls();
  }

  async function loadAgencies() {
    const agencies = new Map();
    const own = state.user.role === 'superadmin' ? null : agencyId(state.user.agency_id);
    let page = 1;
    let loaded = 0;
    let total;
    do {
      const query = new URLSearchParams({ page: String(page), page_size: '100', is_active: 'true' });
      if (own !== null) query.set('agency_id', String(own));
      const data = await api.get('/agencies/manage?' + query);
      if (!Array.isArray(data.results) || !Number.isSafeInteger(data.total) || data.total < 0) {
        throw new Error('The authorized agency list could not be read.');
      }
      total = data.total;
      for (const agency of data.results) {
        const id = agencyId(agency.agency_id);
        if (own !== null && id !== own) throw new Error('The agency response is outside your account scope.');
        if (!agency.is_active) continue;
        agencies.set(id, agency);
      }
      loaded += data.results.length;
      if (loaded < total && data.results.length === 0) throw new Error('The authorized agency list is incomplete. Refresh the page.');
      page++;
    } while (loaded < total);
    state.agencies = agencies;
    const select = element('agency-select');
    select.replaceChildren(new Option('Select an agency', ''));
    for (const [id, agency] of agencies) {
      select.append(new Option(`${agency.agency_name} (#${id})`, String(id)));
    }
    select.value = '';
    controls();
    message(agencies.size ? 'Select an agency to load its operational records.' : 'No active agencies are available for your account.');
  }

  async function loadHistory() {
    if (state.selected === null) return;
    const { id } = selectedAgency();
    const version = ++state.historyVersion;
    const page = state.historyPage;
    emptyRow('history-body', 7, 'Loading allocation history...');
    element('history-range').textContent = '';
    try {
      const query = new URLSearchParams({ agency_id: String(id), page: String(page), page_size: String(PAGE_SIZE) });
      const data = await api.get('/allocation/history?' + query);
      if (version !== state.historyVersion || state.selected !== id) return;
      if (!Array.isArray(data.results) || !Number.isSafeInteger(data.total) || data.total < 0 ||
          data.results.some(row => agencyId(row.agency_id) !== id)) throw new Error('Invalid scoped allocation history response.');
      state.historyTotal = data.total;
      if (page > 1 && !data.results.length && data.total > 0) {
        state.historyPage = Math.ceil(data.total / PAGE_SIZE);
        return loadHistory();
      }
      const tbody = element('history-body');
      tbody.replaceChildren();
      for (const row of data.results) {
        const tr = tbody.insertRow();
        appendCell(tr, `#${row.booking_id}`);
        appendCell(tr, row.full_name);
        appendCell(tr, row.consumer_type);
        appendCell(tr, row.agency_name);
        appendCell(tr, row.cylinders_allocated);
        appendCell(tr, row.priority_score);
        appendCell(tr, row.allocated_at ? fmtDateTime(row.allocated_at) : null);
      }
      if (!data.results.length) emptyRow('history-body', 7, 'No allocation history for this agency.');
      element('history-range').textContent = data.total ? `${(page - 1) * PAGE_SIZE + 1}-${(page - 1) * PAGE_SIZE + data.results.length} of ${data.total}` : '0 records';
    } catch (error) {
      if (version !== state.historyVersion || state.selected !== id) return;
      state.historyTotal = 0;
      emptyRow('history-body', 7, 'Could not load allocation history: ' + error.message);
    } finally {
      if (version === state.historyVersion) controls();
    }
  }

  async function loadAgency() {
    const { id } = selectedAgency();
    const version = ++state.version;
    state.ready = false;
    state.crisisActive = null;
    for (const metric of ['demand', 'supply', 'shortage']) element('metric-' + metric).textContent = 'Not loaded';
    element('crisis-status').textContent = 'Loading crisis status...';
    element('policy-version').textContent = '';
    emptyRow('policy-body', 4, 'Loading allocation policy...');
    controls();
    message('Loading agency records...');
    const history = loadHistory();
    try {
      const [shortage, crisis, policy] = await Promise.all([
        api.get(`/allocation/shortage/${id}`),
        api.get(`/allocation/crisis/${id}/status`),
        api.get(`/allocation/policy/${id}`),
      ]);
      if (version !== state.version || state.selected !== id) return;
      if (agencyId(shortage.agency_id) !== id || agencyId(crisis.agency_id) !== id || agencyId(policy.agency_id) !== id ||
          !Array.isArray(policy.classes) || ![true, false, 0, 1].includes(crisis.is_active)) {
        throw new Error('Agency records are incomplete or outside the selected scope.');
      }
      for (const metric of ['demand', 'supply', 'shortage']) element('metric-' + metric).textContent = value(shortage[metric]);
      state.crisisActive = Boolean(crisis.is_active);
      element('crisis-status').textContent = state.crisisActive ? 'Crisis mode active' : 'Crisis mode inactive';
      element('crisis-status').dataset.active = String(state.crisisActive);
      element('crisis-threshold').value = crisis.threshold_cylinders ?? '';
      element('policy-version').textContent = `Version ${value(policy.version)} | Ageing rate ${value(policy.ageing_rate)} / day`;
      const policyBody = element('policy-body');
      policyBody.replaceChildren();
      for (const row of policy.classes) {
        const tr = policyBody.insertRow();
        appendCell(tr, row.consumer_type);
        appendCell(tr, row.priority_rank);
        appendCell(tr, row.max_cylinders);
        appendCell(tr, row.crisis_max);
      }
      if (!policy.classes.length) emptyRow('policy-body', 4, 'No allocation policies returned.');
      state.ready = true;
      message(canWrite() ? 'Agency records loaded.' : 'Agency records loaded. Your account is read-only.');
      return true;
    } catch (error) {
      if (version !== state.version || state.selected !== id) return;
      element('crisis-status').textContent = 'Crisis status unavailable.';
      message(error.message, 'error');
      return false;
    } finally {
      if (version === state.version) controls();
      await history;
    }
  }

  function showAllocation(data) {
    element('allocation-result').hidden = false;
    element('allocation-result-message').textContent = data.message ?? 'Allocation response received.';
    const fields = [
      ['Fully allocated bookings', 'bookings_allocated'],
      ['Partially reserved bookings', 'bookings_partially_reserved'],
      ['Skipped bookings', 'bookings_skipped'],
      ['Cylinders reserved in this run', 'allocated_qty'],
      ['Stock before', 'stock_before'],
      ['Stock remaining', 'stock_remaining'],
    ];
    const summaryBody = element('allocation-result-summary');
    summaryBody.replaceChildren();
    for (const [label, key] of fields) {
      const tr = summaryBody.insertRow();
      const th = document.createElement('th');
      th.textContent = label;
      const td = document.createElement('td');
      td.textContent = data[key] ?? 'Not returned';
      tr.append(th, td);
    }
    const decisionsBody = element('allocation-decisions');
    decisionsBody.replaceChildren();
    if (!Array.isArray(data.decisions) || !data.decisions.length) {
      emptyRow('allocation-decisions', 5, 'No reservation decisions returned.');
      return;
    }
    for (const row of data.decisions) {
      const tr = decisionsBody.insertRow();
      appendCell(tr, `#${row.booking_id}`);
      appendCell(tr, row.consumer_name);
      appendCell(tr, row.allocated_qty);
      appendCell(tr, row.requested_qty);
      appendCell(tr, row.reason);
    }
  }

  async function mutate(kind) {
    if (state.busy) return;
    let submitted = false;
    try {
      const { id, name } = selectedAgency();
      if (!canWrite() || !state.ready) throw new Error('Writable agency records must be loaded before making changes.');
      let body = {};
      let path;
      let confirmation;
      if (kind === 'run') {
        path = `/allocation/run/${id}`;
        confirmation = `Run allocation and reserve available stock at ${name} (#${id})?`;
      } else if (kind === 'activate') {
        if (state.crisisActive !== false) throw new Error('Refresh the agency crisis status first.');
        const raw = element('crisis-threshold').value.trim();
        const threshold = Number(raw);
        if (!/^\d+$/.test(raw) || !Number.isSafeInteger(threshold) || threshold > 1000000000) throw new Error('Enter a threshold between 0 and 1,000,000,000 cylinders.');
        const reason = element('crisis-reason').value.trim();
        if (reason.length < 5 || reason.length > 2000) throw new Error('Enter an activation reason of 5 to 2,000 characters.');
        body = { threshold_cylinders: threshold, notes: reason };
        path = `/allocation/crisis/${id}/activate`;
        confirmation = `Activate crisis mode at ${name} (#${id}) with threshold ${threshold}?`;
      } else if (kind === 'resolve') {
        if (state.crisisActive !== true) throw new Error('No active crisis is loaded for this agency.');
        path = `/allocation/crisis/${id}/resolve`;
        confirmation = `Resolve crisis mode at ${name} (#${id})?`;
      } else throw new Error('Unknown allocation action.');
      if (!window.confirm(confirmation)) return;
      state.busy = true;
      submitted = true;
      controls();
      message('Submitting agency operation...');
      const data = await api.post(path, body);
      if (agencyId(data.agency_id) !== id) throw new Error('The operation returned an unexpected agency. Refresh before continuing.');
      if (kind === 'run') showAllocation(data);
      state.historyPage = 1;
      const refreshed = await loadAgency();
      message(refreshed ? data.message ?? 'Agency operation completed.' :
        'The operation completed, but agency records could not be refreshed. Refresh before submitting another operation.',
        refreshed ? 'success' : 'error');
    } catch (error) {
      if (submitted) { state.ready = false; state.crisisActive = null; }
      message(error.message, 'error');
    } finally {
      state.busy = false;
      controls();
    }
  }

  async function init() {
    if (!requireAuth()) return;
    renderSidebar('allocation');
    element('agency-select').addEventListener('change', async () => {
      state.version++;
      state.selected = null;
      resetAgency();
      if (!element('agency-select').value) { message('Select an agency to load its operational records.'); return; }
      try {
        const id = agencyId(element('agency-select').value);
        if (!state.agencies.has(id)) throw new Error('Select an authorized agency.');
        state.selected = id;
        await loadAgency();
      } catch (error) { state.selected = null; resetAgency(); message(error.message, 'error'); }
    });
    element('refresh-agency').addEventListener('click', () => loadAgency().catch(error => message(error.message, 'error')));
    element('refresh-history').addEventListener('click', () => loadHistory().catch(error => message(error.message, 'error')));
    element('run-allocation').addEventListener('click', () => mutate('run'));
    element('activate-crisis').addEventListener('click', () => mutate('activate'));
    element('resolve-crisis').addEventListener('click', () => mutate('resolve'));
    element('history-previous').addEventListener('click', () => { if (state.historyPage > 1) { state.historyPage--; loadHistory(); } });
    element('history-next').addEventListener('click', () => { if (state.historyPage * PAGE_SIZE < state.historyTotal) { state.historyPage++; loadHistory(); } });
    try {
      state.user = await api.get('/auth/me');
      if (!['superadmin', 'agency_admin', 'viewer'].includes(state.user.role)) throw new Error('Administrator access is required.');
      element('account-scope').textContent = state.user.role === 'superadmin' ? 'Global administrator' : `Agency-scoped ${state.user.role === 'viewer' ? 'read-only account' : 'administrator'}`;
      await loadAgencies();
    } catch (error) {
      state.agencies.clear();
      state.selected = null;
      resetAgency();
      element('account-scope').textContent = 'Agency access unavailable';
      message(error.message, 'error');
    }
  }

  init();
})();
