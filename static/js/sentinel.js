// sentinel.js — Live SSE consumer + Chart.js for Sentinel Watch

const LEVEL_COLORS = {SAFE:'#34d399', WATCH:'#fbbf24', WARNING:'#fb923c', CRITICAL:'#f87171'};

// ── Chart setup ───────────────────────────────────────────────────────────────
function makeChart(id, label, color) {
  return new Chart(document.getElementById(id), {
    type:'line',
    data:{
      labels:[], datasets:[{label,data:[],borderColor:color,backgroundColor:color+'22',
      borderWidth:2.5,pointRadius:0,fill:true,tension:0.4}]
    },
    options:{
      responsive:true,maintainAspectRatio:true,animation:false,
      scales:{
        x:{ticks:{maxTicksLimit:6,font:{size:10}},grid:{display:false}},
        y:{ticks:{maxTicksLimit:5,font:{size:10}},grid:{color:'rgba(128,128,128,.08)'}}
      },
      plugins:{legend:{display:false}}
    }
  });
}

function makeChart2(id) {
  return new Chart(document.getElementById(id), {
    type:'line',
    data:{
      labels:[],
      datasets:[
        {label:'Temp °C', data:[], borderColor:'#f97316',backgroundColor:'rgba(249,115,22,.1)',borderWidth:2,pointRadius:0,fill:true,tension:0.4,yAxisID:'y'},
        {label:'Humidity %',data:[],borderColor:'#38bdf8',backgroundColor:'rgba(56,189,248,.1)',borderWidth:2,pointRadius:0,fill:false,tension:0.4,yAxisID:'y2'}
      ]
    },
    options:{
      responsive:true,maintainAspectRatio:true,animation:false,
      scales:{
        x:{ticks:{maxTicksLimit:6,font:{size:10}},grid:{display:false}},
        y:{position:'left',ticks:{maxTicksLimit:5,font:{size:10}},grid:{color:'rgba(128,128,128,.08)'}},
        y2:{position:'right',ticks:{maxTicksLimit:5,font:{size:10}},grid:{display:false}}
      },
      plugins:{legend:{labels:{font:{size:10}}}}
    }
  });
}

const gasChart  = makeChart('gasChart',  'Gas ADC',  '#f97316');
const climChart = makeChart2('climChart');
const MAX_POINTS = 80;

function isMissingAiValue(value) {
  return value == null || value === '' || value === '—' || value === 'Awaiting data...';
}

function buildFallbackAi(d, level, risk) {
  const safeBase = {
    classification: 'SAFE',
    cause: 'Sensor readings are within normal range.',
    severity: `Risk remains low at ${risk}/100.`,
    action: 'Nothing needs to be done right now.',
    prediction: 'No significant change expected in the next 60s.',
  };
  if (level === 'WATCH') {
    return {
      classification: 'WATCH',
      cause: 'Readings are moving toward the watch threshold.',
      severity: `Risk is rising and should be monitored closely at ${risk}/100.`,
      action: 'Keep the area under observation and prepare ventilation.',
      prediction: 'The gas trend could rise further within 60s if conditions stay the same.',
    };
  }
  if (level === 'WARNING') {
    return {
      classification: 'WARNING',
      cause: 'Gas levels are above the warning threshold and need attention.',
      severity: `Risk is elevated at ${risk}/100 and the trend is still active.`,
      action: 'Ventilate the area immediately and inspect the source.',
      prediction: 'Conditions may worsen quickly within the next 60s.',
    };
  }
  if (level === 'CRITICAL') {
    return {
      classification: 'CRITICAL',
      cause: 'Gas levels are at a critical hazard threshold.',
      severity: `Risk is severe at ${risk}/100 and requires immediate action.`,
      action: 'Evacuate the area and trigger emergency ventilation or shutdown.',
      prediction: 'The situation may become unsafe within 60s if it is ignored.',
    };
  }
  return safeBase;
}

function pushChart(chart, labels, values) {
  chart.data.labels = labels;
  chart.data.datasets[0].data = values;
  chart.update('none');
}
function pushChart2(chart, labels, temps, hums) {
  chart.data.labels = labels;
  chart.data.datasets[0].data = temps;
  chart.data.datasets[1].data = hums;
  chart.update('none');
}

// ── SSE Consumer ──────────────────────────────────────────────────────────────
let sse;
function startSSE() {
  sse = new EventSource('/hazard/stream');
  sse.onmessage = function(e) {
    try { processState(JSON.parse(e.data)); } catch(err) { console.warn('SSE parse err',err); }
  };
  sse.onerror = function() { document.getElementById('levelText').textContent = 'DISCONNECTED'; setTimeout(()=>{ sse.close(); startSSE(); }, 3000); };
}

let prevAlerts = 0;
function processState(d) {
  // Sensor values
  const gas    = d.gas||0, temp=d.temp||0, hum=d.humidity||0;
  const motion = d.motion;
  const level  = d.level||'SAFE';
  const risk   = d.risk_score||0;

  document.getElementById('sGas').textContent    = gas;
  document.getElementById('sTemp').textContent   = parseFloat(temp).toFixed(1)+'°C';
  document.getElementById('sHum').textContent    = parseFloat(hum).toFixed(1)+'%';
  document.getElementById('sMotion').textContent = motion ? '🏃 Yes' : '🟢 Clear';
  document.getElementById('sRssi').textContent   = d.rssi || '—';
  document.getElementById('sUptime').textContent = d.device_uptime || '—';
  document.getElementById('sRate').textContent   = d.gas_rate||0;
  document.getElementById('sPeak').textContent   = d.gas_peak||0;
  document.getElementById('sEta').textContent    = d.eta_critical!=null ? d.eta_critical+'s' : 'N/A';
  document.getElementById('readingCount').textContent = (d.reading_count||0)+' readings';

  // Risk gauge
  document.getElementById('riskVal').textContent = risk;
  const arc = document.getElementById('riskArcFill');
  arc.style.borderColor = LEVEL_COLORS[level]||'#34d399';
  arc.style.transform   = `rotate(${Math.min(risk/100*180, 180)}deg)`;

  // Level pill
  const pill = document.getElementById('levelPill');
  pill.className = 'level-pill level-'+level;
  document.getElementById('levelText').textContent = level;

  // Output chips
  const outs = d.outputs||{};
  const chipMap = {
    'chipBuzzer':['buzzer','active-buzz'],
    'chipLedR':  ['led_red','active-red'],
    'chipLedY':  ['led_yellow','active-yellow'],
    'chipLedG':  ['led_green','active-green'],
    'chipR1':    ['relay_1','active-relay'],
    'chipR2':    ['relay_2','active-relay'],
  };
  Object.entries(chipMap).forEach(([elId,[key,cls]])=>{
    const el = document.getElementById(elId);
    if(!el) return;
    el.className = 'output-chip' + (outs[key] ? ' '+cls : '');
  });

  // AI panel
  const hasAi = !isMissingAiValue(d.ai_classification) || !isMissingAiValue(d.ai_cause) || !isMissingAiValue(d.ai_action) || !isMissingAiValue(d.ai_prediction);
  const aiData = hasAi ? {
    classification: d.ai_classification || level,
    cause: d.ai_cause,
    severity: d.ai_severity,
    action: d.ai_action,
    prediction: d.ai_prediction,
  } : buildFallbackAi(d, level, risk);

  document.getElementById('aiClass').textContent  = aiData.classification || 'SAFE';
  document.getElementById('aiCause').textContent  = aiData.cause || 'Sensor readings are within normal range.';
  document.getElementById('aiAction').textContent = aiData.action || 'Nothing needs to be done right now.';
  document.getElementById('aiPred').textContent   = aiData.prediction || 'No significant change expected in the next 60s.';
  const ts = d.ai_last_update ? new Date(d.ai_last_update*1000).toLocaleTimeString() : 'live';
  document.getElementById('aiLastUpdate').textContent = ts;
  document.getElementById('triggeredRules').textContent = (d.triggered_rules||[]).join(', ')||'none';
  const busyDot = document.getElementById('aiBusyDot');
  if(busyDot) busyDot.style.background = d.ai_busy ? 'var(--warning)' : 'var(--border2)';

  // Charts
  if(d.trend_gas && d.trend_gas.length) {
    const gLabels = d.trend_gas.map(p=>p.t.toFixed(0)+'s');
    const gVals   = d.trend_gas.map(p=>p.v);
    pushChart(gasChart, gLabels, gVals);
    gasChart.data.datasets[0].borderColor = LEVEL_COLORS[level]||'#f97316';
    gasChart.update('none');
  }
  if(d.trend_temp && d.trend_hum) {
    const tLabels = d.trend_temp.map(p=>p.t.toFixed(0)+'s');
    pushChart2(climChart, tLabels, d.trend_temp.map(p=>p.v), d.trend_hum.map(p=>p.v));
  }

  // Alert history refresh if new alerts
  const curAlerts = (d.alert_history||[]).length;
  if(curAlerts !== prevAlerts) {
    prevAlerts = curAlerts;
    refreshAlertHistory(d.alert_history||[]);
  }

  // Update navbar badge
  const badge = document.getElementById('navHazardBadge');
  if(badge) { badge.className='hazard-badge '+level; badge.innerHTML = `<span style="width:6px;height:6px;border-radius:50%;background:currentColor;"></span>${level} · ${risk}%`; }
  updateEspStatus(d.esp32_connected);
}

function refreshAlertHistory(history) {
  const el = document.getElementById('alertHistory');
  if(!el||!history.length) return;
  const colors = {SAFE:'var(--on-color)',WATCH:'var(--warning)',WARNING:'#f97316',CRITICAL:'var(--danger)'};
  el.innerHTML = history.slice(0,20).map(a=>`
    <div style="padding:12px;background:var(--surface2);border-radius:12px;border-left:4px solid ${colors[a.level]||'var(--danger)'};font-size:12px;animation:fadeUp .3s ease;">
      <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
        <strong style="color:${colors[a.level]||'var(--danger)'};">${a.level}</strong>
        <span style="color:var(--text-muted);">${a.ts}</span>
      </div>
      <div style="color:var(--text-secondary);">Gas: ${a.gas} | Temp: ${parseFloat(a.temp).toFixed(1)}°C | Risk: ${a.risk}/100</div>
      ${a.cause?`<div style="color:var(--text-muted);margin-top:4px;font-size:11px;">${a.cause}</div>`:''}
    </div>`).join('');
}

// ── AI Console ────────────────────────────────────────────────────────────────
async function sendConsole() {
  const inp = document.getElementById('consoleInput');
  const msg = inp.value.trim();
  if(!msg) return;
  const log = document.getElementById('consoleLog');
  log.innerHTML += `<div style="color:var(--text-primary);margin-bottom:4px;"><b>You:</b> ${msg}</div>`;
  inp.value = '';
  try {
    const r = await fetch('/hazard/api/console', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:msg})});
    const d = await r.json();
    log.innerHTML += `<div style="color:var(--accent);margin-bottom:8px;"><b>AI:</b> ${d.reply||d.error}</div>`;
    log.scrollTop = log.scrollHeight;
  } catch(e) { log.innerHTML += `<div style="color:var(--danger);">Error: ${e.message}</div>`; }
}
document.addEventListener('DOMContentLoaded',()=>{
  document.getElementById('consoleInput')?.addEventListener('keydown',e=>{ if(e.key==='Enter') sendConsole(); });
});

async function testRule(id) {
  const r = await fetch('/api/rules/test/'+id,{method:'POST'});
  const d = await r.json();
  if(d.fired) showToast('Rule fired: '+d.fired.join(', '),'on');
}

startSSE();
