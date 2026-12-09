(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const agent = new URLSearchParams(location.search).get('role') === 'agent';
  let busy = false;
  let loadingAgencies = false;
  let agenciesReady = false;
  const buttonLabel = agent ? 'Submit agent application' : 'Create consumer account';
  const role = agent ? 'agent' : 'consumer';

  if (agent) {
    document.title = 'Agent Application | LPG Distribution';
    $('register-kicker').textContent = 'DELIVERY AGENT APPLICATION';
    $('register-title').textContent = 'Join your delivery agency.';
    $('register-description').textContent = 'Submit your details for review by your selected agency.';
    ['email-field', 'type-field', 'address-field'].forEach(id => { $(id).hidden = true; });
    ['r-email', 'r-type', 'r-address'].forEach(id => { $(id).required = false; $(id).disabled = true; });
    $('approval-note').hidden = false;
    $('register-submit').querySelector('span').textContent = buttonLabel;
    $('login-link').href = '/login?role=agent';
    $('role-switch').replaceChildren(document.createTextNode('Booking for your household? '));
    const link = document.createElement('a');
    link.href = '/register';
    link.textContent = 'Create a consumer account';
    $('role-switch').append(link);
  }

  function message(text, error = false) {
    $('register-status').textContent = text;
    $('register-status').className = 'status' + (error ? ' error' : '');
    if (error) $('register-status').focus();
  }

  function errorText(data, status) {
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map(item => item && typeof item.msg === 'string' ? item.msg : 'Invalid field value.').join(' ');
    if (typeof data.message === 'string') return data.message;
    return status === 429 ? 'Too many attempts. Try again later.' : status >= 500 ? 'Registration is currently unavailable. Try again later.' : 'Registration could not be completed. Check your details.';
  }

  async function request(url, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, { ...options, signal: controller.signal });
      let data = {};
      try { data = await response.json(); } catch (_) { /* Invalid response bodies never become page markup. */ }
      if (!data || typeof data !== 'object' || Array.isArray(data)) data = {};
      if (!response.ok) throw new Error(errorText(data, response.status));
      return data;
    } finally {
      clearTimeout(timeout);
    }
  }

  function connectionError(error) {
    return error.name === 'AbortError' ? 'The request timed out. Please try again.' : error instanceof TypeError ? 'Unable to connect. Check your connection and try again.' : error.message;
  }

  async function loadAgencies() {
    if (loadingAgencies || busy) return;
    loadingAgencies = true;
    agenciesReady = false;
    $('agency-select').disabled = true;
    $('register-submit').disabled = true;
    $('agency-retry').hidden = true;
    $('agency-select').replaceChildren(new Option('Loading active agencies...', ''));
    $('agency-status').textContent = 'Loading the agency directory.';
    try {
      const agencies = new Map();
      let page = 1;
      let total = 1;
      do {
        const data = await request('/agencies/?page_size=100&page=' + page);
        if (!Array.isArray(data.results) || !Number.isFinite(Number(data.total))) throw new Error('The agency directory returned an invalid response. Please try again.');
        total = Math.max(0, Number(data.total));
        data.results.forEach(item => {
          if (Number.isInteger(Number(item.agency_id)) && Number(item.agency_id) > 0 && typeof item.agency_name === 'string' && item.is_active !== false && item.is_active !== 0) {
            agencies.set(Number(item.agency_id), item);
          }
        });
        if (!data.results.length) break;
        page += 1;
      } while ((page - 1) * 100 < total);
      $('agency-select').replaceChildren(new Option('Select your agency', ''));
      agencies.forEach(item => $('agency-select').append(new Option(item.agency_name + (item.region ? ' / ' + item.region : ''), String(item.agency_id))));
      agenciesReady = agencies.size > 0;
      $('agency-select').disabled = !agenciesReady;
      $('agency-status').textContent = agenciesReady ? 'Only active agencies are available for registration.' : 'No active agencies are accepting registration. Contact your agency.';
      $('agency-retry').hidden = agenciesReady;
    } catch (error) {
      $('agency-select').replaceChildren(new Option('Agency directory unavailable', ''));
      $('agency-status').textContent = connectionError(error);
      $('agency-retry').hidden = false;
    } finally {
      loadingAgencies = false;
      $('register-submit').disabled = !agenciesReady;
    }
  }

  $('agency-retry').addEventListener('click', loadAgencies);
  document.querySelectorAll('[data-toggle]').forEach(button => button.addEventListener('click', () => {
    const input = $(button.dataset.toggle);
    input.type = input.type === 'password' ? 'text' : 'password';
    const shown = input.type === 'text';
    button.setAttribute('aria-label', shown ? 'Hide password' : 'Show password');
    button.title = shown ? 'Hide password' : 'Show password';
    button.setAttribute('aria-pressed', String(shown));
    button.querySelector('i').className = 'ti ti-' + (shown ? 'eye-off' : 'eye');
  }));

  function passwordError(password) {
    if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/\d/.test(password) || !/[!@#$%^&*(),.?":{}|<>]/.test(password)) {
      return 'Use at least 8 characters with uppercase and lowercase letters, a number, and a symbol such as ! or @.';
    }
    return new TextEncoder().encode(password).length > 72 ? 'The password must fit within the supported 72-byte limit. Use fewer characters.' : '';
  }

  $('register-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !agenciesReady) return;
    const name = $('r-name').value.trim();
    const phone = $('r-phone').value.trim();
    const password = $('r-password').value;
    const agencyId = Number($('agency-select').value);
    if (name.length < 2 || !/^\d{10}$/.test(phone) || !Number.isInteger(agencyId) || agencyId < 1) {
      message('Enter your name, a 10-digit phone number and an active agency.', true);
      return;
    }
    const invalid = passwordError(password);
    if (invalid) { message(invalid, true); return; }
    if (password !== $('r-confirm').value) { message('The passwords do not match.', true); $('r-confirm').focus(); return; }
    const payload = { full_name: name, phone, agency_id: agencyId, password };
    if (!agent) {
      payload.email = $('r-email').value.trim();
      payload.address = $('r-address').value.trim();
      payload.consumer_type = $('r-type').value;
      if (payload.address.length < 5) { message('Enter your complete service address.', true); return; }
    }
    busy = true;
    $('register-submit').disabled = true;
    $('register-form').setAttribute('aria-busy', 'true');
    $('register-submit').querySelector('span').textContent = 'Submitting...';
    message('');
    try {
      const data = await request('/auth/' + role + '/register', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      const id = data[agent ? 'agent_id' : 'consumer_id'];
      if (!Number.isInteger(Number(id)) || Number(id) < 1) throw new Error('The server response did not confirm account creation. Contact your agency before trying again.');
      $('register-form').hidden = true;
      $('register-success').hidden = false;
      $('role-switch').hidden = true;
      $('r-password').value = '';
      $('r-confirm').value = '';
      if (agent && data.approval_status !== 'approved') {
        $('success-title').textContent = 'Application submitted.';
        $('success-description').textContent = 'Your agency must review and approve your account before you can sign in to delivery assignments. Contact your agency for the review status.';
        $('success-link').href = '/login?role=agent';
        $('success-link').firstChild.textContent = 'Return to agent sign in ';
      } else {
        $('success-title').textContent = 'Account created.';
        $('success-description').textContent = agent ? 'Your approved agent account is ready. Sign in to continue.' : 'Your consumer account has been created. Agency verification may be required before refill requests can be fulfilled.';
        $('success-link').href = '/login?role=' + role;
      }
      $('register-success').tabIndex = -1;
      $('register-success').focus();
    } catch (error) {
      message(connectionError(error), true);
    } finally {
      busy = false;
      $('register-submit').disabled = !agenciesReady;
      $('register-form').setAttribute('aria-busy', 'false');
      $('register-submit').querySelector('span').textContent = buttonLabel;
    }
  });

  loadAgencies();
})();
