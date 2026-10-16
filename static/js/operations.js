'use strict';
const ops={data:null,tab:'overview'};
const el=id=>document.getElementById(id);
const safe=value=>escapeHtml(value);
const rupees=value=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(Number(value||0));
function query(){const q=new URLSearchParams();for(const [id,key] of [['agency','agency_id'],['from','start'],['to','end']])if(el(id).value)q.set(key,el(id).value);return '?'+q;}
function table(title,columns,rows){return `<div class="section-heading"><h2>${safe(title)}</h2></div><div class="table-wrap"><table><thead><tr>${columns.map(c=>'<th>'+safe(c)+'</th>').join('')}</tr></thead><tbody>${rows.join('')||`<tr><td class="table-empty" colspan="${columns.length}">No records for this view.</td></tr>`}</tbody></table></div>`;}
function row(cells){return '<tr>'+cells.map(c=>'<td>'+c+'</td>').join('')+'</tr>';}
function action(name,id,label,decision=''){if(getUser()?.role==='viewer'&&!['documents','thread'].includes(name))return '<span class="text-muted">Read only</span>';return `<button class="btn btn-sm btn-outline" data-action="${name}" data-id="${safe(id)}" data-decision="${safe(decision)}">${safe(label)}</button>`;}
async function loadOperations(){
  el('refresh').disabled=true;el('status').textContent='Loading operations...';
  try{
    ops.data=await api.get('/operations/overview'+query());
    const t=ops.data.totals;
    const values=[['Bookings',t.booking_volume],['Awaiting allocation',t.pending_bookings],['Available cylinders',t.available_stock],['Allocated bookings',t.allocated_bookings],['Dispatched cylinders',t.dispatched_cylinders],['Delivered cylinders',t.delivered_cylinders],['Pending agent approvals',t.pending_agents],['Pending KYC',t.pending_kyc],['Outstanding invoices',rupees(t.outstanding_payments)],['Open support',t.open_support],['Failed deliveries',t.failed_deliveries],['Low stock agencies',ops.data.low_stock.length]];
    values.push(['Reserved cylinders',t.reserved_cylinders],['Sandbox wallet liability',rupees(t.wallet_liability_paise/100)]);
    el('metrics').innerHTML=values.map(([label,value])=>`<article class="ops-metric"><p>${safe(label)}</p><strong>${safe(value)}</strong></article>`).join('');
    el('status').textContent='Updated '+new Date().toLocaleTimeString('en-IN');await renderOperations();
  }catch(e){el('status').textContent=e.message;el('view').textContent='Operations could not load. Check database configuration and migrations.';}finally{el('refresh').disabled=false;}
}
async function renderOperations(){
  if(!ops.data)return;
  const agency=el('agency').value?'?agency_id='+el('agency').value:'';
  try{
    if(ops.tab==='overview'){
      const crisis=await Promise.allSettled(ops.data.stock_summary.map(s=>api.get(`/allocation/crisis/${s.agency_id}/status`)));
      el('view').innerHTML=table('Agency inventory',['Agency','Received','Available','Reserved','Dispatched','Delivered','Supply','Crisis'],ops.data.stock_summary.map((s,i)=>row([safe(s.agency_name),s.total_received,s.available_cylinders,s.reserved,s.dispatched,s.delivered,badge(s.available_cylinders<=s.reorder_threshold?'low stock':'available'),crisis[i].status==='fulfilled'?action('crisis',s.agency_id,crisis[i].value.is_active?'Resolve crisis':'Activate crisis',crisis[i].value.is_active?'resolve':'activate'):'Status unavailable'])))+table('Recent bookings',['Reference','Consumer','Type','Agency','Cylinders','Booking','Delivery','Date'],ops.data.recent_bookings.map(b=>row(['#'+b.booking_id,safe(b.consumer_name),badge(b.consumer_type),safe(b.agency_name),b.cylinders_requested,badge(b.status),badge(b.delivery_status||'pending'),fmtDate(b.created_at)])));
    }else if(ops.tab==='approvals'){
      const v=await api.get('/operations/verifications'+agency);
      el('view').innerHTML=table('Consumer verification',['Name','Agency','Document type','Photos','Decision'],v.consumers.map(c=>row([safe(c.full_name),'#'+c.agency_id,safe(c.kyc_doc_type),action('documents',c.consumer_id,'Review','consumer'),action('kyc',c.consumer_id,'Approve','verified')+' '+action('kyc',c.consumer_id,'Reject','rejected')])))+table('Agent approval',['Name','Agency','Phone','Photos','Decision'],v.agents.map(a=>row([safe(a.full_name),'#'+a.agency_id,safe(a.phone),action('documents',a.agent_id,'Review','agent'),action('agent',a.agent_id,'Approve','approved')+' '+action('agent',a.agent_id,'Reject','rejected')])));
    }else if(ops.tab==='dispatch'){
      const agents=await api.get('/admin/delivery-agents/metrics'+agency);
      el('view').innerHTML=table('Dispatch - latest 50 bookings',['Booking','Consumer','Agent','State','Assignment'],ops.data.recent_bookings.filter(b=>b.status==='allocated'&&b.delivery_status!=='delivered').map(b=>row(['#'+b.booking_id,safe(b.consumer_name),safe(b.agent_name||'Unassigned'),badge(b.delivery_status),`<select id="assign-${b.booking_id}" aria-label="Agent for booking ${b.booking_id}"><option value="">Select approved available agent</option>${agents.filter(a=>a.approval_status==='approved'&&a.is_active&&a.availability&&a.agency_id===b.agency_id).map(a=>`<option value="${a.agent_id}">${safe(a.full_name)} (${a.active_deliveries||0} active)</option>`).join('')}</select>`+action('assign',b.booking_id,'Assign')])));
    }else if(ops.tab==='events'){
      const rows=await api.get('/operations/events');el('view').innerHTML=table('Operational activity',['Time','Actor','Action','Record'],rows.map(r=>row([fmtDateTime(r.created_at),safe(r.actor_type)+' #'+safe(r.actor_id||'system'),safe(r.action),safe(r.entity_type)+' #'+safe(r.entity_id)])));
    }else if(ops.tab==='support'){
      const result=await api.get('/support/tickets'+agency);const rows=result.results||result;el('view').innerHTML=table('Support queue',['Reference','Subject','Priority','Status','Resolution'],rows.map(t=>row([safe(t.ticket_number),safe(t.subject),badge(t.priority),badge(t.status),action('thread',t.ticket_id,'History')+' '+action('ticket',t.ticket_id,'Update')])));
    }else if(ops.tab==='payments'){
      const [result,refunds]=await Promise.all([api.get('/payments/admin'+agency),api.get('/payments/refunds'+agency)]);const rows=result.results||result;el('view').innerHTML=table('Test payments and reconciliation',['Reference','Consumer','Booking','Purpose','Amount','Status','Action'],rows.map(p=>row([safe(p.reference||p.order_id||p.payment_id),'#'+p.consumer_id,p.booking_id?'#'+p.booking_id:'-',safe(p.purpose),rupees(p.amount_paise/100),badge(p.status),action('reconcile',p.order_id||p.payment_id,'Reconcile')])))+table('Refund review',['Reference','Booking','Amount','Method','Status','Action'],refunds.results.map(r=>row([safe(r.reference),'#'+r.booking_id,rupees(r.amount_paise/100),safe(r.method),badge(r.status),r.status==='processed'?'Complete':action('refund',r.refund_id,'Reconcile')])));
    }
  }catch(e){el('view').textContent=e.message;}
}
async function handleOperation(e){const b=e.target.closest('[data-action]');if(!b)return;const id=b.dataset.id;try{
  if(b.dataset.action==='crisis'){if(!confirm(`${b.dataset.decision==='resolve'?'Resolve':'Activate'} crisis for agency #${id}?`))return;const stock=ops.data.stock_summary.find(s=>String(s.agency_id)===id);await api.post(`/allocation/crisis/${id}/${b.dataset.decision}`,{threshold_cylinders:stock.reorder_threshold,notes:'Confirmed from operations'});}
  if(b.dataset.action==='documents'){await showDocuments(b.dataset.decision,id);return;}
  if(b.dataset.action==='thread'){const result=await api.get(`/support/tickets/${id}/messages`);const messages=result.results||result;showDetails('Ticket history',messages.map(m=>`${fmtDateTime(m.created_at)} | ${m.sender_type}\n${m.message}`).join('\n\n')||'No responses yet.');return;}
  if(b.dataset.action==='kyc')await api.patch(`/admin/consumers/${id}/kyc`,{status:b.dataset.decision});
  if(b.dataset.action==='agent')await api.patch(`/admin/delivery-agents/${id}/approval`,{approval_status:b.dataset.decision});
  if(b.dataset.action==='assign'){const selected=el('assign-'+id).value;if(!selected)return toast('Select an approved agent.','error');await api.post(`/admin/bookings/${id}/assign?agent_id=${selected}`,{});}
  if(b.dataset.action==='ticket'){const status=prompt('Status: open, in_progress, resolved, closed','in_progress');if(!status)return;const message=prompt('Response','');if(message===null)return;await api.patch(`/support/tickets/${id}`,{status,message});}
  if(b.dataset.action==='reconcile')await api.post(`/payments/${encodeURIComponent(id)}/reconcile`,{});
  if(b.dataset.action==='refund')await api.post(`/payments/refunds/${id}/reconcile`,{});
  await loadOperations();
}catch(err){toast(err.message,'error');}}
function showDetails(title,text){const dialog=document.createElement('dialog');dialog.className='ops-dialog';const heading=document.createElement('h2');heading.textContent=title;const body=document.createElement('pre');body.textContent=text;const close=document.createElement('button');close.className='btn btn-secondary';close.textContent='Close';close.onclick=()=>dialog.close();dialog.append(heading,body,close);dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();return dialog;}
async function showDocuments(kind,id){const result=await api.get(`/documents/?actor_type=${encodeURIComponent(kind)}&actor_id=${encodeURIComponent(id)}`);const records=result.results||result;const dialog=showDetails('Verification photos',records.length?'':'No identity photos uploaded.');for(const record of records){const button=document.createElement('button');button.className='btn btn-outline';button.textContent=record.document_type+' | '+fmtDate(record.created_at);button.onclick=async()=>{try{const response=await fetch(`/documents/${record.document_id}/file`,{headers:{Authorization:'Bearer '+getToken()}});if(!response.ok)throw Error('Photo could not load.');const url=URL.createObjectURL(await response.blob());const image=document.createElement('img');image.src=url;image.alt='Private verification photo';dialog.append(image);button.disabled=true;dialog.addEventListener('close',()=>URL.revokeObjectURL(url),{once:true});}catch(e){toast(e.message,'error');}};dialog.append(button);}}
async function startOperations(){if(!requireAuth())return;renderSidebar('dashboard');el('refresh').addEventListener('click',loadOperations);el('filters').addEventListener('submit',e=>{e.preventDefault();loadOperations();});el('view').addEventListener('click',handleOperation);document.querySelector('.ops-tabs').addEventListener('click',e=>{const b=e.target.closest('[data-tab]');if(!b)return;ops.tab=b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(t=>t.classList.toggle('active',t===b));renderOperations();});try{const a=await api.get('/agencies/manage?page_size=100');for(const item of a.results||[])el('agency').add(new Option(item.agency_name,item.agency_id));}catch(e){el('status').textContent=e.message;}await loadOperations();}
startOperations();
