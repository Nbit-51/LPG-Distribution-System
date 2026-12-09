function renderSidebar(activePage) {
  const user = getUser() || {};
  const mount = document.getElementById('sidebar-mount');
  if (!mount) return;
  const links = [
    ['Operations', 'dashboard', 'Operations', 'ti-layout-dashboard', '/dashboard'],
    ['Management', 'agencies', 'Agencies', 'ti-building', '/agencies-page'],
    ['', 'consumers', 'Consumers', 'ti-users', '/consumers-page-admin'],
    ['', 'bookings', 'Bookings', 'ti-clipboard-list', '/bookings-page'],
    ['', 'agents', 'Agents', 'ti-truck', '/agents-page'],
    ['', 'supply', 'Inventory', 'ti-building-factory-2', '/supply-page'],
    ['Distribution', 'allocation', 'Allocation', 'ti-bolt', '/allocation-page'],
    ['', 'qr', 'Delivery verification', 'ti-qrcode', '/qr-page'],
    ['Analysis', 'reports', 'Reports', 'ti-chart-bar', '/reports-page'],
    ['', 'policies', 'Policies', 'ti-file-certificate', '/policies-page'],
    ['', 'invoices', 'Invoices', 'ti-receipt', '/invoices-page'],
    ['Simulation', 'simulator', 'Algorithm Lab', 'ti-flask', '/simulator-page'],
  ];

  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'mobile-nav-toggle';
  toggle.setAttribute('aria-label', 'Open navigation');
  toggle.setAttribute('aria-expanded', 'false');
  const toggleIcon = document.createElement('i');
  toggleIcon.className = 'ti ti-menu-2';
  toggleIcon.setAttribute('aria-hidden', 'true');
  toggle.append(toggleIcon);

  const aside = document.createElement('aside');
  aside.className = 'sidebar';

  const brand = document.createElement('a');
  brand.className = 'sidebar-brand';
  brand.href = '/dashboard';
  const brandMark = document.createElement('span');
  brandMark.className = 'brand-mark';
  const brandIcon = document.createElement('i');
  brandIcon.className = 'ti ti-building-factory-2';
  brandIcon.setAttribute('aria-hidden', 'true');
  brandMark.append(brandIcon);
  const brandMeta = document.createElement('span');
  const brandName = document.createElement('span');
  brandName.className = 'brand-name';
  brandName.textContent = 'LPG System';
  const brandSub = document.createElement('span');
  brandSub.className = 'brand-sub';
  brandSub.textContent = 'Distribution management';
  brandMeta.append(brandName, brandSub);
  brand.append(brandMark, brandMeta);

  const nav = document.createElement('nav');
  nav.className = 'sidebar-nav';
  nav.setAttribute('aria-label', 'Administration');
  for (const [section, id, label, icon, href] of links) {
    if (section) {
      const sec = document.createElement('div');
      sec.className = 'nav-section';
      sec.textContent = section;
      nav.append(sec);
    }
    const item = document.createElement('a');
    item.className = 'nav-item' + (activePage === id ? ' active' : '');
    item.href = href;
    if (activePage === id) item.setAttribute('aria-current', 'page');
    const ic = document.createElement('i');
    ic.className = `ti ${icon}`;
    ic.setAttribute('aria-hidden', 'true');
    item.append(ic, document.createTextNode(label));
    nav.append(item);
  }

  const footer = document.createElement('div');
  footer.className = 'sidebar-user';
  const userInfo = document.createElement('div');
  userInfo.className = 'user-info';
  const userName = document.createElement('div');
  userName.className = 'user-name';
  userName.textContent = user.full_name || user.username || 'Administrator';
  const userRole = document.createElement('div');
  userRole.className = 'user-role';
  userRole.textContent = user.role || '';
  userInfo.append(userName, userRole);

  const signOutBtn = document.createElement('button');
  signOutBtn.type = 'button';
  signOutBtn.className = 'logout-btn';
  signOutBtn.title = 'Sign out';
  signOutBtn.setAttribute('aria-label', 'Sign out');
  const powerIcon = document.createElement('i');
  powerIcon.className = 'ti ti-power';
  powerIcon.setAttribute('aria-hidden', 'true');
  signOutBtn.append(powerIcon);
  signOutBtn.addEventListener('click', logout);

  footer.append(userInfo, signOutBtn);
  aside.append(brand, nav, footer);
  mount.replaceChildren(toggle, aside);

  toggle.addEventListener('click', () => {
    const open = mount.classList.toggle('nav-open');
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      mount.classList.remove('nav-open');
      toggle.setAttribute('aria-expanded', 'false');
    }
  });
}

function formatDate(value) { return fmtDate(value); }
function formatDateTime(value) { return fmtDateTime(value); }
function showToast(message, type = 'success') { toast(message, type); }
function openModal(id) {
  const m = document.getElementById(id);
  if (m) {
    m.classList.add('open');
    m.setAttribute('aria-hidden', 'false');
    m.querySelector('input,button,select')?.focus();
  }
}
function closeModal(id) {
  const m = document.getElementById(id);
  if (m) {
    m.classList.remove('open');
    m.setAttribute('aria-hidden', 'true');
  }
}
document.addEventListener('click', e => { if (e.target.classList?.contains('modal-overlay')) closeModal(e.target.id); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.modal-overlay.open').forEach(m => closeModal(m.id)); });
