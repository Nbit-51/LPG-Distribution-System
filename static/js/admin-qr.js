(() => {
  'use strict';
  if (!requireAuth()) return;
  renderSidebar('qr');

  const $ = id => document.getElementById(id);

  function proofTable(title, columns, rows) {
    const section = document.createElement('section');
    const heading = document.createElement('h2');
    heading.style.margin = '22px 0 12px';
    heading.style.fontSize = '17px';
    heading.textContent = title;
    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';
    const table = document.createElement('table');
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    columns.forEach(col => {
      const th = document.createElement('th');
      th.textContent = col;
      headRow.append(th);
    });
    thead.append(headRow);
    const tbody = document.createElement('tbody');
    if (!rows.length) {
      const tr = tbody.insertRow();
      const td = tr.insertCell();
      td.colSpan = columns.length;
      td.className = 'table-empty';
      td.textContent = 'No records found.';
    } else {
      rows.forEach(values => {
        const tr = tbody.insertRow();
        values.forEach(val => {
          const td = tr.insertCell();
          td.textContent = val ?? '-';
        });
      });
    }
    table.append(thead, tbody);
    wrap.append(table);
    section.append(heading, wrap);
    return section;
  }

  $('proof-form').addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.target.querySelector('button');
    button.disabled = true;
    const status = $('status');
    status.textContent = 'Loading delivery history...';
    try {
      const data = await api.get('/operations/bookings/' + encodeURIComponent($('booking').value) + '/delivery-proof');
      status.textContent = `Booking #${data.booking.booking_id} | ${data.booking.delivery_status || 'pending'}`;
      $('proof').replaceChildren(
        proofTable('Assignments', ['Assignment', 'Agent', 'State', 'Consumer approval', 'Approved at', 'Delivered at'],
          data.assignments.map(a => [a.assignment_id, a.agent_id, a.state, a.consumer_approval, fmtDateTime(a.consumer_responded_at), fmtDateTime(a.delivered_at)])),
        proofTable('Confirmation audit', ['Assignment', 'Expires', 'Used', 'Revoked', 'Attempts'],
          data.confirmations.map(v => [v.assignment_id, fmtDateTime(v.expires_at), fmtDateTime(v.used_at), fmtDateTime(v.revoked_at), v.attempts])),
        proofTable('Delivery events', ['Time', 'Assignment', 'Actor', 'From', 'To', 'Reason'],
          data.events.map(e => [fmtDateTime(e.created_at), e.assignment_id, `${e.actor_type} #${e.actor_id}`, e.from_state, e.to_state, e.reason]))
      );
    } catch (error) {
      status.textContent = error.message;
      $('proof').replaceChildren();
    } finally {
      button.disabled = false;
    }
  });
})();
