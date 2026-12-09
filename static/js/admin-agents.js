(() => {
  'use strict';
  const $ = id => document.getElementById(id);

  let user = null;
  let agents = [];
  let agencies = [];
  let loadSeq = 0;
  let reviewTarget = null;
  let objectUrls = [];
  let streamStop = null;
  let refreshTimer = null;

  const writable = () => ['superadmin', 'agency_admin'].includes(user?.role);

  function cell(tr, content) {
    const td = tr.insertCell();
    if (content instanceof Node) td.append(content);
    else td.textContent = content ?? '—';
    return td;
  }

  function actionBtn(parent, icon, title, fn, labelText = null) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-sm btn-secondary';
    btn.title = title;
    btn.setAttribute('aria-label', title);
    const glyph = document.createElement('i');
    glyph.className = `ti ti-${icon}`;
    glyph.setAttribute('aria-hidden', 'true');
    btn.append(glyph);
    if (labelText) btn.append(document.createTextNode(labelText));
    btn.addEventListener('click', fn);
    parent.append(btn);
    return btn;
  }

  function renderMetrics(rows) {
    const mount = $('agent-metrics');
    mount.replaceChildren();
    const total = rows.length;
    const pending = rows.filter(r => r.approval_status === 'pending').length;
    const activeReady = rows.filter(r => r.approval_status === 'approved' && r.is_active).length;
    const activeJobs = rows.reduce((sum, r) => sum + Number(r.active_deliveries || 0), 0);
    for (const [label, value] of [
      ['Total agents', total],
      ['Pending review', pending],
      ['Approved & active', activeReady],
      ['Active deliveries', activeJobs],
    ]) {
      const card = domEl('article', 'ops-metric');
      card.append(domEl('p', '', label), domEl('strong', '', String(value)));
      mount.append(card);
    }
  }

  function formatRating(row) {
    const count = Number(row.rating_count || 0);
    if (!count || row.average_rating == null) return 'No ratings yet';
    return `${Number(row.average_rating).toFixed(1)} / 5 (${count})`;
  }

  function reviewChoices(row) {
    const status = row.approval_status;
    if (status === 'pending') return [['approved', 'Approve', 'check'], ['rejected', 'Reject', 'x']];
    if (status === 'approved') return [['suspended', 'Suspend', 'player-pause']];
    return [['approved', 'Approve', 'check'], ['pending', 'Reopen', 'rotate']];
  }

  function renderTable() {
    const query = $('filter-search').value.trim().toLowerCase();
    const statusFilter = $('filter-approval').value;
    const filtered = agents.filter(a => {
      if (statusFilter && a.approval_status !== statusFilter) return false;
      if (query && ![a.full_name, a.phone, a.agency_name].some(v => String(v || '').toLowerCase().includes(query))) return false;
      return true;
    });

    renderMetrics(filtered);
    const tbody = $('agents-tbody');
    tbody.replaceChildren();
    for (const a of filtered) {
      const tr = tbody.insertRow();
      cell(tr, `${a.full_name} (#${a.agent_id})`);
      cell(tr, a.phone);
      cell(tr, a.agency_name || `Agency #${a.agency_id}`);
      cell(tr, badgeEl(a.current_status || a.approval_status));
      cell(tr, badgeEl(a.availability ? 'available' : 'inactive'));
      cell(tr, `${a.active_deliveries || 0} / ${a.total_deliveries || 0}`);
      cell(tr, formatRating(a));

      const tools = cell(tr, '');
      tools.className = 'header-actions';
      actionBtn(tools, 'eye', 'Inspect dossier and documents', () => openDetail(a));
      if (writable()) {
        for (const [nextStatus, label, icon] of reviewChoices(a)) {
          actionBtn(tools, icon, `${label} ${a.full_name}`, () => openReview(a, nextStatus, label));
        }
      }
    }
    if (!filtered.length) tbody.append(emptyRowEl('No delivery agents match this filter.', 8));
  }

  async function loadAgents() {
    const seq = ++loadSeq;
    $('refresh').disabled = true;
    $('status').textContent = 'Loading delivery agents...';
    const agencyId = $('filter-agency').value;
    const qs = agencyId ? `?agency_id=${encodeURIComponent(agencyId)}` : '';
    try {
      const data = await api.get(`/admin/delivery-agents/metrics${qs}`);
      if (seq !== loadSeq) return;
      agents = Array.isArray(data) ? data : [];
      renderTable();
      $('status').textContent = `Updated ${new Date().toLocaleTimeString('en-IN')} (${agents.length} agent records)`;
    } catch (error) {
      if (seq !== loadSeq) return;
      agents = [];
      renderTable();
      $('status').textContent = error.message;
    } finally {
      $('refresh').disabled = false;
    }
  }

  function openEditor() {
    if (!writable()) return;
    $('agent-form').reset();
    $('editor-error').textContent = '';
    if (user.role !== 'superadmin' && user.agency_id) $('a-agency').value = String(user.agency_id);
    $('agent-editor').showModal();
  }

  function openReview(agent, nextStatus, label) {
    if (!writable()) return;
    reviewTarget = { agent, nextStatus, label };
    $('review-title').textContent = `${label} delivery agent`;
    $('review-summary').textContent = `${agent.full_name} (#${agent.agent_id}) — change status from "${agent.approval_status}" to "${nextStatus}".`;
    $('review-reason').value = nextStatus === 'approved' ? 'Verified credentials and approved for delivery.' : '';
    $('review-error').textContent = '';
    $('agent-review-dialog').showModal();
  }

  function clearObjectUrls() {
    while (objectUrls.length) URL.revokeObjectURL(objectUrls.pop());
  }

  async function openDetail(agent) {
    clearObjectUrls();
    $('detail-title').textContent = `${agent.full_name} (#${agent.agent_id})`;
    $('docs-status').textContent = 'Loading verification documents...';
    $('agent-docs-list').replaceChildren();
    $('agent-docs-preview').replaceChildren();
    $('detail-actions').replaceChildren();

    const dl = $('detail-fields');
    dl.replaceChildren();
    for (const [label, val] of [
      ['Phone', agent.phone],
      ['Agency', agent.agency_name || `Agency #${agent.agency_id}`],
      ['Status', agent.current_status || agent.approval_status],
      ['Active account', agent.is_active ? 'Yes' : 'No'],
      ['Available for dispatch', agent.availability ? 'Yes' : 'No'],
      ['Completed / Active', `${agent.total_deliveries || 0} total / ${agent.active_deliveries || 0} active`],
      ['Consumer rating', formatRating(agent)],
      ['Applied on', fmtDateTime(agent.created_at)],
      ['Last reviewed', fmtDateTime(agent.reviewed_at)],
      ['Review notes', agent.review_reason || 'None recorded'],
    ]) {
      const dt = domEl('dt', '', label);
      const dd = domEl('dd', '', val ?? '—');
      dd.style.marginBottom = '10px';
      dl.append(dt, dd);
    }

    if (writable()) {
      for (const [nextStatus, label, icon] of reviewChoices(agent)) {
        actionBtn($('detail-actions'), icon, label, () => {
          $('agent-detail-dialog').close();
          openReview(agent, nextStatus, label);
        }, label);
      }
    }

    $('agent-detail-dialog').showModal();

    try {
      const res = await api.get(`/documents/?actor_type=agent&actor_id=${Number(agent.agent_id)}`);
      const docs = res.results || res || [];
      if (!docs.length) {
        $('docs-status').textContent = 'No private verification photos uploaded.';
        return;
      }
      $('docs-status').textContent = `${docs.length} verification photo${docs.length === 1 ? '' : 's'} available:`;
      for (const doc of docs) {
        actionBtn($('agent-docs-list'), 'photo', `View ${doc.document_type}`, async () => {
          try {
            const resp = await fetch(`/documents/${Number(doc.document_id)}/file`, {
              headers: { Authorization: `Bearer ${getToken()}` },
            });
            if (!resp.ok) throw new Error('Photo could not be fetched.');
            const url = URL.createObjectURL(await resp.blob());
            objectUrls.push(url);
            const img = document.createElement('img');
            img.src = url;
            img.alt = `Verification document (${doc.document_type})`;
            img.style.maxWidth = '100%';
            img.style.marginTop = '12px';
            img.style.borderRadius = '6px';
            $('agent-docs-preview').replaceChildren(img);
          } catch (err) {
            toast(err.message, 'error');
          }
        }, `${doc.document_type} (${fmtDate(doc.created_at)})`);
      }
    } catch (err) {
      $('docs-status').textContent = err.message;
    }
  }

  $('agent-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!writable()) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget).entries());
    const payload = {
      full_name: String(fields.full_name || '').trim(),
      phone: String(fields.phone || '').trim(),
      agency_id: Number(fields.agency_id),
      password: String(fields.password || ''),
    };
    if (!payload.full_name || !payload.phone || !Number.isSafeInteger(payload.agency_id) || payload.agency_id < 1) {
      $('editor-error').textContent = 'Complete all required fields.';
      return;
    }
    $('save-agent').disabled = true;
    $('editor-error').textContent = '';
    try {
      await api.post('/admin/delivery-agents', payload);
      $('agent-editor').close();
      toast('Delivery agent created.', 'success');
      await loadAgents();
    } catch (err) {
      $('editor-error').textContent = err.message;
    } finally {
      $('save-agent').disabled = false;
    }
  });

  $('review-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!reviewTarget || !writable()) return;
    const reason = $('review-reason').value.trim();
    if (reason.length < 3 || reason.length > 1000) {
      $('review-error').textContent = 'Enter a reason between 3 and 1000 characters.';
      return;
    }
    $('submit-review').disabled = true;
    $('review-error').textContent = '';
    try {
      await api.patch(`/admin/delivery-agents/${Number(reviewTarget.agent.agent_id)}/approval`, {
        approval_status: reviewTarget.nextStatus,
        reason,
      });
      $('agent-review-dialog').close();
      toast(`Agent marked ${reviewTarget.nextStatus}.`, 'success');
      reviewTarget = null;
      await loadAgents();
    } catch (err) {
      $('review-error').textContent = err.message;
    } finally {
      $('submit-review').disabled = false;
    }
  });

  $('close-editor').onclick = $('cancel-editor').onclick = () => $('agent-editor').close();
  $('close-review').onclick = $('cancel-review').onclick = () => { reviewTarget = null; $('agent-review-dialog').close(); };
  $('close-detail').onclick = () => $('agent-detail-dialog').close();
  $('agent-detail-dialog').addEventListener('close', clearObjectUrls);
  $('add-agent').onclick = openEditor;
  $('refresh').onclick = loadAgents;
  $('filter-agency').onchange = loadAgents;
  $('filter-approval').onchange = renderTable;
  $('filter-search').oninput = renderTable;

  async function init() {
    if (!requireAuth()) return;
    try {
      user = await api.get('/auth/me');
      if (!['superadmin', 'agency_admin', 'viewer'].includes(user.role)) {
        throw new Error('Administrator access required.');
      }
      renderSidebar('agents');
      $('add-agent').hidden = !writable();

      let page = 1;
      let loaded = 0;
      let data;
      do {
        data = await api.get(`/agencies/manage?page_size=100&page=${page++}`);
        agencies.push(...(data.results || []));
        loaded += (data.results || []).length;
      } while (loaded < Number(data.total || 0) && (data.results || []).length);

      for (const a of agencies) {
        $('filter-agency').add(new Option(a.agency_name, a.agency_id));
        if (a.is_active) $('a-agency').add(new Option(a.agency_name, a.agency_id));
      }

      await loadAgents();
      streamStop = connectEventStream(getToken, event => {
        if (!event || !String(event.event || '').includes('agent') && !String(event.event || '').includes('delivery')) return;
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(loadAgents, 400);
      });
    } catch (error) {
      $('status').textContent = error.message;
    }
  }

  window.addEventListener('beforeunload', () => { if (streamStop) streamStop(); });
  init();
})();
