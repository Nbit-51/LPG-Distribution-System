function renderSidebar(activePage) {
  const user=getUser()||{};
  const mount=document.getElementById('sidebar-mount');
  if(!mount)return;
  const links=[
    ['Operations','dashboard','Operations','ti-layout-dashboard','/dashboard'],
    ['Management','agencies','Agencies','ti-building','/agencies-page'],
    ['', 'consumers','Consumers','ti-users','/consumers-page-admin'],
    ['', 'bookings','Bookings','ti-clipboard-list','/bookings-page'],
    ['', 'agents','Agents','ti-truck','/agents-page'],
    ['', 'supply','Inventory','ti-building-factory-2','/supply-page'],
    ['Distribution','allocation','Allocation','ti-bolt','/allocation-page'],
    ['', 'qr','Delivery verification','ti-qrcode','/qr-page'],
    ['Analysis','reports','Reports','ti-chart-bar','/reports-page'],
    ['', 'policies','Policies','ti-file-certificate','/policies-page'],
    ['', 'invoices','Invoices','ti-receipt','/invoices-page'],
    ['Simulation','simulator','Algorithm Lab','ti-flask','/simulator-page']
  ];
  mount.innerHTML=`<button class="mobile-nav-toggle" aria-label="Open navigation" aria-expanded="false"><i class="ti ti-menu-2"></i></button><aside class="sidebar"><a class="sidebar-brand" href="/dashboard"><span class="brand-mark"><i class="ti ti-building-factory-2"></i></span><span><span class="brand-name">LPG System</span><span class="brand-sub">Distribution management</span></span></a><nav class="sidebar-nav" aria-label="Administration">${links.map(([section,id,label,icon,href])=>(section?`<div class="nav-section">${section}</div>`:'')+`<a class="nav-item${activePage===id?' active':''}" href="${href}"${activePage===id?' aria-current="page"':''}><i class="ti ${icon}" aria-hidden="true"></i>${label}</a>`).join('')}</nav><div class="sidebar-user"><div class="user-info"><div class="user-name">${escapeHtml(user.full_name||user.username||'Administrator')}</div><div class="user-role">${escapeHtml(user.role||'')}</div></div><button class="logout-btn" title="Sign out" aria-label="Sign out"><i class="ti ti-power"></i></button></div></aside>`;
  mount.querySelector('.logout-btn').addEventListener('click',logout);
  const toggle=mount.querySelector('.mobile-nav-toggle');
  toggle.addEventListener('click',()=>{const open=mount.classList.toggle('nav-open');toggle.setAttribute('aria-expanded',String(open));toggle.setAttribute('aria-label',open?'Close navigation':'Open navigation');});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'){mount.classList.remove('nav-open');toggle.setAttribute('aria-expanded','false');}});
}

function formatDate(value){return fmtDate(value);}
function formatDateTime(value){return fmtDateTime(value);}
function showToast(message,type='success'){toast(message,type);}
function openModal(id){const m=document.getElementById(id);if(m){m.classList.add('open');m.setAttribute('aria-hidden','false');m.querySelector('input,button,select')?.focus();}}
function closeModal(id){const m=document.getElementById(id);if(m){m.classList.remove('open');m.setAttribute('aria-hidden','true');}}
document.addEventListener('click',e=>{if(e.target.classList.contains('modal-overlay'))closeModal(e.target.id);});
document.addEventListener('keydown',e=>{if(e.key==='Escape')document.querySelectorAll('.modal-overlay.open').forEach(m=>closeModal(m.id));});
