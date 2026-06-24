// analytics.js — Chart.js energy analytics
document.addEventListener('DOMContentLoaded', async () => {
  // ── Energy trend + forecast ──
  const fData = await (await fetch('/api/energy/forecast')).json().catch(()=>({labels:[],forecast:[],total_kwh:0,total_cost:0}));
  const histLabels = DAILY_DATA.map(d=>d.date);
  const histVals   = DAILY_DATA.map(d=>parseFloat(d.kwh||0));
  const fLabels    = fData.labels||[];
  const fVals      = fData.forecast||[];
  const allLabels  = [...histLabels,...fLabels];
  const histLine   = [...histVals, ...Array(fLabels.length).fill(null)];
  const forecastLine=[...Array(histLabels.length).fill(null),...fVals];

  new Chart(document.getElementById('energyChart'),{type:'line',data:{
    labels:allLabels,
    datasets:[
      {label:'History (kWh)',data:histLine,borderColor:'#6750a4',backgroundColor:'rgba(103,80,164,.1)',borderWidth:2.5,pointRadius:2,fill:true,tension:0.4,spanGaps:false},
      {label:'Forecast (kWh)',data:forecastLine,borderColor:'#22d3ee',backgroundColor:'rgba(34,211,238,.08)',borderWidth:2.5,borderDash:[6,4],pointRadius:3,fill:true,tension:0.4,spanGaps:false}
    ]},{options:{responsive:true,maintainAspectRatio:true,plugins:{legend:{labels:{font:{size:12}}}},scales:{
      x:{ticks:{maxTicksLimit:10,font:{size:10}},grid:{display:false}},
      y:{ticks:{font:{size:10}},grid:{color:'rgba(128,128,128,.07)'}}
    }}});

  document.getElementById('forecastTotal').textContent = (fData.total_kwh||0)+' kWh';
  document.getElementById('forecastCost').textContent  = '≈ ₹'+(fData.total_cost||0)+' projected 7-day cost';

  const bData = await (await fetch('/api/budget')).json().catch(()=>({advice:'Loading...',monthly_est_cost:0,level:'good'}));
  document.getElementById('budgetAdvice2').textContent = bData.advice;
  const cMap = {good:'var(--on-color)',medium:'var(--warning)',high:'var(--danger)'};
  document.getElementById('budgetAdvice2').style.borderLeft = '4px solid '+(cMap[bData.level]||'var(--accent)');

  // ── Per-device chart ──
  if(PER_DEV.length) new Chart(document.getElementById('perDevChart'),{type:'bar',data:{
    labels:PER_DEV.map(d=>d.name),
    datasets:[{label:'kWh',data:PER_DEV.map(d=>d.kwh),
      backgroundColor:PER_DEV.map((_,i)=>`hsl(${260+i*20},70%,60%)`),borderRadius:8}]
  },{options:{indexAxis:'y',responsive:true,plugins:{legend:{display:false}},scales:{x:{ticks:{font:{size:10}}},y:{ticks:{font:{size:10}}}}}});

  // ── Runtime doughnut ──
  if(RUNTIME.length) new Chart(document.getElementById('runtimeChart'),{type:'doughnut',data:{
    labels:RUNTIME.map(d=>d.name),
    datasets:[{data:RUNTIME.map(d=>d.mins),backgroundColor:RUNTIME.map((_,i)=>`hsl(${180+i*18},65%,55%)`),borderWidth:2}]
  },{options:{cutout:'60%',plugins:{legend:{position:'right',labels:{font:{size:10}}}}}});

  // ── Anomaly scan ──
  const anoms = await (await fetch('/api/anomalies')).json().catch(()=>[]);
  const cont  = document.getElementById('anomalyResults');
  if(!anoms.length) {
    cont.innerHTML = `<div style="padding:40px;text-align:center;color:var(--on-color);font-weight:700;grid-column:1/-1;">✅ No anomalies detected. All devices within normal parameters.</div>`;
  } else {
    cont.innerHTML = anoms.map(a=>`
      <div style="padding:16px;background:var(--surface2);border-left:4px solid var(--danger);border-radius:12px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:6px;">
          <strong>${a.device}</strong>
          <span style="font-weight:800;font-size:11px;color:var(--danger);">Z: ${parseFloat(a.z_score).toFixed(1)}</span>
        </div>
        <div style="font-size:12px;color:var(--text-secondary);">On for <b>${Math.round(a.duration_mins)} min</b></div>
        <div style="font-size:11px;color:var(--text-muted);">${a.reason}</div>
      </div>`).join('');
  }
});
