// automation.js
async function createRule() {
  let conds,acts;
  try { conds=JSON.parse(document.getElementById('rConds').value||'[]'); } catch(e){showToast('Invalid conditions JSON','err');return;}
  try { acts =JSON.parse(document.getElementById('rActs').value||'[]');  } catch(e){showToast('Invalid actions JSON','err');return;}
  const r = await fetch('/api/rules/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
    name:document.getElementById('rName').value.trim(),
    category:document.getElementById('rCat').value,
    logic:document.getElementById('rLogic').value,
    cooldown:parseInt(document.getElementById('rCooldown').value)||15,
    description:document.getElementById('rDesc').value,
    conditions:conds, actions:acts
  })});
  const d=await r.json();
  if(d.success){closeModal('addRuleModal');showToast('Rule created','on');setTimeout(()=>location.reload(),800);}
  else showToast(d.error||'Error','err');
}
async function toggleRule(id) {
  const r=await fetch('/api/rules/toggle/'+id,{method:'POST'});
  const d=await r.json();
  const card=document.getElementById('rule-'+id);
  if(card) card.classList.toggle('disabled',!d.enabled);
}
async function deleteRule(id) {
  if(!confirm('Delete this rule?'))return;
  await fetch('/api/rules/delete/'+id,{method:'DELETE'});
  document.getElementById('rule-'+id)?.remove();
  showToast('Rule deleted','off');
}
async function testRule(id) {
  const r=await fetch('/api/rules/test/'+id,{method:'POST'});
  const d=await r.json();
  showToast('Fired: '+(d.fired||[]).join(', '),'on');
}
