(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const modes = {
    consumer: { description: 'Manage your refill requests and delivery approvals.', label: 'Phone number or email', endpoint: '/auth/consumer/login', token: 'lpg_consumer_token', profile: 'lpg_consumer', destination: '/consumer-portal', button: 'Sign in as consumer' },
    admin: { description: 'Manage agency inventory, allocations and delivery operations.', label: 'Username', endpoint: '/auth/login', token: 'lpg_token', profile: 'lpg_user', destination: '/dashboard', button: 'Sign in as agency / admin' },
    agent: { description: 'Review assignments and complete verified cylinder handovers.', label: 'Phone number', endpoint: '/auth/agent/login', token: 'lpg_agent_token', profile: 'lpg_agent', destination: '/delivery-portal', button: 'Sign in as delivery agent' },
  };
  const roleTabs = [...document.querySelectorAll('[data-role]')];
  let role = 'consumer';
  let busy = false;

  function message(text, error = false) {
    $('login-status').textContent = text;
    $('login-status').className = 'status' + (error ? ' error' : '');
    if (error) $('login-status').focus();
  }

  function updatePasswordToggle() {
    const shown = $('login-password').type === 'text';
    const label = shown ? 'Hide password' : 'Show password';
    $('password-toggle').setAttribute('aria-label', label);
    $('password-toggle').title = label;
    $('password-toggle').setAttribute('aria-pressed', String(shown));
    $('password-toggle').querySelector('i').className = 'ti ti-' + (shown ? 'eye-off' : 'eye');
  }

  function changeRole(next, focus = false) {
    if (busy || !modes[next]) return;
    role = next;
    const mode = modes[role];
    roleTabs.forEach(tab => {
      const active = tab.dataset.role === role;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    $('login-panel').setAttribute('aria-labelledby', 'role-' + role);
    $('login-description').textContent = mode.description;
    $('account-label').textContent = mode.label;
    $('account-icon').className = 'ti ti-' + (role === 'agent' ? 'phone' : role === 'admin' ? 'user-shield' : 'user');
    $('login-account').value = '';
    $('login-account').maxLength = role === 'agent' ? 10 : 100;
    $('login-account').inputMode = role === 'agent' ? 'numeric' : 'text';
    $('login-password').value = '';
    $('login-password').type = 'password';
    updatePasswordToggle();
    $('login-submit').querySelector('span').textContent = mode.button;
    $('forgot-link').hidden = role === 'agent';
    $('forgot-link').href = '/reset-password?kind=' + role;
    $('agent-recovery-note').hidden = role !== 'agent';
    $('admin-note').hidden = role !== 'admin';
    $('register-prompt').hidden = role === 'admin';
    $('register-link').href = role === 'agent' ? '/register?role=agent' : '/register';
    $('register-link').textContent = role === 'agent' ? 'Register as a delivery agent' : 'Create a consumer account';
    message('');
    const url = new URL(location.href);
    url.searchParams.set('role', role);
    history.replaceState(null, '', url);
    if (focus) $('role-' + role).focus();
  }

  roleTabs.forEach((tab, index) => {
    tab.addEventListener('click', () => changeRole(tab.dataset.role));
    tab.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? 2 : (index + (event.key === 'ArrowRight' ? 1 : -1) + 3) % 3;
      changeRole(roleTabs[next].dataset.role, true);
    });
  });

  $('password-toggle').addEventListener('click', () => {
    $('login-password').type = $('login-password').type === 'password' ? 'text' : 'password';
    updatePasswordToggle();
  });

  function errorText(data, status) {
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map(item => item && typeof item.msg === 'string' ? item.msg : 'Invalid field value.').join(' ');
    if (typeof data.message === 'string') return data.message;
    return status === 429 ? 'Too many attempts. Wait before trying again.' : status >= 500 ? 'The sign-in service is unavailable. Try again later.' : 'Sign-in failed. Check your account details.';
  }

  function profile(data) {
    if (role === 'admin') return { full_name: data.full_name, role: data.role, admin_id: data.admin_id };
    return { name: data.full_name, full_name: data.full_name, phone: data.phone, agency_id: data.agency_id, ...(role === 'consumer' ? { consumer_id: data.consumer_id, consumer_type: data.consumer_type, address: data.address } : { agent_id: data.agent_id }) };
  }

  $('login-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const account = $('login-account').value.trim();
    const password = $('login-password').value;
    if (!account || !password) { message('Enter your account details and password.', true); return; }
    if (role === 'agent' && !/^\d{10}$/.test(account)) { message('Enter the registered 10-digit phone number.', true); return; }
    if (role === 'consumer' && !/^\d{10}$/.test(account) && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(account)) { message('Enter your registered 10-digit phone number or email address.', true); return; }
    if (new TextEncoder().encode(password).length > 72) { message('The password exceeds the supported 72-byte limit.', true); return; }
    const mode = modes[role];
    busy = true;
    let signedIn = false;
    $('login-submit').disabled = true;
    $('login-form').setAttribute('aria-busy', 'true');
    roleTabs.forEach(tab => { tab.disabled = true; });
    $('login-submit').querySelector('span').textContent = 'Signing in...';
    message('');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const body = role === 'admin' ? new URLSearchParams({ username: account, password }) : JSON.stringify({ phone: account, password });
      const response = await fetch(mode.endpoint, { method: 'POST', headers: { 'Content-Type': role === 'admin' ? 'application/x-www-form-urlencoded' : 'application/json' }, body, signal: controller.signal });
      let data = {};
      try { data = await response.json(); } catch (_) { /* Report malformed responses without interpreting HTML. */ }
      if (!data || typeof data !== 'object' || Array.isArray(data)) data = {};
      if (!response.ok) throw new Error(errorText(data, response.status));
      const key = role === 'admin' ? 'admin_id' : role === 'consumer' ? 'consumer_id' : 'agent_id';
      if (typeof data.access_token !== 'string' || !data.access_token || !Number.isInteger(Number(data[key])) || Number(data[key]) < 1) throw new Error('The server returned an incomplete sign-in response. Please try again.');
      try {
        localStorage.setItem(mode.profile, JSON.stringify(profile(data)));
        localStorage.setItem(mode.token, data.access_token);
      } catch (_) {
        throw new Error('Browser storage is unavailable. Allow site storage before signing in.');
      }
      signedIn = true;
      $('login-password').value = '';
      message('Signed in. Opening your portal...');
      window.location.assign(mode.destination);
    } catch (error) {
      message(error.name === 'AbortError' ? 'The sign-in request timed out. Please try again.' : error instanceof TypeError ? 'Unable to connect. Check your connection and try again.' : error.message, true);
    } finally {
      clearTimeout(timeout);
      busy = false;
      $('login-submit').disabled = signedIn;
      $('login-form').setAttribute('aria-busy', 'false');
      roleTabs.forEach(tab => { tab.disabled = false; });
      $('login-submit').querySelector('span').textContent = signedIn ? 'Opening portal...' : mode.button;
    }
  });

  const requested = new URLSearchParams(location.search).get('role') || location.hash.slice(1);
  changeRole(modes[requested] ? requested : 'consumer');
})();
