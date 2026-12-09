(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  let kind = params.get('kind') === 'admin' ? 'admin' : 'consumer';
  let busy = false;
  const suppliedToken = params.get('token') || '';
  if (params.has('token')) {
    const url = new URL(location.href);
    url.searchParams.delete('token');
    history.replaceState(null, '', url);
  }

  function message(text, error = false) {
    $('reset-status').textContent = text;
    $('reset-status').className = 'status' + (error ? ' error' : '');
    if (error) $('reset-status').focus();
  }

  function updateKind() {
    kind = $('reset-kind').value === 'admin' ? 'admin' : 'consumer';
    $('reset-account-label').textContent = kind === 'admin' ? 'Administrator username' : 'Registered email address';
    $('reset-account').type = kind === 'admin' ? 'text' : 'email';
    $('reset-account').autocomplete = kind === 'admin' ? 'username' : 'email';
    $('reset-account-hint').textContent = kind === 'admin' ? 'The token is sent to the email address registered for this username.' : 'Use the email address linked to your consumer account.';
    ['header-signin', 'footer-signin', 'success-signin'].forEach(id => { $(id).href = '/login?role=' + kind; });
    const url = new URL(location.href);
    url.searchParams.set('kind', kind);
    history.replaceState(null, '', url);
  }

  $('reset-kind').value = kind;
  updateKind();
  $('reset-kind').addEventListener('change', () => {
    if (!busy) {
      $('reset-account').value = '';
      message('');
      updateKind();
    }
  });

  function setTab(tab, focus = false) {
    if (busy) return;
    ['request', 'confirm'].forEach(item => {
      const active = item === tab;
      $('tab-' + item).setAttribute('aria-selected', String(active));
      $('tab-' + item).tabIndex = active ? 0 : -1;
      $(item + '-panel').hidden = !active;
    });
    message('');
    if (focus) $('tab-' + tab).focus();
  }

  ['request', 'confirm'].forEach((tab, index) => {
    $('tab-' + tab).addEventListener('click', () => setTab(tab));
    $('tab-' + tab).addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      setTab(event.key === 'Home' ? 'request' : event.key === 'End' ? 'confirm' : index === 0 ? 'confirm' : 'request', true);
    });
  });

  function errorText(data, status) {
    if (typeof data.detail === 'string') return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map(item => item && typeof item.msg === 'string' ? item.msg : 'Invalid field value.').join(' ');
    if (typeof data.message === 'string') return data.message;
    return status === 429 ? 'Too many recovery attempts. Please wait before trying again.' : status === 503 ? 'Email password recovery is unavailable. Contact your administrator.' : status >= 500 ? 'The recovery service is unavailable. Try again later.' : 'Recovery could not be completed. Check the entered details.';
  }

  async function submit(endpoint, payload, button, label) {
    busy = true;
    button.disabled = true;
    button.querySelector('span').textContent = 'Please wait...';
    ['tab-request', 'tab-confirm', 'reset-kind'].forEach(id => { $(id).disabled = true; });
    message('');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch('/auth/password-reset/' + endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload), signal: controller.signal });
      let data = {};
      try { data = await response.json(); } catch (_) { /* Never insert server response HTML into the document. */ }
      if (!data || typeof data !== 'object' || Array.isArray(data)) data = {};
      if (!response.ok) throw new Error(errorText(data, response.status));
      if (typeof data.message !== 'string' || !data.message) throw new Error('The server returned an incomplete recovery response. Please try again.');
      return data;
    } finally {
      clearTimeout(timeout);
      busy = false;
      button.disabled = false;
      button.querySelector('span').textContent = label;
      ['tab-request', 'tab-confirm', 'reset-kind'].forEach(id => { $(id).disabled = false; });
    }
  }

  function fail(error) {
    message(error.name === 'AbortError' ? 'The recovery request timed out. Please try again.' : error instanceof TypeError ? 'Unable to connect. Check your connection and try again.' : error.message, true);
  }

  $('request-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const account = $('reset-account').value.trim();
    if (!account) { message('Enter the account to recover.', true); return; }
    try {
      const data = await submit('request', { kind, account }, $('request-submit'), 'Request reset token');
      message(data.message);
      $('reset-status').focus();
    } catch (error) { fail(error); }
  });

  $('reset-password-toggle').addEventListener('click', () => {
    const shown = $('reset-password').type === 'password';
    $('reset-password').type = shown ? 'text' : 'password';
    $('reset-password-toggle').setAttribute('aria-pressed', String(shown));
    $('reset-password-toggle').setAttribute('aria-label', shown ? 'Hide new password' : 'Show new password');
    $('reset-password-toggle').title = shown ? 'Hide new password' : 'Show new password';
    $('reset-password-toggle').querySelector('i').className = 'ti ti-' + (shown ? 'eye-off' : 'eye');
  });

  $('confirm-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const token = $('reset-token').value.trim();
    const password = $('reset-password').value;
    if (token.length < 32 || token.length > 200) { message('Enter the complete reset token from your recovery email.', true); return; }
    if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) || !/\d/.test(password) || !/[!@#$%^&*(),.?":{}|<>]/.test(password)) {
      message('Use at least 8 characters with uppercase and lowercase letters, a number, and a symbol such as ! or @.', true);
      return;
    }
    if (new TextEncoder().encode(password).length > 72) { message('The new password exceeds the supported 72-byte limit. Use fewer characters.', true); return; }
    if (password !== $('reset-confirmation').value) { message('The passwords do not match.', true); $('reset-confirmation').focus(); return; }
    try {
      await submit('confirm', { token, password }, $('confirm-submit'), 'Change password');
      $('reset-token').value = '';
      $('reset-password').value = '';
      $('reset-confirmation').value = '';
      $('recovery-workflow').hidden = true;
      $('reset-success').hidden = false;
      message('');
      $('reset-success').tabIndex = -1;
      $('reset-success').focus();
    } catch (error) { fail(error); }
  });

  if (params.get('kind') === 'agent') {
    $('recovery-workflow').hidden = true;
    $('agent-note').hidden = false;
    ['header-signin', 'footer-signin'].forEach(id => { $(id).href = '/login?role=agent'; });
  } else if (suppliedToken) {
    $('reset-token').value = suppliedToken;
    setTab('confirm');
  }
})();
