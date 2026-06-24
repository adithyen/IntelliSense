// control.js — Device Control Panel interactions

function showRoom(panelId, btn) {
  document.querySelectorAll('.room-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.room-link').forEach(b => b.classList.remove('active'));
  document.getElementById(panelId).classList.add('active');
  btn.classList.add('active');
}

function refreshLiveStats() {
  const total = document.querySelectorAll('.device-card').length;
  const on    = document.querySelectorAll('.device-card.on').length;
  document.getElementById('ls-total').textContent = total;
  document.getElementById('ls-on').textContent    = on;
  document.querySelectorAll('.room-panel').forEach(panel => {
    const rid   = panel.id.replace('rp-','');
    const cards = panel.querySelectorAll('.device-card');
    const onC   = panel.querySelectorAll('.device-card.on');
    const rcEl  = document.getElementById('rc-'+rid);
    const ronEl = document.getElementById('ron-'+rid);
    const ronVal= document.getElementById('ronval-'+rid);
    if(rcEl)  rcEl.textContent = cards.length;
    if(ronEl && ronVal) { ronVal.textContent = onC.length; ronEl.style.display = onC.length>0?'inline-flex':'none'; }
    const statEl = document.getElementById('rstat-'+rid);
    if(statEl) statEl.textContent = cards.length+' device'+(cards.length!==1?'s':'');
  });
}

async function toggleDev(id) {
  const card = document.getElementById('dc-'+id);
  if(!card) return;
  card.style.pointerEvents = 'none'; card.style.opacity = '.6';
  try {
    const r = await fetch('/api/toggle/'+id, {method:'POST'});
    const d = await r.json();
    if(d.error) { showToast(d.error,'err'); return; }
    applyToggle(d.device_id, d.status);
    const msg = d.relay ? ` (→ ESP32 ${d.relay})` : '';
    showToast(d.device_name+' '+d.status+msg, d.status==='ON'?'on':'off');
  } catch(e) { showToast('Network error','err'); }
  finally { card.style.pointerEvents=''; card.style.opacity=''; }
}

function applyToggle(id, status) {
  const card = document.getElementById('dc-'+id);
  if(!card) return;
  const isOn = status==='ON';
  card.classList.toggle('on', isOn);
  card.querySelector('.toggle-label').textContent = status;
  refreshLiveStats();
}

async function deleteDev(id) {
  if(!confirm('Permanently remove this device?')) return;
  const r = await fetch('/api/device/delete/'+id, {method:'DELETE'});
  const d = await r.json();
  if(d.success) { document.getElementById('dc-'+id)?.remove(); refreshLiveStats(); showToast('Device removed','off'); }
  else showToast(d.error,'err');
}

async function addDevice() {
  const name  = document.getElementById('devName').value.trim();
  const room  = document.getElementById('devRoom');
  const type  = document.getElementById('devType');
  const relay = document.getElementById('devRelay');
  const r     = await fetch('/api/device/add', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({name, room_id:room.value, type_id:type.value, relay_channel:relay.value||null})
  });
  const d = await r.json();
  if(d.success) { closeModal('addDeviceModal'); showToast('Device deployed!','on'); setTimeout(()=>location.reload(),800); }
  else showToast(d.error,'err');
}

window.openEditDev = (id, name, roomId) => {
  document.getElementById('editDevId').value = id;
  document.getElementById('editDevName').value = name;
  document.getElementById('editDevRoom').value = roomId;
  openModal('editDeviceModal');
};

window.updateDevice = async () => {
  const id   = document.getElementById('editDevId').value;
  const name = document.getElementById('editDevName').value.trim();
  const room = document.getElementById('editDevRoom');
  const type = document.getElementById('editDevType');
  const r = await fetch('/api/device/update/'+id, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({name, room_id:room.value, device_type_id:type.value})
  });
  const d = await r.json();
  if(d.success) { closeModal('editDeviceModal'); showToast('Updated','on'); setTimeout(()=>location.reload(),800); }
  else showToast(d.error,'err');
};

async function addRoom() {
  const name    = document.getElementById('roomName').value.trim();
  const floorEl = document.getElementById('roomFloor');
  const r = await fetch('/api/room/add', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,floor_id:floorEl.value})});
  const d = await r.json();
  if(d.success) { closeModal('addRoomModal'); showToast('Zone created','on'); setTimeout(()=>location.reload(),800); }
}
async function addFloor() {
  const name = document.getElementById('floorName').value.trim();
  const r = await fetch('/api/floor/add', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
  const d = await r.json();
  if(d.success) { closeModal('addFloorModal'); showToast('Floor built','on'); setTimeout(()=>location.reload(),800); }
}

// ── Device Settings Modal ─────────────────────────────────────────────────
let currentSetId = null, currentPayload = {};

function openSettings(id, type, settings, name) {
  currentSetId = id; currentPayload = {...settings};
  document.getElementById('setDevTitle').textContent = name+' Properties';
  const c = document.getElementById('settingsContainer');

  const range = (key,label,min,max,val,unit) =>
    `<div class="form-group"><label class="form-label" style="display:flex;justify-content:space-between;">${label}<span id="${key}Val" style="color:var(--accent);">${val}${unit}</span></label>
     <input type="range" class="setting-range" min="${min}" max="${max}" value="${val}" oninput="document.getElementById('${key}Val').textContent=this.value+'${unit}';currentPayload.${key}=this.value;"></div>`;

  const modes = (key,label,opts,active) =>
    `<div class="form-group"><label class="form-label">${label}</label><div style="display:flex;gap:8px;flex-wrap:wrap;">
     ${opts.map(m=>`<button class="mode-btn ${active===m?'active':''}" onclick="setOpt('${key}','${m}');this.closest('[data-grp]')?.querySelectorAll('.mode-btn').forEach(b=>b.classList.remove('active'));this.classList.add('active');">${m.toUpperCase()}</button>`).join('')}</div></div>`;

  const toggle = (key,label,active) =>
    `<div class="s-row"><div style="font-size:13px;font-weight:700;">${label}</div>
     <button class="prop-toggle ${active==='on'?'on':''}" onclick="const v=this.classList.toggle('on')?'on':'off';setOpt('${key}',v);this.textContent=v.toUpperCase();">${(active||'off').toUpperCase()}</button></div>`;

  let html = '';
  if(type.includes('light')||type.includes('lamp'))       { html+=range('brightness','Intensity',1,100,settings.brightness||80,'%'); html+=modes('light_mode','Preset',['normal','night','party','focus'],settings.light_mode||'normal'); }
  else if(type.includes('fan'))                           { html+=range('speed','Speed',1,5,settings.speed||3,''); html+=toggle('oscillation','Oscillation',settings.oscillation); }
  else if(type.includes('ac')||type.includes('thermostat')){ html+=range('temp','Target Temp',16,30,settings.temp||22,'°C'); html+=modes('ac_mode','Mode',['cool','heat','fan','dry','auto'],settings.ac_mode||'cool'); }
  else if(type.includes('tv'))                            { html+=range('volume','Volume',0,100,settings.volume||50,'%'); html+=modes('tv_input','Input',['smart','hdmi 1','hdmi 2','av'],settings.tv_input||'smart'); }
  else if(type.includes('speaker'))                       { html+=range('volume','Volume',0,100,settings.volume||60,'%'); html+=modes('eq_mode','EQ',['normal','bass boost','movie','music'],settings.eq_mode||'normal'); }
  else if(type.includes('fridge'))                        { html+=range('fridge_temp','Cooling Zone',1,8,settings.fridge_temp||4,'°C'); html+=range('freezer_temp','Frost Zone',-24,-12,settings.freezer_temp||-18,'°C'); }
  else if(type.includes('geyser'))                        { html+=range('temp','Temp Limit',30,75,settings.temp||55,'°C'); html+=modes('geyser_mode','Mode',['eco','boost','schedule'],settings.geyser_mode||'eco'); }
  else if(type.includes('camera'))                        { html+=modes('resolution','Quality',['720p','1080p','2k','4k'],settings.resolution||'1080p'); html+=toggle('night_vision','Night Vision',settings.night_vision||'on'); }
  else if(type.includes('sensor'))                        { html+=modes('sensitivity','Sensitivity',['low','medium','high','max'],settings.sensitivity||'medium'); html+=modes('report_interval','Poll Rate',['1m','5m','15m','30m'],settings.report_interval||'5m'); }
  else if(type.includes('lock'))                          { html+=`<div class="form-group"><label class="form-label">PIN Code</label><input type="password" class="form-input" value="${settings.pin_code||'1234'}" onchange="currentPayload.pin_code=this.value;"></div>`; html+=toggle('alarm','Tamper Alarm',settings.alarm||'on'); }
  else html += `<div style="padding:24px;text-align:center;color:var(--text-muted);font-weight:600;">Standard toggle device.</div>`;

  c.innerHTML = html;
  openModal('settingsModal');
}

function setOpt(key,val) { currentPayload[key]=val; }

async function saveSettings() {
  if(!currentSetId) { closeModal('settingsModal'); return; }
  const r = await fetch('/api/device/settings/'+currentSetId, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(currentPayload)
  });
  const d = await r.json();
  if(d.success) { showToast('Settings saved','on'); closeModal('settingsModal'); setTimeout(()=>location.reload(),1000); }
  else showToast(d.error,'err');
}

// SocketIO live updates
socketio.on('device_update', d => applyToggle(d.device_id, d.status));
socketio.on('device_removed', d => { document.getElementById('dc-'+d.device_id)?.remove(); refreshLiveStats(); });

document.addEventListener('DOMContentLoaded', refreshLiveStats);
