(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  const activeStates = new Set(['assigned', 'agent_accepted', 'consumer_approved', 'out_for_delivery']);
  let me = null, jobs = [], view = 'queue', action = null, conversation = null, toastTimer;
  let scannerStream = null, scannerTimer = null, streamStop = null, streamDebounce = null;

  function token() { return localStorage.getItem('lpg_agent_token'); }
  function logout() { localStorage.removeItem('lpg_agent_token'); localStorage.removeItem('lpg_agent'); location.href = '/?role=agent'; }

  async function api(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { Authorization: 'Bearer ' + token(), 'Content-Type': 'application/json', ...options.headers },
      cache: 'no-store',
    });
    if (response.status === 401) { logout(); throw Error('Please sign in again.'); }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'The request could not be completed. Check the fields and try again.');
    return data;
  }

  function toast(message, error = false) {
    $('toast').textContent = message;
    $('toast').className = error ? 'error' : '';
    $('toast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $('toast').hidden = true; }, 5000);
  }

  function displayError(error) { $('error').textContent = error.message; $('error').hidden = false; }
  function clearError() { $('error').hidden = true; }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function iconButton(label, icon, handler, cls = '') {
    const button = el('button', cls);
    button.type = 'button';
    const i = el('i', 'ti ti-' + icon);
    i.setAttribute('aria-hidden', 'true');
    button.append(i, document.createTextNode(label));
    button.addEventListener('click', handler);
    return button;
  }

  function empty(container, message) {
    container.replaceChildren();
    const node = el('div', 'empty');
    node.append(el('i', 'ti ti-inbox'), document.createTextNode(message));
    container.append(node);
  }

  function date(value) {
    return value ? new Date(value + (typeof value === 'string' && !/[Z+]\d*$/.test(value) ? 'Z' : '')).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'Not recorded';
  }

  function stopScanner() {
    clearInterval(scannerTimer);
    scannerTimer = null;
    if (scannerStream) {
      for (const track of scannerStream.getTracks()) track.stop();
      scannerStream = null;
    }
    const video = $('qr-video');
    if (video) video.srcObject = null;
    if ($('qr-scanner')) $('qr-scanner').hidden = true;
  }

  async function startScanner() {
    if (!('BarcodeDetector' in window) || !navigator.mediaDevices?.getUserMedia) {
      toast('Camera QR scan is unavailable in this browser. Paste the token manually.', true);
      return;
    }
    stopScanner();
    try {
      const detector = new window.BarcodeDetector({ formats: ['qr_code'] });
      scannerStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      $('qr-video').srcObject = scannerStream;
      $('qr-scanner').hidden = false;
      scannerTimer = setInterval(async () => {
        if (!scannerStream || $('qr-video').readyState < 2) return;
        try {
          const codes = await detector.detect($('qr-video'));
          if (codes.length && codes[0].rawValue) {
            let val = codes[0].rawValue.trim();
            if (val.startsWith('{')) {
              try {
                const parsed = JSON.parse(val);
                if (parsed.token) val = parsed.token;
              } catch (_) { /* use raw text if invalid JSON */ }
            }
            $('method').value = 'qr';
            $('code').inputMode = 'text';
            $('code').value = val;
            stopScanner();
            toast('QR code captured.');
          }
        } catch (_) { /* keep scanning */ }
      }, 350);
    } catch (err) {
      stopScanner();
      toast('Camera permission denied or unavailable.', true);
    }
  }

  function startEventStream() {
    if (streamStop) return;
    let stopped = false;
    let controller = null;
    let retryMs = 3000;
    let timer = null;

    async function listen() {
      if (stopped || !token()) return;
      controller = new AbortController();
      try {
        const res = await fetch('/events/stream', {
          headers: { Authorization: 'Bearer ' + token(), Accept: 'text/event-stream' },
          cache: 'no-store',
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          if ([401, 403, 404].includes(res.status)) return;
          throw new Error('stream error');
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
              clearTimeout(streamDebounce);
              streamDebounce = setTimeout(() => { refresh().catch(() => {}); }, 450);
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
    streamStop = () => {
      stopped = true;
      clearTimeout(timer);
      if (controller) controller.abort();
    };
  }

  async function init() {
    if (!token()) { logout(); return; }
    try {
      me = await api('/auth/agent/me');
      $('identity').textContent = me.full_name + ' / Agency ' + me.agency_id;
      $('documents-open').hidden = false;
      const approved = me.approval_status === 'approved' && me.is_active;
      $('pending').hidden = approved;
      ['summary', 'navigation', 'workspace', 'availability-wrap'].forEach(id => { $(id).hidden = !approved; });
      if (!approved) {
        $('account-status').textContent = (me.approval_status || 'pending').replaceAll('_', ' ');
        $('account-title').textContent = me.approval_status === 'suspended' ? 'Account suspended' : me.approval_status === 'rejected' ? 'Application not approved' : 'Agency review in progress';
        $('account-message').textContent = 'Your account cannot access delivery assignments until your agency approves it. Contact your agency for verification or review.';
        $('review-reason').textContent = me.review_reason || '';
        return;
      }
      $('availability').checked = Boolean(me.availability);
      await refresh();
      startEventStream();
    } catch (error) {
      displayError(error);
    }
  }

  async function refresh() {
    clearError();
    $('refresh').disabled = true;
    try {
      jobs = await api('/agent/bookings');
      const current = jobs.filter(job => job.assignment_id === job.current_assignment_id);
      $('count-active').textContent = current.filter(j => activeStates.has(j.state)).length;
      $('count-approval').textContent = current.filter(j => j.state === 'agent_accepted').length;
      $('count-out').textContent = current.filter(j => j.state === 'out_for_delivery').length;
      const today = new Date().toLocaleDateString('en-CA');
      $('count-done').textContent = jobs.filter(j => j.state === 'delivered' && j.delivered_at && new Date(j.delivered_at + 'Z').toLocaleDateString('en-CA') === today).length;
      await renderView();
      await updateUnread();
    } catch (error) {
      displayError(error);
    } finally {
      $('refresh').disabled = false;
    }
  }

  function renderJobs(container, list, pool = false) {
    container.replaceChildren();
    const query = $('search').value.toLowerCase();
    const state = $('filter').value;
    list = list.filter(j => (!state || j.state === state) && (!query || String(j.booking_id).includes(query) || (j.consumer_name || '').toLowerCase().includes(query)));
    if (!list.length) {
      empty(container, pool ? 'No deliveries are currently available in your agency.' : 'No matching deliveries.');
      return;
    }
    for (const job of list) {
      const card = el('article', 'job');
      const top = el('div', 'job-top');
      const title = el('div');
      title.append(el('div', 'ref', 'Booking #' + job.booking_id), el('div', 'stamp', pool ? date(job.booking_date) : 'Assigned ' + date(job.assigned_at)));
      top.append(title, el('span', 'badge ' + (job.state || ''), pool ? 'Unassigned' : job.state.replaceAll('_', ' ')));
      card.append(top);
      const grid = el('div', 'job-grid');
      const details = el('div', 'details');
      if (job.consumer_name) details.append(el('p', '', job.consumer_name));
      details.append(el('p', 'subtle', job.cylinders_requested + ' cylinder' + (job.cylinders_requested === 1 ? '' : 's') + ' / ' + (job.agency_name || 'Agency ' + job.agency_id)));
      if (job.consumer_address) details.append(el('p', '', job.consumer_address));
      if (job.consumer_phone) {
        const p = el('p');
        const a = el('a', '', job.consumer_phone);
        a.href = 'tel:' + job.consumer_phone.replace(/[^+0-9]/g, '');
        p.append(a);
        details.append(p);
      }
      if (job.delivery_instructions && ['consumer_approved', 'out_for_delivery'].includes(job.state)) details.append(el('p', 'subtle', job.delivery_instructions));
      if (job.state === 'agent_accepted') details.append(el('p', 'subtle', 'Awaiting consumer approval until ' + date(job.approval_deadline)));
      if (job.state === 'delivered') details.append(el('p', 'subtle', `Empty cylinders returned: ${Number(job.empty_returned || 0)}`));
      if (job.reason) details.append(el('p', 'reason subtle', job.reason));
      if (job.state === 'failed') details.append(el('p', 'subtle', 'Agency must confirm returned cylinders before reassignment.'));

      const actions = el('div', 'actions');
      if (pool) {
        actions.append(iconButton('Claim delivery', 'hand-click', () => openAction(job, 'claim'), 'primary'));
      } else if (job.assignment_id === job.current_assignment_id) {
        if (job.state === 'assigned') {
          actions.append(
            iconButton('Accept', 'check', () => openAction(job, 'agent_accepted'), 'primary'),
            iconButton('Reject', 'x', () => openAction(job, 'agent_rejected'), 'danger')
          );
        }
        if (job.state === 'consumer_approved') {
          actions.append(iconButton('Begin delivery', 'truck', () => openAction(job, 'out_for_delivery'), 'primary'));
        }
        if (job.state === 'out_for_delivery') {
          actions.append(
            iconButton('Verify receipt', 'shield-check', () => openAction(job, 'complete'), 'primary'),
            iconButton('Report failure', 'alert-triangle', () => openAction(job, 'failed'), 'danger')
          );
        }
        if (job.state === 'delivered' && Number(job.empty_returned || 0) === 0) {
          actions.append(iconButton('Record empty return', 'recycle', () => openAction(job, 'empty-return')));
        }
        if (['assigned', 'agent_accepted', 'consumer_approved'].includes(job.state)) {
          actions.append(iconButton('Reassign', 'arrows-exchange', () => openAction(job, 'reassignment_required')));
        }
        if (job.state === 'agent_accepted' && job.approval_deadline && new Date(job.approval_deadline + 'Z') < new Date()) {
          actions.append(iconButton('Expire approval', 'clock-x', () => openAction(job, 'expire-approval')));
        }
        if (['consumer_approved', 'out_for_delivery'].includes(job.state)) {
          actions.append(iconButton('Message', 'message', () => openConversation('booking', job.booking_id)));
        }
      }
      grid.append(details, actions);
      card.append(grid);
      container.append(card);
    }
  }

  async function renderView() {
    for (const id of ['queue', 'pool', 'history', 'notifications', 'support']) $(id).hidden = id !== view;
    $('view-title').textContent = { queue: 'My Assignments', pool: 'Agency Pool', history: 'Delivery History', notifications: 'Inbox', support: 'Support Center' }[view];
    $('filter').hidden = view !== 'queue';
    $('search').hidden = !['queue', 'pool', 'history'].includes(view);
    if (view === 'queue') renderJobs($('queue'), jobs.filter(j => j.assignment_id === j.current_assignment_id && (activeStates.has(j.state) || j.state === 'failed')));
    if (view === 'history') renderJobs($('history'), jobs.filter(j => j.assignment_id !== j.current_assignment_id || (!activeStates.has(j.state) && j.state !== 'failed')));
    if (view === 'pool') renderJobs($('pool'), await api('/agent/bookings/available'), true);
    if (view === 'notifications') await loadNotifications();
    if (view === 'support') await loadTickets();
  }

  function openAction(job, target) {
    stopScanner();
    action = { job, target };
    $('reason').value = '';
    $('code').value = '';
    $('method').value = 'otp';
    $('empty-returned').value = String(Math.min(10, Number(job.cylinders_requested || 0)));
    $('return-qty').value = String(Math.max(1, Math.min(10, Number(job.cylinders_requested || 1))));

    const required = ['agent_rejected', 'reassignment_required', 'failed'].includes(target);
    $('reason-field').hidden = !required;
    $('reason').required = required;
    $('verification-fields').hidden = target !== 'complete';
    $('empty-return-fields').hidden = target !== 'empty-return';
    $('code').required = target === 'complete';
    $('code').inputMode = 'numeric';
    $('scan-qr').hidden = target !== 'complete' || !('BarcodeDetector' in window);
    $('action-title').textContent = {
      claim: 'Claim Delivery',
      agent_accepted: 'Accept Assignment',
      agent_rejected: 'Reject Assignment',
      reassignment_required: 'Request Reassignment',
      out_for_delivery: 'Begin Delivery',
      failed: 'Report Failed Delivery',
      complete: 'Verify Delivery Receipt',
      'expire-approval': 'Expire Overdue Approval',
      'empty-return': 'Record Empty Cylinders',
    }[target];
    $('action-context').textContent = 'Booking #' + job.booking_id + (
      target === 'complete' ? ' / Confirm the household received the full cylinders and note collected empties.' :
        target === 'failed' ? ' / Stock remains dispatched until the agency confirms its return.' :
          target === 'empty-return' ? ' / Record empty cylinder shells returned to the agency after handover.' : ''
    );
    $('action-dialog').showModal();
    if (required) $('reason').focus();
    else if (target === 'complete') $('code').focus();
    else if (target === 'empty-return') $('return-qty').focus();
  }

  $('action-form').addEventListener('submit', async event => {
    event.preventDefault();
    const { job, target } = action;
    $('action-submit').disabled = true;
    try {
      if (target === 'complete') {
        let code = $('code').value.trim();
        if ($('method').value === 'qr' && code.startsWith('{')) {
          try { code = JSON.parse(code).token; } catch { throw Error('Invalid QR payload.'); }
        }
        await api('/agent/bookings/' + job.booking_id + '/complete', {
          method: 'POST',
          body: JSON.stringify({
            assignment_id: job.assignment_id,
            method: $('method').value,
            code,
            empty_returned: Number($('empty-returned').value || 0),
          }),
        });
      } else if (target === 'empty-return') {
        await api('/agent/bookings/' + job.booking_id + '/empty-return', {
          method: 'POST',
          body: JSON.stringify({ quantity: Number($('return-qty').value) }),
        });
      } else if (target === 'claim' || target === 'expire-approval') {
        await api('/agent/bookings/' + job.booking_id + '/' + target, { method: 'POST' });
      } else {
        await api('/agent/bookings/' + job.booking_id + '/status', {
          method: 'PATCH',
          body: JSON.stringify({ status: target, reason: $('reason').value.trim() || null }),
        });
      }
      stopScanner();
      $('action-dialog').close();
      toast('Delivery updated.');
      await refresh();
    } catch (error) {
      toast(error.message, true);
    } finally {
      $('action-submit').disabled = false;
    }
  });

  $('scan-qr').addEventListener('click', startScanner);
  $('stop-qr').addEventListener('click', stopScanner);
  $('action-dialog').addEventListener('close', stopScanner);
  $('method').addEventListener('change', () => {
    $('code').inputMode = $('method').value === 'otp' ? 'numeric' : 'text';
    $('code').value = '';
  });

  async function updateUnread() {
    const notifications = await api('/notifications');
    const unread = notifications.filter(n => !n.is_read).length;
    $('unread').textContent = unread ? '(' + unread + ')' : '';
  }

  async function loadNotifications() {
    const list = $('notifications'), data = await api('/notifications');
    list.replaceChildren();
    if (!data.length) { empty(list, 'No notifications yet.'); return; }
    for (const item of data) {
      const row = el('article', 'notification' + (!item.is_read ? ' unread' : '')), body = el('div');
      body.append(el('strong', '', item.title), el('p', '', item.message), el('div', 'stamp', date(item.created_at)));
      row.append(body);
      if (!item.is_read) {
        row.append(iconButton('Mark read', 'check', async () => {
          try {
            await api('/notifications/' + item.notification_id + '/read', { method: 'PATCH' });
            await loadNotifications();
            await updateUnread();
          } catch (error) { toast(error.message, true); }
        }));
      }
      list.append(row);
    }
  }

  async function loadTickets() {
    const list = $('tickets'), data = await api('/support/tickets');
    list.replaceChildren();
    if (!data.length) { empty(list, 'No support cases yet.'); return; }
    for (const ticket of data) {
      const item = el('article', 'job');
      const top = el('div', 'job-top');
      top.append(el('strong', '', ticket.ticket_number), el('span', 'badge', ticket.status.replaceAll('_', ' ')));
      item.append(top, el('h3', '', ticket.subject), el('p', 'subtle', ticket.description));
      item.append(iconButton('Open conversation', 'message', () => openConversation('ticket', ticket.ticket_id, ticket.subject)));
      list.append(item);
    }
  }

  $('support-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget, button = form.querySelector('button[type=submit]');
    button.disabled = true;
    try {
      const data = Object.fromEntries(new FormData(form));
      data.booking_id = data.booking_id ? Number(data.booking_id) : null;
      await api('/support/tickets', { method: 'POST', body: JSON.stringify(data) });
      form.reset();
      toast('Support case opened.');
      await loadTickets();
    } catch (error) {
      toast(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  function conversationPath() {
    return conversation.kind === 'booking' ? '/bookings/' + conversation.id + '/chat' : '/support/tickets/' + conversation.id + '/messages';
  }

  async function openConversation(kind, id, subject) {
    conversation = { kind, id };
    $('conversation-title').textContent = subject || 'Booking #' + id + ' Messages';
    $('message').value = '';
    $('conversation-dialog').showModal();
    await loadMessages();
  }

  async function loadMessages() {
    try {
      const data = await api(conversationPath());
      $('messages').replaceChildren();
      if (!data.length) empty($('messages'), 'No messages yet.');
      for (const message of data) {
        const item = el('div', 'message');
        item.append(el('strong', '', message.sender_name || message.sender_type), el('p', '', message.message), el('div', 'stamp', date(message.created_at)));
        $('messages').append(item);
      }
    } catch (error) {
      toast(error.message, true);
    }
  }

  $('message-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.currentTarget.querySelector('button');
    button.disabled = true;
    try {
      await api(conversationPath(), { method: 'POST', body: JSON.stringify({ message: $('message').value.trim() }) });
      $('message').value = '';
      await loadMessages();
    } catch (error) {
      toast(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  $('availability').addEventListener('change', async () => {
    const input = $('availability');
    input.disabled = true;
    try {
      await api('/agent/availability', { method: 'PATCH', body: JSON.stringify({ available: input.checked }) });
      toast(input.checked ? 'Available for new assignments.' : 'Unavailable for new assignments.');
    } catch (error) {
      input.checked = !input.checked;
      toast(error.message, true);
    } finally {
      input.disabled = false;
    }
  });

  async function loadDocuments() {
    const documents = await api('/documents/');
    $('document-list').replaceChildren();
    if (!documents.length) { empty($('document-list'), 'No photos submitted.'); return; }
    for (const document of documents) {
      const item = el('div', 'message');
      item.append(
        el('strong', '', document.document_type.replaceAll('_', ' ') + ' #' + document.document_id),
        el('p', 'subtle', 'Submitted for manual review / ' + date(document.created_at) + ' / ' + Math.ceil(document.size_bytes / 1024) + ' KiB')
      );
      item.append(iconButton('Download photo', 'download', () => downloadDocument(document)));
      $('document-list').append(item);
    }
  }

  async function downloadDocument(document) {
    try {
      const response = await fetch('/documents/' + document.document_id + '/file', { headers: { Authorization: 'Bearer ' + token() }, cache: 'no-store' });
      if (!response.ok) { const error = await response.json().catch(() => ({})); throw Error(error.detail || 'Document is unavailable.'); }
      const blob = await response.blob();
      if (!['image/jpeg', 'image/png'].includes(blob.type)) throw Error('Unexpected document format.');
      const url = URL.createObjectURL(blob), link = el('a');
      link.href = url;
      link.download = 'document-' + document.document_id + (blob.type === 'image/png' ? '.png' : '.jpg');
      documentDownload(link, url);
    } catch (error) {
      toast(error.message, true);
    }
  }

  function documentDownload(link, url) {
    window.document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $('documents-open').addEventListener('click', async () => {
    $('document-status').textContent = '';
    $('documents-dialog').showModal();
    try { await loadDocuments(); } catch (error) { $('document-status').textContent = error.message; }
  });

  $('documents-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.currentTarget.querySelector('button'), file = $('document-file').files[0];
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) { $('document-status').textContent = 'Choose a photo no larger than 4 MiB.'; return; }
    if (!['image/jpeg', 'image/png'].includes(file.type)) { $('document-status').textContent = 'Only JPEG and PNG photos are accepted. SVG and PDF files are not supported.'; return; }
    button.disabled = true;
    try {
      const response = await fetch('/documents/', { method: 'POST', headers: { Authorization: 'Bearer ' + token() }, body: new FormData(event.currentTarget), cache: 'no-store' });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Photo submission failed.');
      $('document-file').value = '';
      $('document-status').textContent = 'Photo submitted for manual review.';
      await loadDocuments();
    } catch (error) {
      $('document-status').textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });

  $('documents-dialog').addEventListener('close', () => {
    $('document-file').value = '';
    $('document-status').textContent = '';
    $('document-list').replaceChildren();
  });

  document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', async () => {
    view = button.dataset.view;
    $('filter').value = '';
    document.querySelectorAll('[data-view]').forEach(b => b.setAttribute('aria-selected', String(b === button)));
    try { await renderView(); } catch (error) { displayError(error); }
  }));

  document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => {
    stopScanner();
    button.closest('dialog').close();
  }));

  $('signout').addEventListener('click', logout);
  $('check-account').addEventListener('click', init);
  $('refresh').addEventListener('click', refresh);
  $('search').addEventListener('input', () => renderView().catch(displayError));
  $('filter').addEventListener('change', () => renderView().catch(displayError));
  window.addEventListener('online', () => { clearError(); if (me) refresh(); });
  window.addEventListener('offline', () => displayError({ message: 'You are offline. Connection is needed to confirm delivery updates.' }));
  window.addEventListener('beforeunload', () => { stopScanner(); if (streamStop) streamStop(); });

  init();
})();
