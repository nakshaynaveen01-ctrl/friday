// The phone's line to the laptop: over real HTTP, with a fake laptop. Run: node test_remote.mjs
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { createRemote, createGate, remoteRoute } from './remote.js';

let clock = Date.now(), n = 0;
const ok = (name) => console.log(`ok ${++n} ${name}`);
const send = (res, status, data, h = {}) => { const b = Buffer.isBuffer(data); res.writeHead(status, { 'Content-Type': 'application/json', ...h }); res.end(b ? data : JSON.stringify(data)); };
async function make(passcode = 'right') {
  const remote = createRemote({ now: () => clock, holdMs: 300 }), gate = createGate(passcode, { now: () => clock });
  const s = createServer(async (req, res) => {
    const pass = gate(req.headers['x-friday-passcode'], 'a');
    if (pass !== 'ok') return send(res, pass === 'wait' ? 429 : 401, {});
    try { await remoteRoute(remote, req, res, send, { passcode, fromOrb: req.headers['x-friday-job'] === '1' && !req.headers.origin }); } catch (e) { send(res, 502, { error: e.message }); }
  });
  await new Promise((r) => s.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${s.address().port}/api/remote/`;
  const go = (path, body = {}, h = {}) => fetch(base + path, { method: 'POST', headers: { 'x-friday-passcode': 'right', ...h }, body: JSON.stringify(body) });
  return { phone: go, orb: (p, b) => go(p, b, { 'x-friday-job': '1' }), close: () => { s.closeAllConnections(); s.close(); } };
}

const t = await make();
assert.equal((await t.phone('send', { kind: 'text', text: 'hi' })).status, 409); ok('laptop off: a command is refused, not kept for later');
const line = t.orb('link');
await new Promise((r) => setTimeout(r, 50));
const v = await (await t.phone('view')).json(); assert.equal(v.online, true); assert.equal((await (await line).json()).watching, true); ok('opening the page reaches the waiting laptop at once');
const line2 = t.orb('link'); await new Promise((r) => setTimeout(r, 30));
const began = Date.now(); await t.phone('send', { kind: 'text', text: 'play Stick Season', id: 'q1', yes: 'true' });
const got = await (await line2).json(); assert.equal(got.commands[0].text, 'play Stick Season'); assert.equal(got.commands[0].yes, false); assert.ok(Date.now() - began < 250); ok('a command arrives at once, and only a real true is a yes');
assert.deepEqual((await (await t.orb('link')).json()).commands, []); ok('a command runs once');
await t.phone('send', { kind: 'text', text: 'late' }); clock += 46_000; assert.deepEqual((await (await t.orb('link')).json()).commands, []); ok('an old command never runs');
assert.equal((await t.phone('send', { kind: 'shell', text: 'x' })).status, 409); ok('unknown commands are refused');
await t.orb('push', { state: { busy: true, question: { id: 'q1', text: 'Send?' } }, feed: [{ n: clock, who: 'friday', text: 'hello' }], shot: Buffer.from('jpg').toString('base64') });
const w = await (await t.phone('view', { since: 0 })).json(); assert.equal(w.state.question.id, 'q1'); assert.equal(w.feed[0].text, 'hello'); assert.ok(w.shot);
assert.equal((await (await t.phone('view', { since: clock })).json()).feed.length, 0); ok('answers and questions reach the phone once');
assert.equal(await (await t.phone('shot')).text(), 'jpg'); clock += 61_000; assert.equal((await t.phone('shot')).status, 404); ok('the picture is gone after a minute');
assert.equal((await t.phone('link')).status, 404); assert.equal((await t.phone('push', {})).status, 404); assert.equal((await t.phone('link', {}, { 'x-friday-job': '1', origin: 'https://evil.example' })).status, 404); ok('a web page cannot pose as the laptop');
clock += 60_000; assert.equal((await (await t.phone('view')).json()).online, false); ok('a laptop that went quiet shows as off');
for (let i = 0; i < 10; i++) assert.equal((await t.phone('view', {}, { 'x-friday-passcode': 'wrong' })).status, 401);
assert.equal((await t.phone('view')).status, 429); clock += 16 * 60_000; assert.equal((await t.phone('view')).status, 200); ok('ten wrong passcodes: that address waits 15 minutes');
t.close();
const open = await make(''); assert.equal((await open.phone('view')).status, 404); open.close(); ok('no passcode set: remote access is off');
console.log('ALL REMOTE TESTS PASSED');
