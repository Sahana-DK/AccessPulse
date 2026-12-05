/* ============================================================
   AccessPulse — Frontend Application Connected to SQLite API
   ============================================================ */

const state = {
  activeView: 'home',
  currentUser: null, // null when public visitor
  config: {
    reportCategories: [],
    placeCategories: [],
    freshnessHalfLifeHours: 6
  },
  places: [],
  analytics: null,
  notifications: { unreadCount: 0, notifications: [] },
  selectedPlaceId: null,
  sidePanelMode: 'details', // 'details' | 'list'
  mapSearchQuery: '',
  categoryFilter: 'ALL',
  statusFilter: 'ALL',
  ownerPlaceFilter: 'ALL',
  uploadedPhotoDataUrl: null,
  leafletMap: null,
  leafletMarkersLayer: null,
  useFallbackMap: false
};

/* ============================================================
   API Helper & Formatting
   ============================================================ */
async function api(url, options = {}) {
  const res = await fetch(url, {
    credentials: 'same-origin',
    cache: 'no-store',
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {})
    },
    ...options
  });
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    const err = new Error(data.error || `Request failed (${res.status})`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function getCategoryMeta(catId) {
  return (
    state.config.reportCategories.find((c) => c.id === catId) || {
      id: catId,
      label: catId,
      icon: 'ℹ️'
    }
  );
}

function formatRelativeTime(iso) {
  if (!iso) return 'Unknown';
  const diffMs = Date.now() - new Date(iso).getTime();
  const mins = Math.max(0, Math.round(diffMs / 60000));
  if (mins < 1) return 'Just now';
  if (mins < 60) return `${mins} min${mins === 1 ? '' : 's'} ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 48) return `${hrs} hr${hrs === 1 ? '' : 's'} ago`;
  const days = Math.round(hrs / 24);
  return `${days} day${days === 1 ? '' : 's'} ago`;
}

function formatExactTime(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  });
}

function formatStatusLabel(status) {
  const map = {
    NEW_UNVERIFIED: 'Newly Reported / Awaiting Verification',
    CONFIRMED_ACTIVE: 'Confirmed / Active Barrier',
    OWNER_ACKNOWLEDGED: 'Owner Acknowledged',
    INVESTIGATING: 'Owner Investigating',
    RESOLUTION_SUBMITTED: 'Resolution Submitted (Awaiting Confirmation)',
    RESOLVED: 'Resolved',
    DISPUTED: 'Disputed / Conflicting Info',
    NEEDS_RECONFIRMATION: 'Needs Reconfirmation (Stale)',
    EXPIRED: 'Expired (Historical)',
    WITHDRAWN: 'Withdrawn by Reporter'
  };
  return map[status] || status;
}

function getConfirmButtonState(rep, user) {
  const eff = rep.effectiveStatus;
  const alreadyConfirmed = Boolean(user && rep.confirmations?.includes(user.id));
  if (!alreadyConfirmed) {
    return { disabled: false, label: 'Still Present (Confirm)' };
  }
  if (eff === 'NEEDS_RECONFIRMATION') {
    return { disabled: false, label: 'Still Present (Reconfirm)' };
  }
  if ((rep.confirmations?.length || 0) <= 1) {
    return { disabled: true, label: 'Submitted by You (Awaiting 2nd User)' };
  }
  return { disabled: true, label: 'Confirmed by You' };
}

function formatVerificationLabel(report) {
  const count = report.confirmations?.length || 0;
  const disputes = report.disputes?.length || 0;
  if (report.verificationState === 'DISPUTED' || disputes > 0) {
    return `Disputed (${count} confirm / ${disputes} dispute)`;
  }
  if (report.verificationState === 'COMMUNITY_CONFIRMED' || count >= 2) {
    return `Community-confirmed (${count})`;
  }
  if (report.ownerResponse) {
    return `Owner response received (${count} report)`;
  }
  return `Awaiting independent confirmation (${count})`;
}

/* ============================================================
   Data Loading
   ============================================================ */
async function refreshSessionAndPlaces() {
  const [meRes, placesRes, analyticsRes] = await Promise.all([
    api('/api/auth/me'),
    api('/api/places'),
    api('/api/analytics')
  ]);
  state.currentUser = meRes.user;
  state.places = placesRes.places || [];
  state.analytics = analyticsRes;
  if (state.currentUser) {
    try {
      state.notifications = await api('/api/notifications');
    } catch {
      state.notifications = { unreadCount: 0, notifications: [] };
    }
  } else {
    state.notifications = { unreadCount: 0, notifications: [] };
  }
  if (!state.selectedPlaceId && state.places.length > 0) {
    state.selectedPlaceId = state.places[0].id;
  } else if (state.selectedPlaceId && !state.places.some((p) => p.id === state.selectedPlaceId)) {
    state.selectedPlaceId = state.places[0]?.id || null;
  }
  renderHeaderAuth();
  renderHomeStats();
}

/* ============================================================
   Navigation & Header Auth UI
   ============================================================ */
function renderHeaderAuth() {
  const user = state.currentUser;
  const authArea = document.getElementById('headerAuthArea');
  const userDashBtn = document.getElementById('userDashNavBtn');
  const ownerBtn = document.getElementById('ownerNavBtn');
  const adminBtn = document.getElementById('adminNavBtn');

  userDashBtn.hidden = !user;
  ownerBtn.hidden = !(user && user.ownedPlaceIds?.length > 0);
  adminBtn.hidden = !(user && user.role === 'ADMIN');

  if (user && user.ownedPlaceIds?.length > 0) {
    ownerBtn.textContent = `Owner Dashboard (${user.ownedPlaceIds.length})`;
  }

  if (!user) {
    authArea.innerHTML = `
      <button type="button" class="btn btn-primary btn-sm btn-pill" id="openAuthModalBtn">Sign In / Register</button>
    `;
    document.getElementById('openAuthModalBtn').addEventListener('click', () => openAuthModal('login'));
  } else {
    const roleTag =
      user.role === 'ADMIN'
        ? 'Admin'
        : user.ownedPlaceIds?.length > 0
        ? `Owner (${user.ownedPlaceIds.length})`
        : 'Visitor';
    const unread = state.notifications?.unreadCount || 0;
    const notifItems = state.notifications?.notifications || [];
    authArea.innerHTML = `
      <div class="notif-wrap">
        <button type="button" class="notif-btn" id="notifBellBtn" aria-label="Notifications (${unread} unread)" aria-expanded="false">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>
          </svg>
          ${unread > 0 ? `<span class="notif-badge">${unread}</span>` : ''}
        </button>
        <div id="notifDropdown" class="notif-dropdown" hidden>
          <div class="notif-dropdown-header">
            <span>Notifications (${unread} unread)</span>
            ${unread > 0 ? `<button type="button" class="btn btn-outline btn-sm" id="markAllReadBtn" style="padding:0.18rem 0.5rem;font-size:0.74rem;">Mark all read</button>` : ''}
          </div>
          ${
            notifItems.length === 0
              ? `<div style="padding:0.9rem;font-size:0.84rem;color:var(--slate-500);">No notifications yet.</div>`
              : notifItems
                  .map(
                    (n) => `
                      <button type="button" class="notif-item ${n.isRead ? '' : 'unread'}" data-notif-id="${n.id}" data-notif-view="${escapeHtml(n.targetView)}" data-notif-place="${escapeHtml(n.targetPlaceId || '')}">
                        <div style="font-size:0.84rem;font-weight:${n.isRead ? '500' : '700'};color:var(--navy);">${escapeHtml(n.message)}</div>
                        <div style="font-size:0.74rem;color:var(--slate-500);margin-top:0.2rem;">${formatRelativeTime(n.createdAt)}</div>
                      </button>
                    `
                  )
                  .join('')
          }
        </div>
      </div>
      <span class="user-chip" title="${escapeHtml(user.email)}">
        <span>${escapeHtml(user.name)}</span>
        <span class="status-badge neutral" style="padding:0.1rem 0.45rem;font-size:0.7rem;">${roleTag}</span>
      </span>
      <button type="button" class="btn btn-outline btn-sm" id="logoutBtn">Sign Out</button>
    `;

    const bellBtn = document.getElementById('notifBellBtn');
    const dropdown = document.getElementById('notifDropdown');
    bellBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = dropdown.hidden;
      dropdown.hidden = !willOpen;
      bellBtn.setAttribute('aria-expanded', String(willOpen));
    });
    document.getElementById('markAllReadBtn')?.addEventListener('click', async (e) => {
      e.stopPropagation();
      await api('/api/notifications/read', { method: 'POST', body: JSON.stringify({ all: true }) });
      await refreshSessionAndPlaces();
    });
    dropdown.querySelectorAll('[data-notif-id]').forEach((item) => {
      item.addEventListener('click', async () => {
        await api('/api/notifications/read', {
          method: 'POST',
          body: JSON.stringify({ notificationId: item.dataset.notifId })
        });
        await refreshSessionAndPlaces();
        navigateTo(item.dataset.notifView || 'map', {
          placeId: item.dataset.notifPlace || undefined,
          focusSelected: Boolean(item.dataset.notifPlace)
        });
      });
    });

    document.getElementById('logoutBtn').addEventListener('click', async () => {
      await api('/api/auth/logout', { method: 'POST' });
      await refreshSessionAndPlaces();
      if (['dashboard', 'owner', 'admin'].includes(state.activeView)) {
        navigateTo('home');
      } else {
        renderCurrentView();
      }
    });
  }
}

function renderCurrentView() {
  if (state.activeView === 'home') renderHomeStats();
  if (state.activeView === 'map') renderMapAndPanel();
  if (state.activeView === 'verify') renderVerifyQueue();
  if (state.activeView === 'report') prepareReportForm();
  if (state.activeView === 'dashboard') renderUserDashboard();
  if (state.activeView === 'owner') renderOwnerDashboard();
  if (state.activeView === 'admin') renderAdminDashboard();
  if (state.activeView === 'about') renderAboutAnalytics();
}

function navigateTo(viewName, options = {}) {
  state.activeView = viewName;
  document.querySelectorAll('.view-section').forEach((sec) => {
    sec.classList.toggle('active', sec.id === `view-${viewName}`);
  });
  document.querySelectorAll('.nav-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.nav === viewName);
  });

  const nav = document.getElementById('mainNav');
  const menuBtn = document.getElementById('mobileMenuToggle');
  nav.classList.remove('open');
  menuBtn.setAttribute('aria-expanded', 'false');

  if (options.placeId) {
    state.selectedPlaceId = options.placeId;
    state.sidePanelMode = 'details';
  }

  if (viewName === 'report') {
    prepareReportForm(options.preselectPlaceId);
  } else {
    renderCurrentView();
  }

  if (viewName === 'map') {
    requestAnimationFrame(() => {
      if (state.leafletMap && !state.useFallbackMap) {
        state.leafletMap.invalidateSize();
        if (options.focusSelected) focusSelectedPlaceOnMap();
      }
    });
  }

  window.scrollTo({ top: 0, behavior: 'smooth' });
}

/* ============================================================
   Auth Modal (Login / Register / Demo Shortcuts)
   ============================================================ */
function openAuthModal(tab = 'login') {
  const modal = document.getElementById('authModal');
  modal.hidden = false;
  switchAuthTab(tab);
}

function closeAuthModal() {
  document.getElementById('authModal').hidden = true;
  document.getElementById('authFeedback').hidden = true;
}

function switchAuthTab(tab) {
  const loginForm = document.getElementById('loginForm');
  const regForm = document.getElementById('registerForm');
  const tabLogin = document.getElementById('tabLoginBtn');
  const tabReg = document.getElementById('tabRegisterBtn');

  if (tab === 'login') {
    loginForm.hidden = false;
    regForm.hidden = true;
    tabLogin.className = 'btn btn-primary btn-sm';
    tabReg.className = 'btn btn-outline btn-sm';
  } else {
    loginForm.hidden = true;
    regForm.hidden = false;
    tabLogin.className = 'btn btn-outline btn-sm';
    tabReg.className = 'btn btn-primary btn-sm';
  }
}

function setupAuthModal() {
  document.getElementById('closeAuthModalBtn').addEventListener('click', closeAuthModal);
  document.getElementById('tabLoginBtn').addEventListener('click', () => switchAuthTab('login'));
  document.getElementById('tabRegisterBtn').addEventListener('click', () => switchAuthTab('register'));

  document.getElementById('authModal').addEventListener('click', (e) => {
    if (e.target.id === 'authModal') closeAuthModal();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !document.getElementById('authModal').hidden) {
      closeAuthModal();
    }
  });

  const feedback = document.getElementById('authFeedback');

  async function performLogin(email, password) {
    feedback.hidden = true;
    try {
      await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password })
      });
      await refreshSessionAndPlaces();
      closeAuthModal();
      renderCurrentView();
    } catch (err) {
      feedback.hidden = false;
      feedback.className = 'alert-banner alert-error';
      feedback.textContent = err.message;
    }
  }

  document.getElementById('loginForm').addEventListener('submit', (e) => {
    e.preventDefault();
    const email = document.getElementById('loginEmail').value.trim();
    const password = document.getElementById('loginPassword').value;
    performLogin(email, password);
  });

  document.getElementById('registerForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    feedback.hidden = true;
    try {
      await api('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({
          name: document.getElementById('regName').value.trim(),
          email: document.getElementById('regEmail').value.trim(),
          password: document.getElementById('regPassword').value
        })
      });
      await refreshSessionAndPlaces();
      closeAuthModal();
      renderCurrentView();
    } catch (err) {
      feedback.hidden = false;
      feedback.className = 'alert-banner alert-error';
      feedback.textContent = err.message;
    }
  });

  document.querySelectorAll('[data-demo-login]').forEach((btn) => {
    btn.addEventListener('click', () => {
      performLogin(btn.dataset.demoLogin, btn.dataset.demoPass);
    });
  });
}

/* ============================================================
   Homepage Stats & Autocomplete Search
   ============================================================ */
function renderHomeStats() {
  const grid = document.getElementById('homeStatsGrid');
  if (!grid) return;
  const stats = state.analytics || {
    placesTracked: state.places.length,
    activeReports: 0,
    communityVerifications: 0,
    resolvedIssues: 0
  };

  grid.innerHTML = `
    <div class="stats-strip-item">
      <div class="stats-icon" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>
        </svg>
      </div>
      <div>
        <span class="stats-num">${stats.placesTracked}</span>
        <span class="stats-lbl">Places Tracked</span>
      </div>
    </div>
    <div class="stats-strip-item">
      <div class="stats-icon" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M16 13H8"/><path d="M16 17H8"/>
        </svg>
      </div>
      <div>
        <span class="stats-num">${stats.activeReports}</span>
        <span class="stats-lbl">Active Accessibility Reports</span>
      </div>
    </div>
    <div class="stats-strip-item">
      <div class="stats-icon" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>
        </svg>
      </div>
      <div>
        <span class="stats-num">${stats.communityVerifications}</span>
        <span class="stats-lbl">Community Verifications</span>
      </div>
    </div>
    <div class="stats-strip-item">
      <div class="stats-icon" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>
        </svg>
      </div>
      <div>
        <span class="stats-num">${stats.resolvedIssues}</span>
        <span class="stats-lbl">Resolved Issues</span>
      </div>
    </div>
  `;
}

function setupHeroSearch() {
  const input = document.getElementById('heroSearchInput');
  const box = document.getElementById('heroSuggestions');
  const form = document.getElementById('heroSearchForm');

  function updateSuggestions() {
    const q = input.value.trim().toLowerCase();
    if (!q) {
      box.hidden = true;
      box.innerHTML = '';
      return;
    }
    const matches = state.places.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        p.address.toLowerCase().includes(q) ||
        p.category.toLowerCase().includes(q)
    );
    if (matches.length === 0) {
      box.innerHTML = `<div class="suggestion-item" style="cursor:default;"><span>No matching sample places found for "${escapeHtml(q)}". Try "Metro", "Hospital", or "Library".</span></div>`;
      box.hidden = false;
      return;
    }
    box.innerHTML = matches
      .slice(0, 6)
      .map((p) => {
        const s = p.summary;
        return `
          <button type="button" class="suggestion-item" data-pick-place="${p.id}">
            <div>
              <strong>${escapeHtml(p.name)}</strong><br />
              <small style="color: var(--slate-500);">${escapeHtml(p.category)} &bull; ${escapeHtml(p.address)}</small>
            </div>
            <span class="status-badge ${s.badgeClass}">${s.icon} ${s.shortLabel}</span>
          </button>
        `;
      })
      .join('');
    box.hidden = false;
  }

  input.addEventListener('input', updateSuggestions);
  input.addEventListener('focus', updateSuggestions);

  box.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-pick-place]');
    if (!btn) return;
    const placeId = btn.dataset.pickPlace;
    box.hidden = true;
    state.mapSearchQuery = '';
    document.getElementById('mapSearchInput').value = '';
    navigateTo('map', { placeId, focusSelected: true });
  });

  document.addEventListener('click', (e) => {
    if (!e.target.closest('.hero-search-wrap')) box.hidden = true;
  });

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const q = input.value.trim();
    box.hidden = true;
    state.mapSearchQuery = q;
    document.getElementById('mapSearchInput').value = q;
    const firstMatch = state.places.find(
      (p) =>
        p.name.toLowerCase().includes(q.toLowerCase()) ||
        p.address.toLowerCase().includes(q.toLowerCase()) ||
        p.category.toLowerCase().includes(q.toLowerCase())
    );
    if (firstMatch) {
      navigateTo('map', { placeId: firstMatch.id, focusSelected: true });
    } else {
      state.sidePanelMode = 'list';
      navigateTo('map');
    }
  });
}

/* ============================================================
   Interactive Map & Place Details Panel
   ============================================================ */
function getFilteredPlaces() {
  const q = state.mapSearchQuery.trim().toLowerCase();
  return state.places.filter((p) => {
    const matchesText =
      !q ||
      p.name.toLowerCase().includes(q) ||
      p.address.toLowerCase().includes(q) ||
      p.category.toLowerCase().includes(q);
    const matchesCategory = state.categoryFilter === 'ALL' || p.category === state.categoryFilter;
    const matchesStatus = state.statusFilter === 'ALL' || p.summary.color === state.statusFilter;
    return matchesText && matchesCategory && matchesStatus;
  });
}

function initLeafletIfAvailable() {
  if (state.leafletMap || state.useFallbackMap) return;
  if (typeof window.L === 'undefined') {
    state.useFallbackMap = true;
    return;
  }
  try {
    const map = window.L.map('mapCanvas', { zoomControl: true }).setView([12.978, 77.591], 13);
    const tiles = window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors'
    });
    let tileErrorCount = 0;
    tiles.on('tileerror', () => {
      tileErrorCount++;
      if (tileErrorCount >= 3 && !state.useFallbackMap) {
        state.useFallbackMap = true;
        map.remove();
        state.leafletMap = null;
        state.leafletMarkersLayer = null;
        renderFallbackVectorMap(getFilteredPlaces());
      }
    });
    tiles.addTo(map);
    state.leafletMap = map;
    state.leafletMarkersLayer = window.L.layerGroup().addTo(map);
  } catch {
    state.useFallbackMap = true;
  }
}

function focusSelectedPlaceOnMap() {
  const place = state.places.find((p) => p.id === state.selectedPlaceId);
  if (!place) return;
  if (state.leafletMap && !state.useFallbackMap) {
    state.leafletMap.setView([place.lat, place.lng], 15, { animate: true });
  }
}

function renderFallbackVectorMap(filteredPlaces) {
  const container = document.getElementById('mapCanvas');
  if (filteredPlaces.length === 0) {
    container.innerHTML = `
      <div class="fallback-map">
        <div class="fallback-map-note">Interactive Offline Civic Grid Map (Sample Demo Coordinates)</div>
        <div style="display:grid;place-items:center;height:100%;color:var(--slate-600);font-weight:600;padding:1rem;text-align:center;">
          No sample places match your current search or filter criteria.
        </div>
      </div>
    `;
    return;
  }

  const lats = state.places.map((p) => p.lat);
  const lngs = state.places.map((p) => p.lng);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const minLng = Math.min(...lngs);
  const maxLng = Math.max(...lngs);

  const pinsHtml = filteredPlaces
    .map((p) => {
      const s = p.summary;
      const x = 14 + ((p.lng - minLng) / (maxLng - minLng || 1)) * 72;
      const y = 84 - ((p.lat - minLat) / (maxLat - minLat || 1)) * 68;
      const selectedClass = p.id === state.selectedPlaceId ? 'selected' : '';
      const shortName = p.name.replace(' (Sample Demo)', '').split(' ').slice(0, 3).join(' ');
      return `
        <button
          type="button"
          class="fallback-pin ${s.badgeClass} ${selectedClass}"
          style="left:${x}%; top:${y}%;"
          data-select-place="${p.id}"
          aria-label="${escapeHtml(p.name)} — ${s.shortLabel}"
        >
          <span>${s.icon}</span>
          <span>${escapeHtml(shortName)}</span>
        </button>
      `;
    })
    .join('');

  container.innerHTML = `
    <div class="fallback-map">
      <div class="fallback-map-note">Interactive Offline Vector Map (OpenStreetMap tiles unavailable — using sample coordinates)</div>
      ${pinsHtml}
    </div>
  `;

  container.querySelectorAll('[data-select-place]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.selectedPlaceId = btn.dataset.selectPlace;
      state.sidePanelMode = 'details';
      renderMapAndPanel();
    });
  });
}

function renderMapMarkers(filteredPlaces) {
  initLeafletIfAvailable();
  if (state.useFallbackMap || !state.leafletMap) {
    renderFallbackVectorMap(filteredPlaces);
    return;
  }

  state.leafletMarkersLayer.clearLayers();
  filteredPlaces.forEach((p) => {
    const s = p.summary;
    const isSelected = p.id === state.selectedPlaceId;
    const shortName = p.name.replace(' (Sample Demo)', '').split(' ').slice(0, 2).join(' ');

    const icon = window.L.divIcon({
      className: 'ap-leaflet-marker',
      html: `<div class="ap-pin-pill ${s.badgeClass} ${isSelected ? 'selected' : ''}">${s.icon} ${escapeHtml(shortName)}</div>`,
      iconSize: [140, 30],
      iconAnchor: [70, 15]
    });

    const marker = window.L.marker([p.lat, p.lng], {
      icon,
      title: `${p.name} — ${s.shortLabel}`,
      alt: `${p.name} (${s.shortLabel})`
    });

    marker.on('click', () => {
      state.selectedPlaceId = p.id;
      state.sidePanelMode = 'details';
      renderMapAndPanel();
    });

    marker.addTo(state.leafletMarkersLayer);
  });
}

function renderSidePanel(filteredPlaces) {
  const panel = document.getElementById('sidePanel');
  const toggleBtn = document.getElementById('toggleListMobileBtn');

  if (state.sidePanelMode === 'list') {
    toggleBtn.textContent = 'Show Selected Place Details';
    if (filteredPlaces.length === 0) {
      panel.innerHTML = `
        <h2 style="margin-top:0;">Sample Places (0)</h2>
        <div class="alert-banner alert-warning">
          No places matched your search or status filter. Clear filters to see all ${state.places.length} sample locations.
        </div>
      `;
      return;
    }

    panel.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.85rem;">
        <h2 style="margin:0;font-size:1.15rem;">Accessible Place List (${filteredPlaces.length})</h2>
      </div>
      <div class="place-list">
        ${filteredPlaces
          .map((p) => {
            const s = p.summary;
            return `
              <button type="button" class="place-card-item" data-list-place="${p.id}">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.5rem;">
                  <strong>${escapeHtml(p.name)}</strong>
                  <span class="status-badge ${s.badgeClass}">${s.icon} ${s.shortLabel}</span>
                </div>
                <div style="font-size:0.82rem;color:var(--slate-600);margin:0.25rem 0;">
                  ${escapeHtml(p.category)} &bull; ${escapeHtml(p.address)}
                </div>
                <div style="font-size:0.82rem;color:var(--slate-700);">${escapeHtml(s.reason)}</div>
              </button>
            `;
          })
          .join('')}
      </div>
    `;

    panel.querySelectorAll('[data-list-place]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.selectedPlaceId = btn.dataset.listPlace;
        state.sidePanelMode = 'details';
        renderMapAndPanel();
        focusSelectedPlaceOnMap();
      });
    });
    return;
  }

  toggleBtn.textContent = `List View (${filteredPlaces.length} Places)`;
  const place =
    state.places.find((p) => p.id === state.selectedPlaceId) || filteredPlaces[0] || state.places[0];

  if (!place) {
    panel.innerHTML = `<p>Select a place on the map to inspect details.</p>`;
    return;
  }
  state.selectedPlaceId = place.id;
  const summary = place.summary;
  const currentUser = state.currentUser;
  const isOwnerOfThisPlace = Boolean(currentUser?.ownedPlaceIds?.includes(place.id));

  const greenNoteHtml =
    summary.color === 'GREEN'
      ? `<div class="disclaimer-box" style="margin:0.75rem 0;">
           <strong>No Active Complaints Recorded:</strong> No active accessibility complaints are currently recorded for this location. This does <strong>not</strong> guarantee that all accessibility facilities are available or working.
         </div>`
      : '';

  const reportsHtml =
    summary.reports.length === 0
      ? `<div class="alert-banner alert-info" style="margin-top:0.75rem;">
           No active or historical reports logged yet for this place. Use <strong>Report an Issue</strong> if you encounter a barrier here.
         </div>`
      : summary.reports
          .map((rep) => {
            const cat = getCategoryMeta(rep.category);
            const effStatus = rep.effectiveStatus;
            const fresh = rep.freshness;
            const isResolvedOrExpired = effStatus === 'RESOLVED' || effStatus === 'EXPIRED';
            const badgeTone =
              effStatus === 'RESOLVED'
                ? 'green'
                : ['CONFIRMED_ACTIVE', 'OWNER_ACKNOWLEDGED', 'INVESTIGATING'].includes(effStatus)
                ? 'red'
                : 'yellow';

            const confirmBtn = getConfirmButtonState(rep, currentUser);
            const userAlreadyDisputed = Boolean(currentUser && rep.disputes.includes(currentUser.id));

            return `
              <article class="report-card">
                <div class="report-card-top">
                  <span style="font-size:0.8rem;font-weight:700;color:var(--slate-600);">
                    ${cat.icon} ${escapeHtml(cat.label)}
                  </span>
                  <span class="status-badge ${badgeTone}">${escapeHtml(formatStatusLabel(effStatus))}</span>
                </div>

                <h3 class="report-title">${escapeHtml(rep.title)}</h3>
                <p class="report-desc">${escapeHtml(rep.description)}</p>

                ${rep.photoUrl ? `<img src="${escapeHtml(rep.photoUrl)}" alt="Supporting barrier photo" class="report-photo" />` : ''}

                <div class="report-signals">
                  <span class="signal-tag ${fresh.tier === 'fresh' ? 'fresh' : 'stale'}" title="Recency indicator F = 100 * 2^(-t/6h). Not a probability of truth.">
                    Freshness: ${escapeHtml(fresh.label)} (${fresh.score}%)
                  </span>
                  <span class="signal-tag">${escapeHtml(formatVerificationLabel(rep))}</span>
                  <span class="signal-tag">Submitted: ${formatRelativeTime(rep.createdAt)}</span>
                  <span class="signal-tag">Last confirmed: ${formatRelativeTime(rep.lastConfirmedAt)}</span>
                </div>

                ${
                  rep.ownerResponse
                    ? `<div class="owner-response-box">
                         <strong>Official Owner Update (${escapeHtml(rep.ownerResponse.authorName)}):</strong><br />
                         ${escapeHtml(rep.ownerResponse.text)}
                         ${rep.ownerResponse.photoUrl ? `<img src="${escapeHtml(rep.ownerResponse.photoUrl)}" alt="Owner resolution evidence" class="report-photo" />` : ''}
                         <div style="font-size:0.76rem;color:var(--slate-600);margin-top:0.25rem;">
                           Stage: ${escapeHtml(rep.ownerResponse.handlingStage)} &bull; ${formatRelativeTime(rep.ownerResponse.updatedAt)}
                         </div>
                       </div>`
                    : ''
                }

                ${
                  !isResolvedOrExpired
                    ? `<div class="report-actions">
                         <button type="button" class="btn btn-outline btn-sm" data-verify-action="CONFIRM" data-report-id="${rep.id}" ${confirmBtn.disabled ? 'disabled' : ''}>
                           ${escapeHtml(confirmBtn.label)}
                         </button>
                         <button type="button" class="btn btn-outline btn-sm" data-verify-action="CLEAR" data-report-id="${rep.id}">
                           Barrier Cleared
                         </button>
                         <button type="button" class="btn btn-outline btn-sm" data-verify-action="DISPUTE" data-report-id="${rep.id}" ${userAlreadyDisputed ? 'disabled' : ''}>
                           ${userAlreadyDisputed ? 'Disputed by You' : 'Dispute / Unclear'}
                         </button>
                         <button type="button" class="btn btn-outline btn-sm" data-flag-report="${rep.id}">
                           Flag
                         </button>
                       </div>`
                    : effStatus === 'RESOLVED'
                    ? `<div class="report-actions">
                         <button type="button" class="btn btn-outline btn-sm" data-verify-action="REOPEN" data-report-id="${rep.id}">
                           Barrier Returned (Reopen)
                         </button>
                       </div>`
                    : ''
                }

                <details class="history-details">
                  <summary>Report History (${rep.history.length} events)</summary>
                  <ul class="history-list">
                    ${rep.history
                      .map(
                        (h) =>
                          `<li><strong>${escapeHtml(h.action)}</strong> by ${escapeHtml(h.actor)} (${formatExactTime(h.time)})${h.note ? ` — ${escapeHtml(h.note)}` : ''}</li>`
                      )
                      .join('')}
                  </ul>
                </details>
              </article>
            `;
          })
          .join('');

  panel.innerHTML = `
    <div class="place-detail-header">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">
        <span class="status-badge ${summary.badgeClass}">${summary.icon} ${summary.color}: ${summary.shortLabel}</span>
        <span class="status-badge neutral">Sample Demo Location</span>
      </div>
      <h2>${escapeHtml(place.name)}</h2>
      <p class="place-meta"><strong>${escapeHtml(place.category)}</strong> &bull; ${escapeHtml(place.address)}</p>
      <p style="margin:0.55rem 0 0;font-size:0.88rem;color:var(--slate-700);">
        <strong>Status reason:</strong> ${escapeHtml(summary.reason)}
      </p>

      <div class="detail-kpi-row">
        <div class="detail-kpi">
          <strong>${summary.activeCount}</strong>
          <span>Active Barriers</span>
        </div>
        <div class="detail-kpi">
          <strong>${summary.attentionCount}</strong>
          <span>Needs Attention</span>
        </div>
        <div class="detail-kpi">
          <strong>${summary.resolvedCount}</strong>
          <span>Resolved</span>
        </div>
      </div>

      <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
        <button type="button" class="btn btn-teal btn-sm" id="reportThisPlaceBtn">Report an Issue Here</button>
        ${
          isOwnerOfThisPlace
            ? `<button type="button" class="btn btn-primary btn-sm" id="manageThisPlaceBtn">Manage in Owner Dashboard</button>`
            : ''
        }
      </div>
    </div>

    ${greenNoteHtml}

    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.65rem;">
      <h3 style="margin:0;font-size:1rem;">Reported Issues &amp; History (${summary.reports.length})</h3>
      <span style="font-size:0.78rem;color:var(--slate-500);">Updated: ${summary.latestUpdateIso ? formatRelativeTime(summary.latestUpdateIso) : 'No reports'}</span>
    </div>

    <div id="placeReportsFeedback" hidden></div>
    ${reportsHtml}
  `;

  document.getElementById('reportThisPlaceBtn')?.addEventListener('click', () => {
    navigateTo('report', { preselectPlaceId: place.id });
  });

  document.getElementById('manageThisPlaceBtn')?.addEventListener('click', () => {
    state.ownerPlaceFilter = place.id;
    navigateTo('owner');
  });

  panel.querySelectorAll('[data-verify-action]').forEach((btn) => {
    btn.addEventListener('click', () => handleVerify(btn.dataset.reportId, btn.dataset.verifyAction));
  });

  panel.querySelectorAll('[data-flag-report]').forEach((btn) => {
    btn.addEventListener('click', () => handleFlagReport(btn.dataset.flagReport));
  });
}

async function handleVerify(reportId, action) {
  if (!state.currentUser) {
    openAuthModal('login');
    return;
  }
  const fb = document.getElementById('placeReportsFeedback');
  try {
    await api(`/api/complaints/${reportId}/verify`, {
      method: 'POST',
      body: JSON.stringify({ action })
    });
    await refreshSessionAndPlaces();
    renderMapAndPanel();
  } catch (err) {
    if (fb) {
      fb.hidden = false;
      fb.className = 'alert-banner alert-error';
      fb.textContent = err.message;
    }
  }
}

async function handleFlagReport(reportId) {
  if (!state.currentUser) {
    openAuthModal('login');
    return;
  }
  const reason = window.prompt('Why are you flagging this report? (e.g., duplicate, spam, inaccurate)');
  if (!reason || reason.trim().length < 5) return;
  const fb = document.getElementById('placeReportsFeedback');
  try {
    await api(`/api/complaints/${reportId}/flag`, {
      method: 'POST',
      body: JSON.stringify({ reason: reason.trim() })
    });
    if (fb) {
      fb.hidden = false;
      fb.className = 'alert-banner alert-info';
      fb.textContent = 'Flag submitted for administrator moderation review.';
    }
  } catch (err) {
    if (fb) {
      fb.hidden = false;
      fb.className = 'alert-banner alert-error';
      fb.textContent = err.message;
    }
  }
}

function renderMapAndPanel() {
  const filtered = getFilteredPlaces();
  document.getElementById('mapResultCount').textContent = `Showing ${filtered.length} of ${state.places.length} sample places`;
  renderMapMarkers(filtered);
  renderSidePanel(filtered);
}

/* ============================================================
   Report Issue Form
   ============================================================ */
function prepareReportForm(preselectPlaceId) {
  const user = state.currentUser;
  const intro = document.getElementById('reportAuthIntro');
  const gate = document.getElementById('reportAuthGate');
  const submitBtn = document.getElementById('submitReportBtn');

  if (!user) {
    intro.textContent = 'Public visitors can browse all reports, and registered users can submit new barrier reports.';
    gate.hidden = false;
    submitBtn.disabled = true;
  } else {
    intro.innerHTML = `Submitting as <strong>${escapeHtml(user.name)}</strong>. Saved to SQLite with status <em>Newly Reported / Awaiting Verification</em>.`;
    gate.hidden = true;
    submitBtn.disabled = false;
  }

  const placeSelect = document.getElementById('reportPlaceSelect');
  placeSelect.innerHTML = state.places
    .map((p) => `<option value="${p.id}">${escapeHtml(p.name)} — ${escapeHtml(p.category)}</option>`)
    .join('');

  if (preselectPlaceId && state.places.some((p) => p.id === preselectPlaceId)) {
    placeSelect.value = preselectPlaceId;
  } else if (state.selectedPlaceId) {
    placeSelect.value = state.selectedPlaceId;
  }

  const catSelect = document.getElementById('reportCategorySelect');
  catSelect.innerHTML = state.config.reportCategories
    .map((c) => `<option value="${c.id}">${c.icon} ${escapeHtml(c.label)}</option>`)
    .join('');

  const localNow = new Date(Date.now() - new Date().getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
  document.getElementById('reportObservedInput').value = localNow;
  checkDuplicateWarning();
}

function checkDuplicateWarning() {
  const placeId = document.getElementById('reportPlaceSelect').value;
  const catId = document.getElementById('reportCategorySelect').value;
  const warnBox = document.getElementById('duplicateWarningBox');
  const place = state.places.find((p) => p.id === placeId);
  const existing = place?.summary?.reports?.find(
    (r) => r.category === catId && !['RESOLVED', 'EXPIRED', 'WITHDRAWN'].includes(r.effectiveStatus)
  );

  if (existing) {
    warnBox.hidden = false;
    warnBox.innerHTML = `
      <strong>Possible Duplicate Notice:</strong> There is already an open report in this category at this place:
      <em>"${escapeHtml(existing.title)}"</em> (${escapeHtml(formatStatusLabel(existing.effectiveStatus))}).
      You can still submit if this is a distinct issue, or go confirm the existing report on the map.
    `;
  } else {
    warnBox.hidden = true;
    warnBox.innerHTML = '';
  }
}

function setupReportForm() {
  const form = document.getElementById('reportForm');
  const placeSelect = document.getElementById('reportPlaceSelect');
  const catSelect = document.getElementById('reportCategorySelect');
  const photoInput = document.getElementById('reportPhotoInput');
  const photoPreview = document.getElementById('reportPhotoPreview');
  const feedback = document.getElementById('reportFeedback');

  document.getElementById('reportSignInBtn').addEventListener('click', () => openAuthModal('login'));
  placeSelect.addEventListener('change', checkDuplicateWarning);
  catSelect.addEventListener('change', checkDuplicateWarning);

  photoInput.addEventListener('change', () => {
    const file = photoInput.files?.[0];
    if (!file) {
      state.uploadedPhotoDataUrl = null;
      photoPreview.hidden = true;
      return;
    }
    if (file.size > 3 * 1024 * 1024) {
      feedback.hidden = false;
      feedback.className = 'alert-banner alert-error';
      feedback.textContent = 'Photo must be smaller than 3 MB.';
      photoInput.value = '';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.uploadedPhotoDataUrl = reader.result;
      photoPreview.src = reader.result;
      photoPreview.hidden = false;
    };
    reader.readAsDataURL(file);
  });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    submitReportWithOptions(false);
  });

  async function submitReportWithOptions(allowDistinct) {
    if (!state.currentUser) {
      openAuthModal('login');
      return;
    }
    const placeId = placeSelect.value;
    const category = catSelect.value;
    const title = document.getElementById('reportTitleInput').value.trim();
    const description = document.getElementById('reportDescInput').value.trim();
    const observedVal = document.getElementById('reportObservedInput').value;

    feedback.hidden = true;
    try {
      await api('/api/complaints', {
        method: 'POST',
        body: JSON.stringify({
          placeId,
          category,
          title,
          description,
          observedAt: observedVal ? new Date(observedVal).toISOString() : undefined,
          photoDataUrl: state.uploadedPhotoDataUrl,
          allowDistinct
        })
      });

      await refreshSessionAndPlaces();
      state.selectedPlaceId = placeId;
      state.sidePanelMode = 'details';

      form.reset();
      state.uploadedPhotoDataUrl = null;
      photoPreview.hidden = true;
      prepareReportForm(placeId);

      const place = state.places.find((p) => p.id === placeId);
      feedback.hidden = false;
      feedback.className = 'alert-banner alert-success';
      feedback.innerHTML = `
        <strong>Report saved to SQLite database!</strong>
        Your report for <strong>${escapeHtml(place?.name || '')}</strong> is now live and persists across page reloads.
        <div style="margin-top:0.6rem;">
          <button type="button" class="btn btn-primary btn-sm" id="viewSubmittedOnMapBtn">View Place on Map</button>
        </div>
      `;
      document.getElementById('viewSubmittedOnMapBtn').addEventListener('click', () => {
        feedback.hidden = true;
        navigateTo('map', { placeId, focusSelected: true });
      });
    } catch (err) {
      feedback.hidden = false;
      const dup = err.status === 409 && err.data?.existingComplaint;
      if (dup) {
        feedback.className = 'alert-banner alert-warning';
        feedback.innerHTML = `
          <strong>${escapeHtml(err.message)}</strong>
          <div style="display:flex;gap:0.5rem;flex-wrap:wrap;margin-top:0.65rem;">
            ${
              !dup.sameReporter
                ? `<button type="button" class="btn btn-primary btn-sm" id="confirmExistingDupBtn">Confirm Existing Report Instead</button>
                   <button type="button" class="btn btn-outline btn-sm" id="submitDistinctDupBtn">Submit as Separate Barrier</button>`
                : `<button type="button" class="btn btn-outline btn-sm" id="viewExistingDupBtn">View on Map</button>`
            }
          </div>
        `;
        document.getElementById('confirmExistingDupBtn')?.addEventListener('click', async () => {
          await api(`/api/complaints/${dup.id}/verify`, {
            method: 'POST',
            body: JSON.stringify({ action: 'CONFIRM' })
          });
          await refreshSessionAndPlaces();
          feedback.hidden = true;
          navigateTo('map', { placeId, focusSelected: true });
        });
        document.getElementById('submitDistinctDupBtn')?.addEventListener('click', () => {
          submitReportWithOptions(true);
        });
        document.getElementById('viewExistingDupBtn')?.addEventListener('click', () => {
          feedback.hidden = true;
          navigateTo('map', { placeId, focusSelected: true });
        });
      } else {
        feedback.className = 'alert-banner alert-error';
        feedback.textContent = err.message;
      }
    }
  }
}

/* ============================================================
   User Dashboard (My Complaints & Place Ownership Claims)
   ============================================================ */
async function renderUserDashboard() {
  const container = document.getElementById('userDashboardContent');
  const subtitle = document.getElementById('userDashSubtitle');

  if (!state.currentUser) {
    subtitle.textContent = 'Sign in to view your submitted complaints and ownership claims.';
    container.innerHTML = `<div class="alert-banner alert-warning">Please sign in to access your dashboard.</div>`;
    return;
  }

  container.innerHTML = `<p>Loading your account data...</p>`;
  try {
    const data = await api('/api/me/dashboard');
    subtitle.textContent = `Signed in as ${data.user.name} (${data.user.email})`;

    const complaintsHtml =
      data.complaints.length === 0
        ? `<div class="alert-banner alert-info">You haven't submitted any reports yet.</div>`
        : data.complaints
            .map((rep) => {
              const cat = getCategoryMeta(rep.category);
              const isWithdrawn = rep.status === 'WITHDRAWN';
              return `
                <article class="report-card" data-my-report="${rep.id}">
                  <div class="report-card-top">
                    <strong>${escapeHtml(rep.placeName)} &bull; ${cat.icon} ${escapeHtml(cat.label)}</strong>
                    <span class="status-badge neutral">${escapeHtml(formatStatusLabel(rep.effectiveStatus))}</span>
                  </div>
                  <h3 class="report-title">${escapeHtml(rep.title)}</h3>
                  <p class="report-desc">${escapeHtml(rep.description)}</p>
                  <div class="report-signals">
                    <span class="signal-tag">Submitted ${formatRelativeTime(rep.createdAt)}</span>
                    <span class="signal-tag">${escapeHtml(formatVerificationLabel(rep))}</span>
                  </div>
                  ${
                    rep.ownerResponse
                      ? `<div class="owner-response-box"><strong>Owner Update:</strong> ${escapeHtml(rep.ownerResponse.text)}</div>`
                      : ''
                  }
                  ${
                    !isWithdrawn && rep.effectiveStatus !== 'RESOLVED'
                      ? `<div class="report-actions">
                           <button type="button" class="btn btn-outline btn-sm" data-edit-my-report="${rep.id}">Edit My Report</button>
                           <button type="button" class="btn btn-outline btn-sm" data-withdraw-my-report="${rep.id}">Withdraw</button>
                         </div>`
                      : ''
                  }
                </article>
              `;
            })
            .join('');

    const claimsHtml =
      data.ownershipClaims.length === 0
        ? `<p style="color:var(--slate-600);">No ownership claims submitted yet.</p>`
        : data.ownershipClaims
            .map(
              (c) => `
                <div class="report-card">
                  <strong>${escapeHtml(c.placeName)}</strong> &mdash;
                  <span class="status-badge ${c.verificationStatus === 'APPROVED' ? 'green' : c.verificationStatus === 'REJECTED' ? 'red' : 'yellow'}">
                    ${escapeHtml(c.verificationStatus)}
                  </span>
                  <div style="font-size:0.85rem;color:var(--slate-600);margin-top:0.35rem;">
                    Relationship: ${escapeHtml(c.relationship)} &bull; Submitted ${formatRelativeTime(c.submittedAt)}
                    ${c.adminNote ? `<br/>Admin note: ${escapeHtml(c.adminNote)}` : ''}
                  </div>
                </div>
              `
            )
            .join('');

    container.innerHTML = `
      <div class="map-workspace" style="grid-template-columns: 1.25fr 0.9fr;">
        <div>
          <h2 style="margin-top:0;">My Submitted Reports (${data.complaints.length})</h2>
          <div id="userDashFeedback" hidden></div>
          ${complaintsHtml}
        </div>

        <div class="form-card" style="margin:0;">
          <h2 style="margin-top:0;">My Place Ownership Claims</h2>
          <p style="font-size:0.88rem;color:var(--slate-600);">
            Represent a venue? Submit an ownership claim below. Owner permissions unlock only after an administrator verifies and approves your request.
          </p>
          ${claimsHtml}
          <hr style="border:none;border-top:1px solid var(--border);margin:1rem 0;" />
          <h3 style="margin-top:0;">Request Place Ownership</h3>
          <form id="claimPlaceForm">
            <div class="form-group">
              <label for="claimPlaceSelect">Place</label>
              <select id="claimPlaceSelect" class="select-input">
                ${state.places.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join('')}
              </select>
            </div>
            <div class="form-group">
              <label for="claimRelationInput">Role / Relationship to Place</label>
              <input type="text" id="claimRelationInput" class="text-input" required placeholder="e.g., Station Manager" />
            </div>
            <div class="form-group">
              <label for="claimVerifInput">Verification Details</label>
              <input type="text" id="claimVerifInput" class="text-input" required placeholder="e.g., Official staff ID / authorization ref" />
            </div>
            <button type="submit" class="btn btn-primary btn-sm">Submit Ownership Claim</button>
          </form>
        </div>
      </div>
    `;

    container.querySelectorAll('[data-edit-my-report]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const rep = data.complaints.find((r) => r.id === btn.dataset.editMyReport);
        if (!rep) return;
        const card = container.querySelector(`[data-my-report="${rep.id}"]`);
        if (!card || card.querySelector('.inline-edit-form')) return;
        const form = document.createElement('form');
        form.className = 'inline-edit-form';
        form.style.cssText = 'margin-top:0.75rem;padding:0.75rem;background:var(--surface-subtle);border:1px solid var(--border-strong);border-radius:8px;';
        form.innerHTML = `
          <div class="form-group" style="margin-bottom:0.5rem;">
            <label style="font-size:0.82rem;">Edit Title</label>
            <input type="text" class="text-input" name="title" required minlength="5" value="${escapeHtml(rep.title)}" />
          </div>
          <div class="form-group" style="margin-bottom:0.5rem;">
            <label style="font-size:0.82rem;">Edit Description</label>
            <textarea class="textarea-input" name="description" rows="3" required minlength="10">${escapeHtml(rep.description)}</textarea>
          </div>
          <div style="display:flex;gap:0.5rem;">
            <button type="submit" class="btn btn-primary btn-sm">Save Changes</button>
            <button type="button" class="btn btn-outline btn-sm" data-cancel-edit>Cancel</button>
          </div>
        `;
        card.appendChild(form);
        form.querySelector('[data-cancel-edit]').addEventListener('click', () => form.remove());
        form.addEventListener('submit', async (e) => {
          e.preventDefault();
          const newTitle = form.elements.title.value.trim();
          const newDesc = form.elements.description.value.trim();
          const fb = document.getElementById('userDashFeedback');
          try {
            await api(`/api/complaints/${rep.id}`, {
              method: 'PATCH',
              body: JSON.stringify({ action: 'EDIT', title: newTitle, description: newDesc })
            });
            await refreshSessionAndPlaces();
            renderUserDashboard();
          } catch (err) {
            fb.hidden = false;
            fb.className = 'alert-banner alert-error';
            fb.textContent = err.message;
          }
        });
      });
    });

    container.querySelectorAll('[data-withdraw-my-report]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!window.confirm('Withdraw this report from the active public map? History will be preserved.')) return;
        try {
          await api(`/api/complaints/${btn.dataset.withdrawMyReport}`, {
            method: 'PATCH',
            body: JSON.stringify({ action: 'WITHDRAW' })
          });
          await refreshSessionAndPlaces();
          renderUserDashboard();
        } catch (err) {
          alert(err.message);
        }
      });
    });

    document.getElementById('claimPlaceForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fb = document.getElementById('userDashFeedback');
      try {
        await api('/api/ownership-claims', {
          method: 'POST',
          body: JSON.stringify({
            placeId: document.getElementById('claimPlaceSelect').value,
            relationship: document.getElementById('claimRelationInput').value.trim(),
            verificationInfo: document.getElementById('claimVerifInput').value.trim()
          })
        });
        renderUserDashboard();
      } catch (err) {
        fb.hidden = false;
        fb.className = 'alert-banner alert-error';
        fb.textContent = err.message;
      }
    });
  } catch (err) {
    container.innerHTML = `
      <div class="alert-banner alert-error">
        <strong>Unable to load Verify Queue:</strong> ${escapeHtml(err.message)}
        <div style="margin-top:0.5rem;">
          <button type="button" class="btn btn-outline btn-sm" id="retryVerifyQueueBtn">Retry</button>
        </div>
      </div>
    `;
    document.getElementById('retryVerifyQueueBtn')?.addEventListener('click', renderVerifyQueue);
  }
}

/* ============================================================
   Verified Place Owner Dashboard (Server-Enforced Scope)
   ============================================================ */
async function renderOwnerDashboard() {
  const subtitle = document.getElementById('ownerSubtitle');
  const container = document.getElementById('ownerDashboardContent');
  const user = state.currentUser;

  if (!user) {
    subtitle.textContent = 'Sign in with a verified owner account to manage your place(s).';
    container.innerHTML = `<div class="alert-banner alert-warning">Authentication required.</div>`;
    return;
  }

  container.innerHTML = `<p>Loading place-scoped owner dashboard...</p>`;
  try {
    const data = await api('/api/owner/dashboard');
    const ownedPlaces = data.ownedPlaces;
    const allScoped = data.complaints;
    if (state.ownerPlaceFilter !== 'ALL' && !ownedPlaces.some((p) => p.id === state.ownerPlaceFilter)) {
      state.ownerPlaceFilter = 'ALL';
    }
    const scopedReports = allScoped.filter(
      (r) => state.ownerPlaceFilter === 'ALL' || r.placeId === state.ownerPlaceFilter
    );

    const activeCount = scopedReports.filter((r) =>
      ['CONFIRMED_ACTIVE', 'OWNER_ACKNOWLEDGED', 'INVESTIGATING'].includes(r.effectiveStatus)
    ).length;
    const attentionCount = scopedReports.filter((r) =>
      ['NEW_UNVERIFIED', 'NEEDS_RECONFIRMATION', 'DISPUTED', 'RESOLUTION_SUBMITTED'].includes(r.effectiveStatus)
    ).length;
    const resolvedCount = scopedReports.filter((r) => r.effectiveStatus === 'RESOLVED').length;

    subtitle.textContent = `Signed in as ${user.name} — Managing ${ownedPlaces.length} verified place${ownedPlaces.length > 1 ? 's' : ''}`;

    container.innerHTML = `
      <div class="alert-banner alert-info">
        <strong>Place-Scoped Backend Security &amp; Resolution Rule:</strong>
        Complaints shown are strictly filtered on the server to ${ownedPlaces.map((p) => escapeHtml(p.name)).join(' & ')}.
        Owners cannot permanently delete reports; submitting <em>Resolution Submitted</em> moves the marker to Yellow until a visitor confirms <em>Barrier Cleared</em> or an Admin marks it Resolved.
      </div>

      <div class="dashboard-kpis">
        <div class="kpi-card">
          <span class="kpi-num">${ownedPlaces.length}</span>
          <span class="kpi-label">Verified Managed Places</span>
        </div>
        <div class="kpi-card">
          <span class="kpi-num" style="color:var(--red-text);">${activeCount}</span>
          <span class="kpi-label">Active Barriers</span>
        </div>
        <div class="kpi-card">
          <span class="kpi-num" style="color:var(--yellow-text);">${attentionCount}</span>
          <span class="kpi-label">Needs Attention / Pending</span>
        </div>
        <div class="kpi-card">
          <span class="kpi-num" style="color:var(--green-text);">${resolvedCount}</span>
          <span class="kpi-label">Resolved</span>
        </div>
      </div>

      <div class="toolbar-row" style="margin-bottom:1rem;">
        <div style="display:flex;align-items:center;gap:0.65rem;flex-wrap:wrap;">
          <label for="ownerPlaceFilterSelect" style="font-weight:700;font-size:0.9rem;">Filter by Owned Place:</label>
          <select id="ownerPlaceFilterSelect" class="select-input" style="width:auto;min-width:260px;">
            <option value="ALL">All My Verified Places (${ownedPlaces.length})</option>
            ${ownedPlaces.map((p) => `<option value="${p.id}">${escapeHtml(p.name)}</option>`).join('')}
          </select>
        </div>
        <span style="font-size:0.86rem;color:var(--slate-600);font-weight:600;">${scopedReports.length} complaint(s) shown</span>
      </div>

      <div>
        ${
          scopedReports.length === 0
            ? `<div class="alert-banner alert-info">No complaints recorded for the selected place.</div>`
            : scopedReports
                .map((rep) => {
                  const cat = getCategoryMeta(rep.category);
                  const effStatus = rep.effectiveStatus;
                  const fresh = rep.freshness;

                  return `
                    <article class="owner-complaint-row">
                      <div>
                        <div style="display:flex;flex-wrap:wrap;gap:0.45rem;align-items:center;margin-bottom:0.4rem;">
                          <span class="status-badge neutral">${escapeHtml(rep.placeName)}</span>
                          <span class="status-badge ${effStatus === 'RESOLVED' ? 'green' : ['CONFIRMED_ACTIVE', 'OWNER_ACKNOWLEDGED', 'INVESTIGATING'].includes(effStatus) ? 'red' : 'yellow'}">
                            ${escapeHtml(formatStatusLabel(effStatus))}
                          </span>
                        </div>

                        <h2 style="margin:0.3rem 0;font-size:1.1rem;">${cat.icon} ${escapeHtml(rep.title)}</h2>
                        <p style="margin:0 0 0.65rem;color:var(--slate-700);font-size:0.92rem;">${escapeHtml(rep.description)}</p>
                        ${rep.photoUrl ? `<img src="${escapeHtml(rep.photoUrl)}" alt="Complaint photo" class="report-photo" />` : ''}

                        <div class="report-signals">
                          <span class="signal-tag">${escapeHtml(formatVerificationLabel(rep))}</span>
                          <span class="signal-tag">Freshness: ${escapeHtml(fresh.label)} (${fresh.score}%)</span>
                          <span class="signal-tag">Submitted ${formatRelativeTime(rep.createdAt)}</span>
                        </div>

                        ${
                          rep.ownerResponse
                            ? `<div class="owner-response-box">
                                 <strong>Current Official Response:</strong> ${escapeHtml(rep.ownerResponse.text)}
                                 ${rep.ownerResponse.photoUrl ? `<img src="${escapeHtml(rep.ownerResponse.photoUrl)}" alt="Owner resolution evidence" class="report-photo" />` : ''}
                                 <div style="font-size:0.76rem;color:var(--slate-600);margin-top:0.2rem;">
                                   Stage: ${escapeHtml(rep.ownerResponse.handlingStage)} &bull; ${formatRelativeTime(rep.ownerResponse.updatedAt)}
                                 </div>
                               </div>`
                            : ''
                        }

                        <details class="history-details">
                          <summary>Audit &amp; Status History (${rep.history.length} events)</summary>
                          <ul class="history-list">
                            ${rep.history
                              .map(
                                (h) =>
                                  `<li><strong>${escapeHtml(h.action)}</strong> by ${escapeHtml(h.actor)} (${formatExactTime(h.time)})${h.note ? ` — ${escapeHtml(h.note)}` : ''}</li>`
                              )
                              .join('')}
                          </ul>
                        </details>
                      </div>

                      <div class="owner-controls-box">
                        <label for="status-${rep.id}" style="font-size:0.84rem;font-weight:700;">Update Handling Status</label>
                        <select id="status-${rep.id}" class="select-input">
                          <option value="OWNER_ACKNOWLEDGED" ${rep.status === 'OWNER_ACKNOWLEDGED' ? 'selected' : ''}>Owner Acknowledged</option>
                          <option value="INVESTIGATING" ${rep.status === 'INVESTIGATING' ? 'selected' : ''}>Investigating</option>
                          <option value="RESOLUTION_SUBMITTED" ${rep.status === 'RESOLUTION_SUBMITTED' ? 'selected' : ''}>Resolution Submitted (Awaiting Confirmation)</option>
                        </select>

                        <label for="resp-${rep.id}" style="font-size:0.84rem;font-weight:700;">Official Public Response</label>
                        <textarea id="resp-${rep.id}" class="textarea-input" rows="3" placeholder="Share repair progress, detour guidance, or resolution details...">${escapeHtml(rep.ownerResponse?.text || '')}</textarea>

                        <label for="owner-photo-${rep.id}" style="font-size:0.82rem;font-weight:700;">Optional Resolution Photo (PNG/JPG/WEBP)</label>
                        <input type="file" id="owner-photo-${rep.id}" accept="image/png, image/jpeg, image/webp" class="text-input" />

                        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
                          <button type="button" class="btn btn-primary btn-sm" data-save-owner-update="${rep.id}">
                            Save Status &amp; Response
                          </button>
                          <button type="button" class="btn btn-outline btn-sm" data-flag-moderation="${rep.id}">
                            Request Moderation
                          </button>
                        </div>
                        <div id="owner-feedback-${rep.id}" style="font-size:0.8rem;" aria-live="polite"></div>
                      </div>
                    </article>
                  `;
                })
                .join('')
        }
      </div>
    `;

    const filterSelect = document.getElementById('ownerPlaceFilterSelect');
    filterSelect.value = state.ownerPlaceFilter;
    filterSelect.addEventListener('change', () => {
      state.ownerPlaceFilter = filterSelect.value;
      renderOwnerDashboard();
    });

    container.querySelectorAll('[data-save-owner-update]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const rid = btn.dataset.saveOwnerUpdate;
        const msgEl = document.getElementById(`owner-feedback-${rid}`);
        try {
          const fileInput = document.getElementById(`owner-photo-${rid}`);
          const file = fileInput?.files?.[0];
          let photoDataUrl = null;
          if (file) {
            if (file.size > 3 * 1024 * 1024) throw new Error('Photo must be smaller than 3 MB.');
            photoDataUrl = await new Promise((resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result);
              reader.onerror = () => reject(new Error('Failed to read image file.'));
              reader.readAsDataURL(file);
            });
          }
          await api(`/api/owner/complaints/${rid}/respond`, {
            method: 'POST',
            body: JSON.stringify({
              status: document.getElementById(`status-${rid}`).value,
              responseText: document.getElementById(`resp-${rid}`).value.trim(),
              photoDataUrl
            })
          });
          await refreshSessionAndPlaces();
          await renderOwnerDashboard();
        } catch (err) {
          if (msgEl) {
            msgEl.style.color = 'var(--red-text)';
            msgEl.textContent = err.message;
          }
        }
      });
    });

    container.querySelectorAll('[data-flag-moderation]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const rid = btn.dataset.flagModeration;
        const reason = window.prompt('Reason for requesting administrator moderation review (e.g., spam, duplicate, personal info):');
        if (!reason || reason.trim().length < 5) return;
        const msgEl = document.getElementById(`owner-feedback-${rid}`);
        try {
          await api(`/api/owner/complaints/${rid}/moderation-request`, {
            method: 'POST',
            body: JSON.stringify({ reason: reason.trim() })
          });
          await renderOwnerDashboard();
        } catch (err) {
          if (msgEl) {
            msgEl.style.color = 'var(--red-text)';
            msgEl.textContent = err.message;
          }
        }
      });
    });
  } catch (err) {
    subtitle.textContent = 'Owner access restricted';
    container.innerHTML = `<div class="alert-banner alert-warning">${escapeHtml(err.message)}</div>`;
  }
}

/* ============================================================
   Platform Admin Dashboard
   ============================================================ */
async function renderAdminDashboard() {
  const container = document.getElementById('adminDashboardContent');
  container.innerHTML = `<p>Loading administrator panel...</p>`;
  try {
    const data = await api('/api/admin/dashboard');

    container.innerHTML = `
      <div class="dashboard-kpis">
        <div class="kpi-card"><span class="kpi-num">${data.counts.users}</span><span class="kpi-label">Registered Accounts</span></div>
        <div class="kpi-card"><span class="kpi-num">${data.counts.places}</span><span class="kpi-label">Public Places</span></div>
        <div class="kpi-card"><span class="kpi-num" style="color:var(--yellow-text);">${data.counts.pendingClaims}</span><span class="kpi-label">Pending Ownership Claims</span></div>
        <div class="kpi-card"><span class="kpi-num" style="color:var(--red-text);">${data.counts.pendingModeration}</span><span class="kpi-label">Pending Moderation Flags</span></div>
      </div>

      <div class="form-card" style="max-width:none;margin-bottom:1.25rem;">
        <h2 style="margin-top:0;">Place Ownership Claims (${data.claims.length})</h2>
        <table class="data-table">
          <thead>
            <tr>
              <th>Applicant</th>
              <th>Place</th>
              <th>Verification Info</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${data.claims
              .map(
                (c) => `
                  <tr>
                    <td><strong>${escapeHtml(c.userName)}</strong><br/><small>${escapeHtml(c.userEmail)}</small></td>
                    <td>${escapeHtml(c.placeName)}<br/><small>${escapeHtml(c.relationship)}</small></td>
                    <td>${escapeHtml(c.verificationInfo)}</td>
                    <td><span class="status-badge ${c.verificationStatus === 'APPROVED' ? 'green' : c.verificationStatus === 'REJECTED' ? 'red' : 'yellow'}">${escapeHtml(c.verificationStatus)}</span></td>
                    <td>
                      ${
                        c.verificationStatus === 'PENDING'
                          ? `<button type="button" class="btn btn-teal btn-sm" data-claim-decision="APPROVED" data-claim-id="${c.id}">Approve</button>
                             <button type="button" class="btn btn-outline btn-sm" data-claim-decision="REJECTED" data-claim-id="${c.id}">Reject</button>`
                          : `<small>${escapeHtml(c.adminNote || 'Reviewed')}</small>`
                      }
                    </td>
                  </tr>
                `
              )
              .join('')}
          </tbody>
        </table>
      </div>

      <div class="form-card" style="max-width:none;margin-bottom:1.25rem;">
        <h2 style="margin-top:0;">Moderation Requests &amp; Flags (${data.moderationRequests.length})</h2>
        ${
          data.moderationRequests.length === 0
            ? `<p style="color:var(--slate-600);">No moderation requests logged yet.</p>`
            : `<table class="data-table">
                 <thead><tr><th>Report</th><th>Requested By</th><th>Reason</th><th>Status</th><th>Action</th></tr></thead>
                 <tbody>
                   ${data.moderationRequests
                     .map(
                       (m) => `
                         <tr>
                           <td><strong>${escapeHtml(m.complaintTitle)}</strong><br/><small>${escapeHtml(m.placeName)}</small></td>
                           <td>${escapeHtml(m.requesterName)}</td>
                           <td>${escapeHtml(m.reason)}</td>
                           <td><span class="status-badge neutral">${escapeHtml(m.status)}</span></td>
                           <td>
                             ${
                               m.status === 'PENDING'
                                 ? `<button type="button" class="btn btn-primary btn-sm" data-mod-decision="MARK_RESOLVED" data-mod-id="${m.id}">Resolve</button>
                                    <button type="button" class="btn btn-outline btn-sm" data-mod-decision="HIDE_COMPLAINT" data-mod-id="${m.id}">Hide</button>
                                    <button type="button" class="btn btn-outline btn-sm" data-mod-decision="DISMISS" data-mod-id="${m.id}">Dismiss</button>`
                                 : `<small>${escapeHtml(m.reviewNote || 'Reviewed')}</small>`
                             }
                           </td>
                         </tr>
                       `
                     )
                     .join('')}
                 </tbody>
               </table>`
        }
      </div>

      <div class="form-card" style="max-width:none;margin-bottom:1.25rem;">
        <h2 style="margin-top:0;">Add New Public Place</h2>
        <div id="adminPlaceFeedback" hidden></div>
        <form id="adminAddPlaceForm" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:0.75rem;align-items:end;">
          <div>
            <label for="newPlaceName" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Place Name</label>
            <input type="text" id="newPlaceName" class="text-input" required placeholder="e.g., Indiranagar Metro Station" />
          </div>
          <div>
            <label for="newPlaceAddress" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Address</label>
            <input type="text" id="newPlaceAddress" class="text-input" required placeholder="100 Feet Rd, Bengaluru" />
          </div>
          <div>
            <label for="newPlaceCategory" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Category</label>
            <select id="newPlaceCategory" class="select-input">
              ${state.config.placeCategories.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('')}
            </select>
          </div>
          <div>
            <label for="newPlaceLat" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Latitude</label>
            <input type="number" step="any" id="newPlaceLat" class="text-input" required placeholder="12.9784" />
          </div>
          <div>
            <label for="newPlaceLng" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Longitude</label>
            <input type="number" step="any" id="newPlaceLng" class="text-input" required placeholder="77.6408" />
          </div>
          <div>
            <button type="submit" class="btn btn-teal" style="width:100%;">Add Place</button>
          </div>
        </form>
      </div>

      <div class="form-card" style="max-width:none;margin-bottom:1.25rem;">
        <h2 style="margin-top:0;">User Accounts (${data.users.length})</h2>
        <table class="data-table">
          <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>
            ${data.users
              .map(
                (u) => `
                  <tr>
                    <td><strong>${escapeHtml(u.name)}</strong></td>
                    <td>${escapeHtml(u.email)}</td>
                    <td><code>${escapeHtml(u.role)}</code></td>
                    <td><span class="status-badge ${u.accountStatus === 'ACTIVE' ? 'green' : 'red'}">${escapeHtml(u.accountStatus)}</span></td>
                    <td>
                      ${
                        u.id === state.currentUser?.id
                          ? `<small>Current Admin</small>`
                          : `<button type="button" class="btn btn-outline btn-sm" data-toggle-user="${u.id}" data-next-status="${u.accountStatus === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE'}">
                               ${u.accountStatus === 'ACTIVE' ? 'Suspend' : 'Reactivate'}
                             </button>`
                      }
                    </td>
                  </tr>
                `
              )
              .join('')}
          </tbody>
        </table>
      </div>

      <div class="form-card" style="max-width:none;margin-bottom:1.25rem;">
        <h2 style="margin-top:0;">Freshness Engine Thresholds</h2>
        <p style="font-size:0.86rem;color:var(--slate-600);margin-top:0;">
          Configure decay half-life and reconfirmation/expiry windows globally (<code>F = 100 &times; 2^(-t/H)</code>).
        </p>
        <div id="adminSettingsFeedback" hidden></div>
        <form id="adminSettingsForm" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0.75rem;align-items:end;">
          <div>
            <label for="setHalfLife" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Half-Life H (hours)</label>
            <input type="number" step="0.5" min="0.5" id="setHalfLife" class="text-input" value="${state.config.freshnessHalfLifeHours}" required />
          </div>
          <div>
            <label for="setReconfirm" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Needs Reconfirmation (hrs)</label>
            <input type="number" step="0.5" min="0.5" id="setReconfirm" class="text-input" value="${state.config.reconfirmThresholdHours}" required />
          </div>
          <div>
            <label for="setExpire" style="font-size:0.84rem;font-weight:700;display:block;margin-bottom:0.25rem;">Expire After (hrs)</label>
            <input type="number" step="1" min="1" id="setExpire" class="text-input" value="${state.config.expireThresholdHours}" required />
          </div>
          <div>
            <button type="submit" class="btn btn-primary" style="width:100%;">Update Thresholds</button>
          </div>
        </form>
      </div>

      <div class="form-card" style="max-width:none;">
        <h2 style="margin-top:0;">Platform Audit Log (Latest ${data.auditLogs.length})</h2>
        ${
          data.auditLogs.length === 0
            ? `<p style="color:var(--slate-600);">No admin or flag audit events recorded yet.</p>`
            : `<table class="data-table">
                 <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
                 <tbody>
                   ${data.auditLogs
                     .map(
                       (a) => `
                         <tr>
                           <td>${formatExactTime(a.createdAt)}</td>
                           <td>${escapeHtml(a.actorName)}</td>
                           <td><code>${escapeHtml(a.action)}</code></td>
                           <td>${escapeHtml(a.targetType)} (${escapeHtml(a.targetId)})</td>
                           <td>${escapeHtml(a.details)}</td>
                         </tr>
                       `
                     )
                     .join('')}
                 </tbody>
               </table>`
        }
      </div>
    `;

    container.querySelectorAll('[data-claim-decision]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const note = window.prompt(`Optional admin note for ${btn.dataset.claimDecision}:`, '') || '';
        await api(`/api/admin/claims/${btn.dataset.claimId}/review`, {
          method: 'POST',
          body: JSON.stringify({ decision: btn.dataset.claimDecision, note })
        });
        await refreshSessionAndPlaces();
        renderAdminDashboard();
      });
    });

    container.querySelectorAll('[data-mod-decision]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const note = window.prompt(`Optional review note for ${btn.dataset.modDecision}:`, '') || '';
        await api(`/api/admin/moderation/${btn.dataset.modId}/review`, {
          method: 'POST',
          body: JSON.stringify({ decision: btn.dataset.modDecision, note })
        });
        await refreshSessionAndPlaces();
        renderAdminDashboard();
      });
    });

    document.getElementById('adminAddPlaceForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const fb = document.getElementById('adminPlaceFeedback');
      try {
        await api('/api/admin/places', {
          method: 'POST',
          body: JSON.stringify({
            name: document.getElementById('newPlaceName').value.trim(),
            address: document.getElementById('newPlaceAddress').value.trim(),
            category: document.getElementById('newPlaceCategory').value,
            lat: parseFloat(document.getElementById('newPlaceLat').value),
            lng: parseFloat(document.getElementById('newPlaceLng').value)
          })
        });
        await refreshSessionAndPlaces();
        renderAdminDashboard();
      } catch (err) {
        fb.hidden = false;
        fb.className = 'alert-banner alert-error';
        fb.textContent = err.message;
      }
    });

    container.querySelectorAll('[data-toggle-user]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await api(`/api/admin/users/${btn.dataset.toggleUser}/status`, {
          method: 'POST',
          body: JSON.stringify({ accountStatus: btn.dataset.nextStatus })
        });
        renderAdminDashboard();
      });
    });

    document.getElementById('adminSettingsForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const fb = document.getElementById('adminSettingsFeedback');
      try {
        await api('/api/admin/settings', {
          method: 'POST',
          body: JSON.stringify({
            halfLifeHours: parseFloat(document.getElementById('setHalfLife').value),
            reconfirmHours: parseFloat(document.getElementById('setReconfirm').value),
            expireHours: parseFloat(document.getElementById('setExpire').value)
          })
        });
        state.config = await api('/api/config');
        await refreshSessionAndPlaces();
        renderAdminDashboard();
      } catch (err) {
        fb.hidden = false;
        fb.className = 'alert-banner alert-error';
        fb.textContent = err.message;
      }
    });
  } catch (err) {
    container.innerHTML = `
      <div class="alert-banner alert-error">
        <strong>Unable to load Verify Queue:</strong> ${escapeHtml(err.message)}
        <div style="margin-top:0.5rem;">
          <button type="button" class="btn btn-outline btn-sm" id="retryVerifyQueueBtn">Retry</button>
        </div>
      </div>
    `;
    document.getElementById('retryVerifyQueueBtn')?.addEventListener('click', renderVerifyQueue);
  }
}

async function renderVerifyQueue() {
  const container = document.getElementById('verifyQueueContent');
  container.innerHTML = `<p>Loading reports needing verification...</p>`;
  try {
    const data = await api('/api/verify-queue');
    const queue = data.queue || [];
    if (queue.length === 0) {
      container.innerHTML = `
        <div class="alert-banner alert-success">
          <strong>All caught up!</strong> No reports are currently awaiting verification, reconfirmation, or dispute resolution.
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div style="margin-bottom:0.85rem;font-size:0.9rem;color:var(--slate-600);font-weight:600;">
        Showing ${queue.length} report${queue.length === 1 ? '' : 's'} needing verification or reconfirmation
      </div>
      <div id="verifyQueueFeedback" hidden></div>
      <div class="place-list">
        ${queue
          .map((rep) => {
            const cat = getCategoryMeta(rep.category);
            const confirmBtn = getConfirmButtonState(rep, state.currentUser);
            const alreadyDisputed = Boolean(state.currentUser && rep.disputes.includes(state.currentUser.id));
            return `
              <article class="report-card">
                <div class="report-card-top">
                  <div>
                    <strong>${escapeHtml(rep.placeName)}</strong> &bull;
                    <span style="color:var(--slate-600);font-size:0.84rem;">${cat.icon} ${escapeHtml(cat.label)}</span>
                    ${rep.placeAddress ? `<div style="font-size:0.78rem;color:var(--slate-500);">${escapeHtml(rep.placeAddress)}</div>` : ''}
                  </div>
                  <span class="status-badge yellow">${escapeHtml(formatStatusLabel(rep.effectiveStatus))}</span>
                </div>
                <h2 class="report-title">${escapeHtml(rep.title)}</h2>
                <p class="report-desc">${escapeHtml(rep.description)}</p>
                ${rep.photoUrl ? `<img src="${escapeHtml(rep.photoUrl)}" alt="Supporting barrier photo" class="report-photo" />` : ''}
                <div class="report-signals">
                  <span class="signal-tag ${rep.freshness.tier === 'fresh' ? 'fresh' : 'stale'}">
                    Freshness: ${escapeHtml(rep.freshness.label)} (${rep.freshness.score}%)
                  </span>
                  <span class="signal-tag">${escapeHtml(formatVerificationLabel(rep))}</span>
                  <span class="signal-tag">Last confirmed: ${formatRelativeTime(rep.lastConfirmedAt)}</span>
                </div>
                <div class="report-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-q-action="CONFIRM" data-q-id="${rep.id}" ${confirmBtn.disabled ? 'disabled' : ''}>
                    ${escapeHtml(confirmBtn.label)}
                  </button>
                  <button type="button" class="btn btn-teal btn-sm" data-q-action="CLEAR" data-q-id="${rep.id}">
                    Barrier Cleared
                  </button>
                  <button type="button" class="btn btn-outline btn-sm" data-q-action="DISPUTE" data-q-id="${rep.id}" ${alreadyDisputed ? 'disabled' : ''}>
                    ${alreadyDisputed ? 'Disputed by You' : 'Dispute'}
                  </button>
                  <button type="button" class="btn btn-outline btn-sm" data-q-map="${rep.placeId}">
                    Show on Map
                  </button>
                </div>
              </article>
            `;
          })
          .join('')}
      </div>
    `;

    container.querySelectorAll('[data-q-action]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!state.currentUser) {
          openAuthModal('login');
          return;
        }
        const fb = document.getElementById('verifyQueueFeedback');
        try {
          await api(`/api/complaints/${btn.dataset.qId}/verify`, {
            method: 'POST',
            body: JSON.stringify({ action: btn.dataset.qAction })
          });
          await refreshSessionAndPlaces();
          renderVerifyQueue();
        } catch (err) {
          fb.hidden = false;
          fb.className = 'alert-banner alert-error';
          fb.textContent = err.message;
        }
      });
    });

    container.querySelectorAll('[data-q-map]').forEach((btn) => {
      btn.addEventListener('click', () => {
        navigateTo('map', { placeId: btn.dataset.qMap, focusSelected: true });
      });
    });
  } catch (err) {
    container.innerHTML = `
      <div class="alert-banner alert-error">
        <strong>Unable to load Verify Queue:</strong> ${escapeHtml(err.message)}
        <div style="margin-top:0.5rem;">
          <button type="button" class="btn btn-outline btn-sm" id="retryVerifyQueueBtn">Retry</button>
        </div>
      </div>
    `;
    document.getElementById('retryVerifyQueueBtn')?.addEventListener('click', renderVerifyQueue);
  }
}

async function renderAboutAnalytics() {
  const box = document.getElementById('analyticsSummary');
  if (!box) return;
  try {
    const data = await api('/api/analytics');
    const maxCat = Math.max(1, ...(data.byCategory.map((c) => c.count)));
    box.innerHTML = `
      <h2 style="margin-top:0;">Live Barrier Analytics (SQLite)</h2>
      <div class="dashboard-kpis" style="margin-bottom:1rem;">
        <div class="kpi-card"><span class="kpi-num">${data.totalComplaints}</span><span class="kpi-label">Total Reports</span></div>
        <div class="kpi-card"><span class="kpi-num" style="color:var(--red-text);">${data.byStatus.ACTIVE}</span><span class="kpi-label">Active Confirmed</span></div>
        <div class="kpi-card"><span class="kpi-num" style="color:var(--yellow-text);">${data.byStatus.ATTENTION}</span><span class="kpi-label">Needs Attention</span></div>
        <div class="kpi-card"><span class="kpi-num" style="color:var(--green-text);">${data.byStatus.RESOLVED}</span><span class="kpi-label">Resolved</span></div>
      </div>
      <h3>Reports by Barrier Category</h3>
      ${data.byCategory
        .map((c) => {
          const meta = getCategoryMeta(c.category);
          const pct = Math.round((c.count / maxCat) * 100);
          return `
            <div style="margin-bottom:0.55rem;">
              <div style="display:flex;justify-content:space-between;font-size:0.86rem;font-weight:600;">
                <span>${meta.icon} ${escapeHtml(meta.label)}</span>
                <span>${c.count}</span>
              </div>
              <div style="height:8px;background:var(--surface-subtle);border-radius:999px;overflow:hidden;margin-top:0.2rem;">
                <div style="height:100%;width:${pct}%;background:var(--blue);"></div>
              </div>
            </div>
          `;
        })
        .join('')}
    `;
  } catch {
    box.innerHTML = '';
  }
}

/* ============================================================
   Initialization
   ============================================================ */
async function init() {
  const cfg = await api('/api/config');
  state.config = cfg;

  const catFilter = document.getElementById('categoryFilterSelect');
  catFilter.innerHTML =
    `<option value="ALL">All Place Categories</option>` +
    cfg.placeCategories.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');

  document.addEventListener('click', (e) => {
    const navBtn = e.target.closest('[data-nav]');
    if (navBtn) navigateTo(navBtn.dataset.nav);
    if (!e.target.closest('.notif-wrap')) {
      const dd = document.getElementById('notifDropdown');
      if (dd) dd.hidden = true;
    }
  });

  document.getElementById('heroSignInBtn')?.addEventListener('click', () => openAuthModal('login'));

  const mobileBtn = document.getElementById('mobileMenuToggle');
  const mainNav = document.getElementById('mainNav');
  mobileBtn.addEventListener('click', () => {
    const isOpen = mainNav.classList.toggle('open');
    mobileBtn.setAttribute('aria-expanded', String(isOpen));
  });

  document.getElementById('resetDemoBtn').addEventListener('click', async () => {
    await api('/api/demo/reset', { method: 'POST', body: '{}' });
    await refreshSessionAndPlaces();
    renderCurrentView();
  });

  document.getElementById('mapSearchInput').addEventListener('input', (e) => {
    state.mapSearchQuery = e.target.value;
    renderMapAndPanel();
  });

  document.getElementById('geocodeBtn').addEventListener('click', async () => {
    const q = document.getElementById('mapSearchInput').value.trim();
    const notice = document.getElementById('geocodeNotice');
    if (q.length < 3) {
      notice.hidden = false;
      notice.className = 'alert-banner alert-warning';
      notice.textContent = 'Enter at least 3 characters in the search bar to look up a location via OpenStreetMap.';
      return;
    }
    try {
      const res = await api(`/api/geocode?q=${encodeURIComponent(q)}`);
      if (!res.results || res.results.length === 0) {
        notice.hidden = false;
        notice.className = 'alert-banner alert-warning';
        notice.textContent = `No OpenStreetMap matches found for "${q}".`;
        return;
      }
      const first = res.results[0];
      notice.hidden = false;
      notice.className = 'alert-banner alert-info';
      notice.textContent = `Centered map on OSM result: ${first.displayName} (Note: only seeded demo places carry AccessPulse reports).`;
      if (state.leafletMap && !state.useFallbackMap) {
        state.leafletMap.setView([first.lat, first.lng], 15, { animate: true });
      }
    } catch (err) {
      notice.hidden = false;
      notice.className = 'alert-banner alert-warning';
      notice.textContent = err.message;
    }
  });

  catFilter.addEventListener('change', (e) => {
    state.categoryFilter = e.target.value;
    renderMapAndPanel();
  });

  document.querySelectorAll('[data-status-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-status-filter]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.statusFilter = btn.dataset.statusFilter;
      renderMapAndPanel();
    });
  });

  document.getElementById('toggleListMobileBtn').addEventListener('click', () => {
    state.sidePanelMode = state.sidePanelMode === 'list' ? 'details' : 'list';
    renderMapAndPanel();
  });

  document.getElementById('resetMapZoomBtn').addEventListener('click', () => {
    if (state.leafletMap && !state.useFallbackMap) {
      state.leafletMap.setView([12.978, 77.591], 13, { animate: true });
    }
  });

  setupAuthModal();
  setupHeroSearch();
  setupReportForm();
  await refreshSessionAndPlaces();
}

document.addEventListener('DOMContentLoaded', init);
