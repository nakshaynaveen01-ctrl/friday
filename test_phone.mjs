// Phase 6 tests with a fake Plivo and a fake brain. Run: node test_phone.mjs
import assert from 'node:assert/strict';
import * as P from './phone.js';

const SECRET = 's3cret';
const env = { PLIVO_AUTH_ID: 'AID', PLIVO_AUTH_TOKEN: 'TOK', PLIVO_NUMBER: '+911234567890', PLIVO_WEBHOOK_SECRET: SECRET, PUBLIC_URL: 'https://friday.example' };
function make({ replies = [], fetchOk = true, e = env } = {}) {
  const store = new Map(), sent = [], plivo = [];
  let clock = 1_000_000;
  const phone = P.createPhone({
    env: e, now: () => clock,
    llm: async () => ({ text: replies.length ? replies.shift() : '{"say":"ok","done":false,"lang":"en"}' }),
    notify: async (t) => { sent.push(t); return true; },
    kv: { get: async (k, d) => (store.has(k) ? structuredClone(store.get(k)) : d), set: async (k, v) => { store.set(k, structuredClone(v)); } },
    fetchImpl: async (url, opts) => { plivo.push({ url, opts }); return { ok: fetchOk, status: fetchOk ? 201 : 401, json: async () => ({ request_uuid: 'req-1' }) }; },
  });
  return { phone, store, sent, plivo, tick: (ms) => { clock += ms; } };
}
const q = (o = {}) => new URLSearchParams({ k: SECRET, ...o });
const act = 'https://friday.example/plivo/turn';
let n = 0; const ok = (name) => console.log(`ok ${++n} ${name}`);

// numbers
assert.equal(P.cleanNumber('98765 43210'), '+919876543210');
assert.equal(P.cleanNumber('+44 7700 900123'), '+447700900123');
assert.equal(P.cleanNumber('112'), null); assert.equal(P.cleanNumber('100'), null);
assert.equal(P.cleanNumber('1800 123 4567'), null); assert.equal(P.cleanNumber('abc'), null);
ok('number checking');

// start call: sets limits, from-number, secret address; refuses bad numbers, own number, payment topics
{
  const { phone, plivo } = make();
  const r = await phone.startCall({ to: '9876543210', name: 'Reyaansh', topic: 'the dashcam samples' });
  assert.ok(r.ok);
  const body = JSON.parse(plivo[0].opts.body);
  assert.equal(body.to, '+919876543210'); assert.equal(body.time_limit, 300); assert.equal(body.from, '+911234567890');
  assert.ok(body.answer_url.startsWith('https://friday.example/plivo/answer?k=s3cret&mode=out'));
  assert.equal(plivo[0].opts.headers.Authorization, 'Basic ' + Buffer.from('AID:TOK').toString('base64'));
  assert.equal((await phone.startCall({ to: '112', name: 'x', topic: 'y' })).ok, false);
  assert.equal((await phone.startCall({ to: '+911234567890', name: 'x', topic: 'y' })).ok, false);
  assert.equal((await phone.startCall({ to: '9876543210', name: 'x', topic: 'send the payment of 5000 rupees' })).ok, false);
  assert.equal(plivo.length, 1);
}
ok('outgoing call request, 5 min limit, bad numbers and payment topics refused');

// not set up -> no call, no network
{
  const { phone, plivo } = make({ e: {} });
  const r = await phone.startCall({ to: '9876543210', name: 'x', topic: 'y' });
  assert.equal(r.ok, false); assert.equal(plivo.length, 0); assert.equal(phone.ready(), false);
  assert.equal(make({ e: { ...env, PUBLIC_URL: 'http://insecure' } }).phone.ready(), false);
}
ok('refuses when not set up or not https');

// Plivo says no
{ const { phone } = make({ fetchOk: false }); const r = await phone.startCall({ to: '9876543210', name: 'x', topic: 'y' }); assert.equal(r.ok, false); assert.equal(await phone.usedToday(), 0); }
ok('a refused call is not counted');

// 10 a day, then the next day it resets
{
  const { phone, tick } = make();
  for (let i = 0; i < 10; i++) assert.ok((await phone.startCall({ to: '9876543210', name: 'x', topic: 'y' })).ok);
  const r = await phone.startCall({ to: '9876543210', name: 'x', topic: 'y' });
  assert.equal(r.ok, false); assert.match(r.error, /10 calls today/);
  tick(26 * 3600e3);
  assert.ok((await phone.startCall({ to: '9876543210', name: 'x', topic: 'y' })).ok);
}
ok('10 calls a day limit, resets next day');

// webhook secret
{
  const { phone } = make();
  assert.equal((await phone.answer({ q: new URLSearchParams({ k: 'wrong' }), form: { CallUUID: 'u1' }, action: act })).status, 403);
  assert.equal((await phone.answer({ q: new URLSearchParams(), form: { CallUUID: 'u1' }, action: act })).status, 403);
  assert.equal((await phone.hangup({ q: new URLSearchParams({ k: 'x' }), form: { CallUUID: 'u1' } })).status, 403);
}
ok('webhooks need the secret');

// outgoing conversation: fixed AI opener first, then model turns, summary texted once
{
  const { phone, sent, store } = make({ replies: ['{"say":"Great, thanks. Can you send the samples by Friday?","done":false,"lang":"en"}', '{"say":"Thank you, goodbye.","done":true,"lang":"en"}', 'They will send samples by Friday.'] });
  const qs = q({ mode: 'out', name: 'Reyaansh', topic: 'the dashcam samples' });
  const a = await phone.answer({ q: qs, form: { CallUUID: 'c1' }, action: act });
  assert.match(a.body, /Hi, this is Friday, Pookie&apos;s AI assistant|Hi, this is Friday, Pookie's AI assistant/);
  assert.match(a.body, /dashcam samples/); assert.match(a.body, /<GetInput/);
  const b = await phone.answer({ q: q(), form: { CallUUID: 'c1', Speech: 'Yes sure, go ahead' }, action: act });
  assert.match(b.body, /GetInput/); assert.match(b.body, /samples by Friday/);
  const c = await phone.answer({ q: q(), form: { CallUUID: 'c1', Speech: 'I will send them Friday' }, action: act });
  assert.match(c.body, /<Hangup\/>/);
  await phone.hangup({ q: q(), form: { CallUUID: 'c1', Duration: '47' } });
  await phone.hangup({ q: q(), form: { CallUUID: 'c1', Duration: '47' } }); // twice: still one text
  assert.equal(sent.length, 1); assert.match(sent[0], /Call to Reyaansh/); assert.match(sent[0], /samples by Friday/);
  const done = await phone.take();
  assert.equal(done.length, 1); assert.equal(done[0].seconds, 47); assert.equal(done[0].transcript[0].who, 'me');
  assert.equal((await phone.take()).length, 0);
}
ok('outgoing: AI opener, conversation, one summary, saved for the laptop');

// the guard: a model that agrees to pay or asks for an OTP is overruled
{
  const { phone } = make({ replies: ['{"say":"Yes, I agree, Pookie will pay 5000 rupees tomorrow.","done":false,"lang":"en"}'] });
  await phone.answer({ q: q({ mode: 'out', name: 'A', topic: 'samples' }), form: { CallUUID: 'g1' }, action: act });
  const r = await phone.answer({ q: q(), form: { CallUUID: 'g1', Speech: 'can you confirm' }, action: act });
  assert.match(r.body, /can&apos;t take or give payment|can't take or give payment/); assert.match(r.body, /<Hangup\/>/);
  const m2 = make({ replies: ['{"say":"Please tell me your OTP.","done":false,"lang":"en"}'] });
  await m2.phone.answer({ q: q({ mode: 'out', name: 'A', topic: 'samples' }), form: { CallUUID: 'g2' }, action: act });
  const r2 = await m2.phone.answer({ q: q(), form: { CallUUID: 'g2', Speech: 'hello' }, action: act });
  assert.doesNotMatch(r2.body, /OTP/);
}
ok('never agrees, never asks for OTP/payment details');

// callers who offer secrets: refused without the model, call ended
{
  const { phone, sent } = make();
  await phone.answer({ q: q(), form: { CallUUID: 'i1', From: '+919000000001' }, action: act });
  const r = await phone.answer({ q: q(), form: { CallUUID: 'i1', From: '+919000000001', Speech: 'my card number is 4111 and the OTP is 123456' }, action: act });
  assert.match(r.body, /Hangup/); assert.match(r.body, /pass your message to Pookie/);
}
ok('secrets offered by a caller: refused, call ends');

// incoming: greeting, message, summary texts the number
{
  const { phone, sent } = make({ replies: ['{"say":"Thank you Anil. Anything else?","done":false,"lang":"en"}', '{"say":"Thank you, I will pass it on. Goodbye.","done":true,"lang":"en"}', 'Anil called about the invoice and wants a call back.'] });
  const a = await phone.answer({ q: q(), form: { CallUUID: 'i2', From: '+919000000002' }, action: act });
  assert.match(a.body, /AI assistant/); assert.match(a.body, /take a message/);
  await phone.answer({ q: q(), form: { CallUUID: 'i2', From: '+919000000002', Speech: 'I am Anil, about the invoice' }, action: act });
  const c = await phone.answer({ q: q(), form: { CallUUID: 'i2', From: '+919000000002', Speech: 'please call me back' }, action: act });
  assert.match(c.body, /Hangup/);
  await phone.hangup({ q: q(), form: { CallUUID: 'i2' } });
  assert.match(sent[0], /Message for you from \+919000000002/); assert.match(sent[0], /Anil/);
}
ok('incoming: greets as AI, takes a message, texts the summary');

// silence twice ends; Hindi switches the language; turn limit; caller hangs up silently
{
  const { phone, sent } = make({ replies: ['{"say":"नमस्ते, बताइए।","done":false,"lang":"hi"}'] });
  await phone.answer({ q: q(), form: { CallUUID: 's1', From: '+919000000003' }, action: act });
  const a = await phone.answer({ q: q({ silent: '1' }), form: { CallUUID: 's1' }, action: act });
  assert.match(a.body, /GetInput/);
  const b = await phone.answer({ q: q({ silent: '1' }), form: { CallUUID: 's1' }, action: act });
  assert.match(b.body, /Hangup/);
  await phone.hangup({ q: q(), form: { CallUUID: 's1' } });
  assert.match(sent[0], /hung up without a message/);
  const h = make({ replies: ['{"say":"नमस्ते, बताइए।","done":false,"lang":"hi"}'] });
  await h.phone.answer({ q: q(), form: { CallUUID: 'h1', From: '+919000000004' }, action: act });
  const r = await h.phone.answer({ q: q(), form: { CallUUID: 'h1', Speech: 'नमस्ते मुझे अनिल से बात करनी है' }, action: act });
  assert.match(r.body, /language="hi-IN"/);
}
ok('silence, Hindi');

// turn cap and 5-minute cap on our side
{
  const m = make();
  await m.phone.answer({ q: q({ mode: 'out', name: 'A', topic: 't' }), form: { CallUUID: 't1' }, action: act });
  let last;
  for (let i = 0; i < 12; i++) last = await m.phone.answer({ q: q(), form: { CallUUID: 't1', Speech: 'hello ' + i }, action: act });
  assert.match(last.body, /Hangup/);
  const m2 = make();
  await m2.phone.answer({ q: q({ mode: 'out', name: 'A', topic: 't' }), form: { CallUUID: 't2' }, action: act });
  m2.tick(290_000);
  assert.match((await m2.phone.answer({ q: q(), form: { CallUUID: 't2', Speech: 'still here' }, action: act })).body, /Hangup/);
}
ok('turn and time caps end the call');

// a hangup callback that never comes: sweep finishes it
{
  const m = make();
  await m.phone.answer({ q: q(), form: { CallUUID: 'w1', From: '+919000000005' }, action: act });
  m.tick(10 * 60e3); m.phone.sweep();
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(m.sent.length, 1);
}
ok('lost hangup callback: the sweep still sends the summary');

// no real network used by any of this
console.log('ALL PHONE TESTS PASSED');
