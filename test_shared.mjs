// One memory for the orb, the web page and WhatsApp: the real server.js against a stand-in database and brain. Run: node test_shared.mjs
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { spawn } from 'node:child_process';
import { createShared, isPrivate } from './shared.js';

let n = 0;
const ok = (name) => console.log(`ok ${++n} ${name}`);
const listen = (s) => new Promise((r) => s.listen(0, '127.0.0.1', () => r(s.address().port)));
const read = async (req) => { let b = ''; for await (const c of req) b += c; return b ? JSON.parse(b) : null; };

// ---- a stand-in for the database's web address ----
const T = { friday_messages: [], friday_facts: [], friday_seen: [], friday_summaries: [], friday_kv: [] };
let id = 0, broken = '';
const db = createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x'), name = u.pathname.split('/').pop(), t = T[name], body = await read(req);
  const out = (s, d) => { res.writeHead(s, { 'Content-Type': 'application/json' }); res.end(d === undefined ? '' : JSON.stringify(d)); };
  if (broken === `${req.method} ${name}`) return out(500, { message: 'down' });
  const fits = (r) => [...u.searchParams].every(([k, v]) => ['select', 'order', 'limit'].includes(k)
    || (v.startsWith('eq.') ? String(r[k]) === v.slice(3) : v.startsWith('gt.') ? r[k] > Number(v.slice(3)) : v.slice(4, -1).split(',').includes(String(r[k]))));
  if (req.method === 'GET') {
    const rows = t.filter(fits); if (/desc/.test(u.searchParams.get('order'))) rows.reverse();
    return out(200, rows.slice(0, Number(u.searchParams.get('limit') || 1000)));
  }
  if (req.method === 'DELETE') { T[name] = t.filter((r) => !fits(r)); return out(204); }
  if (req.method === 'PATCH') { t.filter(fits).forEach((r) => Object.assign(r, body)); return out(204); }
  const rows = [body].flat();
  if (name === 'friday_seen' && t.some((r) => r.id === rows[0].id) || name === 'friday_facts' && t.some((r) => r.fact.toLowerCase() === rows[0].fact.toLowerCase() && r.kind === rows[0].kind)) return out(409, {});
  const made = rows.map((r) => ({ id: ++id, summarized: false, created_at: new Date().toISOString(), ...r }));
  t.push(...made); out(201, made);
});
// ---- a stand-in brain: answers what it is told to, and keeps what it was sent ----
const heard = []; let say = 'Hello.';
const brain = createServer(async (req, res) => {
  const b = await read(req); res.writeHead(200, { 'Content-Type': 'application/json' });
  if (!b) return res.end('{"data":[]}');
  heard.push(b.messages); const text = typeof say === 'function' ? say(b.messages) : say;
  res.end(JSON.stringify({ model: 'fake', choices: [{ finish_reason: 'stop', message: { content: text } }] }));
});
const dbPort = await listen(db), brainPort = await listen(brain), port = 20000 + Math.floor(Math.random() * 20000);
const HERS = '10000000001', thread = `wa:${HERS}`;
const child = spawn(process.execPath, ['server.js'], { env: { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot, RENDER: '1', PORT: String(port), FRIDAY_PASSCODE: 'right', SUPABASE_URL: `http://127.0.0.1:${dbPort}`, SUPABASE_SERVICE_KEY: 'sb_fake',
  FREELLM_URL: `http://127.0.0.1:${brainPort}`, FREELLM_KEY: 'x', GOOGLE_AI_KEY: '', COMPOSIO_KEY: 'fake', COMPOSIO_MCP_URL: 'http://127.0.0.1:9/', FRIDAY_URL: '', WHATSAPP_TOKEN: '', WHATSAPP_PHONE_ID: '', WHATSAPP_ALLOWED: HERS, MY_WA_NUMBER: HERS, OPENCLAW_GW_TOKEN: '', RENDER_EXTERNAL_URL: '' } });
let err = ''; child.stderr.on('data', (d) => { err += d; });
await new Promise((r, no) => { child.stdout.on('data', (d) => /listening/.test(d) && r()); child.on('exit', () => no(new Error(err))); });
const base = `http://127.0.0.1:${port}`;
const go = (path, body, h = {}) => fetch(base + path, { method: 'POST', headers: { 'x-friday-passcode': 'right', ...h }, body: JSON.stringify(body) });
const orb = async (body) => { const r = await go('/api/memory/sync', body, { 'x-friday-job': '1' }); return r.ok ? r.json() : r.status; };
const web = async (text) => (await go('/api/chat', { shared: true, messages: [{ role: 'user', content: text }] })).json();
try {
  T.friday_messages.push({ id: ++id, channel: thread, role: 'user', content: 'from whatsapp', summarized: false, created_at: new Date().toISOString() }, { id: ++id, channel: 'wa:999', role: 'user', content: 'somebody else', summarized: false, created_at: new Date().toISOString() });
  let s = await orb({ cursor: null });
  assert.deepEqual(s.rows.map((r) => r.content), ['from whatsapp']); ok('the orb gets what was said on WhatsApp, and nobody else\'s chat');
  const turn = { id: 'aaaaaaaa1', user: 'my gym is at six', assistant: 'Noted.' };
  s = await orb({ cursor: s.cursor, turns: [turn] }); assert.deepEqual(s.rows, []);
  await orb({ cursor: s.cursor, turns: [turn] });
  assert.equal(T.friday_messages.filter((m) => m.content === turn.user).length, 1); ok('a turn from the orb is saved once, and not sent back to it');
  say = 'At six.'; const a = await web('when is my gym?');
  assert.equal(a.reply, 'At six.'); assert.ok(heard.at(-1).some((m) => m.content === 'my gym is at six') && heard.at(-1).some((m) => m.content === 'from whatsapp')); ok('the web page knows what was said to the orb and on WhatsApp');
  s = await orb({ cursor: s.cursor }); assert.deepEqual(s.rows.map((r) => r.content), ['when is my gym?', 'At six.']); ok('and the orb hears about the web page');
  assert.equal((await (await go('/api/memory/recent', {})).json()).messages.at(-1).content, 'At six.'); ok('the page can show the last lines');
  s = await orb({ cursor: s.cursor, add: ['Always use Brave'] }); assert.ok(s.facts.includes('Always use Brave'));
  assert.equal((await orb({ cursor: s.cursor, have: s.mark })).facts, undefined);
  assert.match((await web('remember that my exam is on Monday')).reply, /Saved/);
  s = await orb({ cursor: s.cursor, have: s.mark }); assert.ok(s.facts.includes('my exam is on Monday'));
  s = await orb({ cursor: s.cursor, drop: ['always use brave'] }); assert.deepEqual(s.facts, ['my exam is on Monday']); ok('one list of facts: added, sent only when changed, dropped exactly');
  const before = T.friday_messages.length;
  s = await orb({ cursor: s.cursor, turns: [{ id: 'bbbbbbbb1', user: 'my password is hunter2', assistant: 'ok' }, { id: 'x', user: 'bad id', assistant: 'ok' }], add: ['the api key is abc'] });
  assert.equal(T.friday_messages.length, before); assert.equal(s.facts.length, 1); assert.ok(isPrivate('OTP 1234') && !isPrivate('what is on my calendar')); ok('passwords and keys are not stored');
  broken = 'POST friday_messages';
  assert.equal(await orb({ cursor: s.cursor, turns: [{ id: 'cccccccc1', user: 'try me', assistant: 'ok' }] }), 502); broken = '';
  await orb({ cursor: s.cursor, turns: [{ id: 'cccccccc1', user: 'try me', assistant: 'ok' }] });
  assert.equal(T.friday_messages.filter((m) => m.content === 'try me').length, 1); ok('the database was down: the next try saves it, once');
  broken = 'GET friday_facts'; assert.equal(await orb({ cursor: s.cursor, add: ['a new fact'] }), 502); broken = ''; ok('an unreadable fact list is an error, never "no facts"');
  // a yes counts only where the message was read back
  const mail = (m) => (/^RESULT/.test(m.at(-1).content) ? m.at(-1).content : /yes/.test(m.at(-1).content) ? '[[DO: send]]' : '[[DO: sendnow | a@b.co | Hi | Hello there]]');
  say = mail; await web('mail a@b.co hello');
  const other = await (await go('/api/chat', { place: 'web', messages: [{ role: 'user', content: 'yes' }] })).json();
  assert.match(other.reply, /prepared in another chat/); ok('a yes in one chat never sends what was prepared in another, even if it claims to be there');
  assert.doesNotMatch((await web('yes')).reply, /another chat|not clearly said yes|nothing is prepared/); ok('the same chat\'s yes still works');
  // who may ask
  assert.equal((await go('/api/memory/sync', {})).status, 404); assert.equal((await go('/api/memory/sync', {}, { 'x-friday-job': '1', origin: 'https://evil.example' })).status, 404);
  assert.equal((await go('/api/memory/recent', {}, { 'x-friday-passcode': 'wrong' })).status, 401); ok('only the orb syncs, and nothing without the passcode');
  // a page opened on the laptop
  const mem = { enabled: false, recentMessages: async () => [{ role: 'user', content: 'laptop only' }] };
  let clock = 1e12; const now = () => clock;
  const lap = createShared({ now, mem, channel: thread, summarize: () => '', online: { url: base, passcode: 'right', job: true } });
  assert.equal(await lap.online(), true); clock += 11 * 60_000; assert.equal(await lap.online(), true); say = 'Hi from online.'; assert.equal((await lap.ask('hey')).reply, 'Hi from online.');
  await lap.tell(['Pookie likes lofi']); assert.ok(T.friday_facts.some((f) => f.fact === 'Pookie likes lofi'));
  const off = createShared({ now, mem, channel: thread, summarize: () => '', online: { url: 'http://127.0.0.1:9', passcode: 'right', job: true } });
  assert.equal((await off.recent()).messages[0].content, 'laptop only'); assert.equal(await off.online(), false);
  const miss = await off.ask('x').catch((e) => e); assert.ok(off.neverArrived(new Error('online copy 404')) && !off.neverArrived(Object.assign(new Error('fetch failed'), { cause: { code: 'UND_ERR_SOCKET' } })) && !off.neverArrived(new Error('online copy 502')) && miss instanceof Error);
  assert.equal((await (await fetch(base + '/api/status', { headers: { 'x-friday-passcode': 'right' } })).json()).memory, true); ok('a page on the laptop uses the online chat, and its own when that is out of reach');
  console.log('ALL SHARED TESTS PASSED');
} catch (e) { console.error(e, err.slice(-1500)); process.exitCode = 1; } finally { child.removeAllListeners('exit'); child.kill(); for (const s of [db, brain]) { s.closeAllConnections(); s.close(); } }
