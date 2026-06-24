// socket.js — Socket.IO wrapper shared across all pages
const socketio = io({ transports: ['websocket','polling'] });

socketio.on('connect',    () => console.log('[WS] Connected'));
socketio.on('disconnect', () => console.log('[WS] Disconnected'));

// Power meter (navbar)
socketio.on('power_update', d => {
  const el = document.getElementById('liveWatts');
  const pm = document.getElementById('livePowerMeter');
  if(el) el.textContent = d.watts.toFixed(1) + ' W';
  if(pm) pm.style.display = 'flex';
});

// Hazard update (navbar badge)
socketio.on('hazard_update', d => {
  const badge = document.getElementById('navHazardBadge');
  if(badge) {
    badge.textContent = d.level + ' · ' + d.risk + '%';
    badge.className = 'hazard-badge ' + d.level;
  }
});

// ── Toast utility (global) ────────────────────────────────────────────────
function showToast(msg, type = 'info', duration = 3000) {
  const container = document.getElementById('toast');
  if(!container) return;
  const el = document.createElement('div');
  const icons = { on:'✅', off:'💤', err:'❌', info:'💬', warn:'⚠️' };
  el.className = `toast-item ${type}`;
  el.innerHTML = `<span>${icons[type]||'💬'}</span><span>${msg}</span>`;
  container.appendChild(el);
  setTimeout(() => {
    el.style.animation = 'slideOutRight .3s ease forwards';
    setTimeout(() => el.remove(), 300);
  }, duration);
}

// ── Modal helpers ─────────────────────────────────────────────────────────
function openModal(id)  { const m = document.getElementById(id); if(m) { m.style.display='flex'; m.classList.add('open'); } }
function closeModal(id) { const m = document.getElementById(id); if(m) { m.style.display='none'; m.classList.remove('open'); } }

// ── Global escape to close modals ─────────────────────────────────────────
document.addEventListener('keydown', e => {
  if(e.key === 'Escape') document.querySelectorAll('.modal-overlay.open').forEach(m => { m.style.display='none'; m.classList.remove('open'); });
  if((e.ctrlKey||e.metaKey) && e.key === 'k') { e.preventDefault(); const o = document.getElementById('cmdOverlay'); if(o) { o.style.display='flex'; setTimeout(()=>document.getElementById('cmdInput')?.focus(), 50); } }
});
