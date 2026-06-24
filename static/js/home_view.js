// home_view.js — Floor plan drag & drop + toggle

function switchFloor(fid, btn) {
  document.querySelectorAll('.floor-view').forEach(v=>v.style.display='none');
  document.querySelectorAll('.floor-tab').forEach(b=>b.classList.remove('active'));
  const el = document.getElementById('fv-'+fid);
  if(el) el.style.display='block';
  btn.classList.add('active');
}

async function fpToggle(event, id) {
  event.stopPropagation();
  const el = document.getElementById('fp-'+id);
  if(!el || el.classList.contains('dragging')) return;
  el.style.opacity = '.5';
  try {
    const r = await fetch('/api/toggle/'+id, {method:'POST'});
    const d = await r.json();
    applyFpState(d.device_id, d.status);
    showToast(d.device_name+' '+d.status+(d.relay?' (ESP32 '+d.relay+')':''), d.status==='ON'?'on':'off');
  } catch(e) { showToast('Toggle error','err'); }
  finally { el.style.opacity=''; }
}

function applyFpState(id, status) {
  const el  = document.getElementById('fp-'+id);
  const pts = document.getElementById('fpts-'+id);
  if(!el) return;
  const isOn = status === 'ON';
  el.classList.toggle('on', isOn);
  if(pts) { pts.textContent = status; pts.className = 'tt-stat'; }
  const rb = el.closest('.fp-canvas')?.querySelector('.room-boundary');
  if(rb) {
    const roomHasOn = el.closest('.fp-canvas')?.querySelectorAll('.cd.on').length > 0;
    rb.classList.toggle('has-on', roomHasOn);
  }
}

async function toggleAll(roomId, state) {
  const cards = document.querySelectorAll(`.cd[data-room="${roomId}"]`);
  for(const c of cards) {
    const id = c.getAttribute('data-id');
    if(!id) continue;
    try {
      const r = await fetch('/api/toggle/'+id, {method:'POST'});
      const d = await r.json();
      if(d.status !== state) applyFpState(parseInt(id), d.status);
    } catch(e) {}
  }
  showToast('Room → ALL '+state, state==='ON'?'on':'off');
}

// ── Drag & Drop ───────────────────────────────────────────────────────────────
let dragging=null, offsetX=0, offsetY=0;

document.addEventListener('mousedown', e => {
  const card = e.target.closest('.cd');
  if(!card || e.button !== 0) return;
  dragging = card;
  card.classList.add('dragging');
  card.style.transition = 'none';
  const rect   = card.getBoundingClientRect();
  offsetX = e.clientX - (rect.left + rect.width/2);
  offsetY = e.clientY - (rect.top  + rect.height/2);
});

document.addEventListener('mousemove', e => {
  if(!dragging) return;
  const canvas = dragging.closest('.fp-canvas');
  if(!canvas) return;
  const cr   = canvas.getBoundingClientRect();
  const x    = ((e.clientX - offsetX - cr.left) / cr.width)  * 100;
  const y    = ((e.clientY - offsetY - cr.top)  / cr.height) * 100;
  const cx   = Math.min(Math.max(x, 5), 95);
  const cy   = Math.min(Math.max(y, 5), 95);
  dragging.style.left = cx+'%';
  dragging.style.top  = cy+'%';
});

document.addEventListener('mouseup', async () => {
  if(!dragging) return;
  const card = dragging;
  const id   = parseInt(card.getAttribute('data-id'));
  const x    = parseFloat(card.style.left);
  const y    = parseFloat(card.style.top);
  card.classList.remove('dragging');
  card.style.transition = '';
  dragging = null;
  if(!isNaN(x) && !isNaN(y)) {
    try {
      await fetch('/api/device/position/'+id, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({x,y})});
    } catch(e) {}
  }
});

// SocketIO live updates on floor plan
socketio.on('device_update', d => {
  applyFpState(d.device_id, d.status);
  const valEl = document.getElementById('fpval-'+d.device_id);
  if(valEl && d.current_value) valEl.textContent = d.current_value;
});

// Show first floor on load
document.addEventListener('DOMContentLoaded', () => {
  const firstFloor = document.querySelector('.floor-view');
  const firstTab   = document.querySelector('.floor-tab');
  if(firstFloor) firstFloor.style.display='block';
  if(firstTab)   firstTab.classList.add('active');
  document.querySelectorAll('.floor-view:not(:first-child)').forEach(v=>v.style.display='none');
  // Mark rooms with ON devices
  document.querySelectorAll('.fp-canvas').forEach(canvas=>{
    const rb = canvas.querySelector('.room-boundary');
    if(rb && canvas.querySelectorAll('.cd.on').length>0) rb.classList.add('has-on');
  });
});
