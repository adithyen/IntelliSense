// command_bar.js — Ctrl+K NLP command bar
const cmdOverlay = document.getElementById('cmdOverlay');
const cmdInput   = document.getElementById('cmdInput');
const cmdResult  = document.getElementById('cmdResult');
const cmdSpinner = document.getElementById('cmdSpinner');

async function runCommand(text) {
  if(!text.trim()) return;
  if(cmdSpinner) cmdSpinner.style.display = 'block';
  if(cmdResult)  cmdResult.style.display  = 'none';
  try {
    const r = await fetch('/hazard/api/console', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ message: text })
    });
    const d = await r.json();
    if(cmdResult) {
      cmdResult.innerHTML = d.reply || d.error || 'No response';
      cmdResult.style.display = 'block';
    }
  } catch(e) {
    if(cmdResult) { cmdResult.textContent = 'Error: ' + e.message; cmdResult.style.display='block'; }
  } finally {
    if(cmdSpinner) cmdSpinner.style.display = 'none';
  }
}

if(cmdInput) {
  cmdInput.addEventListener('keydown', e => {
    if(e.key === 'Enter') runCommand(cmdInput.value);
    if(e.key === 'Escape') { if(cmdOverlay) { cmdOverlay.style.display='none'; } }
  });
}
if(cmdOverlay) {
  cmdOverlay.addEventListener('click', e => { if(e.target === cmdOverlay) cmdOverlay.style.display='none'; });
}
