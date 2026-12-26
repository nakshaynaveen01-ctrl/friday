const $ = (id) => document.getElementById(id);
let passcode = localStorage.getItem('friday-passcode') || '';
let since = Date.now() - 10 * 60e3, question = null, online = false, wantShot = 0, timer = null, busyPoll = false;

const call = (path, body) => fetch(`/api/remote/${path}`, {
  method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Friday-Passcode': passcode }, body: JSON.stringify(body || {}),
});

function add(role, text) {
  $('empty')?.remove();
  const el = document.createElement('div');
  el.className = `msg ${role}`;
  if (role === 'friday') { const w = document.createElement('div'); w.className = 'who'; w.textContent = 'LAPTOP'; el.append(w); }
  el.append(document.createTextNode(text));
  $('log').append(el);
  el.scrollIntoView({ block: 'end' });
}

function askPass(note = '') {
  clearTimeout(timer);
  $('pass').hidden = false;
  document.body.classList.add('shut');
  $('passnote').textContent = note;
  $('on').textContent = 'locked page';
  $('on').className = 'dot off';
  $('code').focus();
}

function showQuestion(q) {
  if (q?.id === question?.id) return;
  question = q;
  $('question').hidden = !q;
  $('qbuttons').replaceChildren();
  if (!q) return;
  $('qtext').textContent = q.text;
  const buttons = q.options?.length ? q.options.map((o) => [o, { kind: 'text', text: o, id: q.id }]) : [['Yes', { kind: 'answer', yes: true, id: q.id }], ['No', { kind: 'answer', yes: false, id: q.id }]];
  for (const [label, body] of buttons) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'small' + (label === 'Yes' ? ' on' : '');
    b.textContent = label;
    b.onclick = () => { $('qbuttons').querySelectorAll('button').forEach((x) => (x.disabled = true)); add('you', label); send(body); };
    $('qbuttons').append(b);
  }
}

async function poll() {
  clearTimeout(timer);
  if (document.hidden || busyPoll) return;
  busyPoll = true;
  try {
    const r = await call('view', { since });
    if (r.status === 401) return askPass(passcode ? 'That passcode is wrong.' : '');
    if (r.status === 429) return askPass('Too many wrong tries. Wait 15 minutes.');
    if (!r.ok) throw new Error(r.status);
    const v = await r.json();
    online = v.online;
    const s = v.state;
    $('on').textContent = online ? (s?.locked ? 'on, locked' : 'on') : 'laptop is off';
    $('on').className = 'dot ' + (online ? 'on' : 'off');
    for (const f of v.feed) { since = Math.max(since, f.n); add(f.who, f.text); }
    showQuestion(online ? s?.question || null : null);
    const jobs = (s?.jobs || []).map((j) => (j.percent ? `${j.name} (${j.percent}%)` : j.name)).join(', ');
    $('state').textContent = !online ? 'Your laptop is off, asleep or has no internet.' : wantShot ? 'Getting your screen…' : s?.busy ? 'Working on it…' : jobs ? `In the background: ${jobs}`
      : s?.locked ? 'Locked: only background work runs until you unlock it.' : s?.next ? `Ready. Next: ${s.next}` : 'Ready.';
    if (wantShot && v.shot) { wantShot = 0; await showShot(); } else if (wantShot && Date.now() - wantShot > 15e3) wantShot = 0;
  } catch {
    $('on').textContent = 'no connection';
    $('on').className = 'dot off';
  } finally {
    busyPoll = false;
    if ($('pass').hidden) timer = setTimeout(poll, 1500);
  }
}

async function send(body) {
  try {
    const r = await call('send', body);
    if (r.status === 401) return askPass('That passcode is wrong.');
    if (!r.ok) { add('err', (await r.json().catch(() => ({}))).error === 'offline' ? "Your laptop isn't connected, so that wasn't sent." : "That didn't go through."); return false; }
    poll();
    return true;
  } catch { add('err', "No connection, so that wasn't sent."); return false; }
}

async function showShot() {
  const r = await call('shot');
  if (!r.ok) return;
  if ($('shotimg').src) URL.revokeObjectURL($('shotimg').src);
  $('shotimg').src = URL.createObjectURL(await r.blob());
  if (!$('shot').open) $('shot').showModal();
}

$('form').onsubmit = async (e) => {
  e.preventDefault();
  const t = $('text').value.trim();
  if (!t) return;
  $('text').value = '';
  add('you', t);
  if ((await send({ kind: 'text', text: t, id: question?.id })) === false) $('text').value = t;
};
$('screen').onclick = async () => { wantShot = Date.now(); if (!(await send({ kind: 'screen' }))) wantShot = 0; };
$('stop').onclick = () => send({ kind: 'stop' });
$('lock').onclick = () => { if (confirm('Lock the laptop? You can only unlock it at the laptop.')) send({ kind: 'lock' }); };
$('shotclose').onclick = () => $('shot').close();
$('shotimg').onclick = () => $('shotimg').classList.toggle('big');
$('pass').onsubmit = (e) => {
  e.preventDefault();
  passcode = $('code').value.trim();
  localStorage.setItem('friday-passcode', passcode);
  $('code').value = '';
  $('pass').hidden = true;
  document.body.classList.remove('shut');
  poll();
};
document.addEventListener('visibilitychange', poll);
poll();
