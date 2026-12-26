// The phone as a remote for the laptop. The laptop's orb holds a line open here (it only ever calls out); the phone's "Laptop" page sends it words, yes/no, stop, lock
// and "show me the screen", and reads back what Friday says. Everything is kept in memory only, for minutes, and nothing works without the passcode.
import { timingSafeEqual, createHash } from 'node:crypto';

const COMMAND_MS = 45_000; // an old command never runs later
const ONLINE_MS = 45_000;
const WATCH_MS = 12_000;
const SHOT_MS = 60_000;
const FEED_MS = 30 * 60_000;
const KINDS = new Set(['text', 'answer', 'stop', 'lock', 'screen']);

export function createRemote({ now = Date.now, holdMs = 20_000 } = {}) {
  let commands = [], waiters = [], seen = 0, watched = 0, state = null, feed = [], shot = null, next = 0;
  const watching = () => now() - watched < WATCH_MS;
  const wake = () => { const w = waiters; waiters = []; w.forEach((f) => f()); };
  const online = () => now() - seen < ONLINE_MS;
  return {
    // the orb: wait for something to do
    async link() {
      seen = now();
      const was = watching();
      if (!commands.length && !was) await new Promise((r) => { const t = setTimeout(r, holdMs); waiters.push(() => { clearTimeout(t); r(); }); });
      else if (!commands.length) await new Promise((r) => { const t = setTimeout(r, Math.min(holdMs, 8000)); waiters.push(() => { clearTimeout(t); r(); }); });
      seen = now();
      const out = commands.filter((c) => now() - c.at < COMMAND_MS).map(({ at, ...c }) => c);
      commands = [];
      return { watching: watching(), commands: out };
    },
    // the orb: what the page should show
    push(b) {
      seen = now();
      if (b.state && typeof b.state === 'object') state = b.state;
      if (Array.isArray(b.feed)) feed = b.feed.slice(-30).map((f) => ({ n: Number(f.n) || 0, who: f.who === 'you' ? 'you' : 'friday', text: String(f.text || '').slice(0, 1500) }));
      if (typeof b.shot === 'string' && b.shot) shot = { at: now(), jpg: Buffer.from(b.shot, 'base64') };
      return { ok: true };
    },
    // the phone
    view(b) {
      const fresh = !watching();
      watched = now();
      if (fresh) wake();
      if (shot && now() - shot.at > SHOT_MS) shot = null;
      const since = Number(b.since) || 0;
      return { online: online(), state: online() ? state : null, feed: feed.filter((f) => f.n > since && now() - f.n < FEED_MS), shot: shot ? shot.at : 0 };
    },
    send(b) {
      if (!KINDS.has(b.kind)) return { ok: false, error: 'unknown command' };
      if (!online()) return { ok: false, error: 'offline' };
      const text = String(b.text || '').trim().slice(0, 600);
      if (b.kind === 'text' && !text) return { ok: false, error: 'empty' };
      watched = now();
      commands = [...commands, { id: String(b.id || '').slice(0, 80), kind: b.kind, text, yes: b.yes === true, n: ++next, at: now() }].slice(-10);
      if (b.kind === 'screen') shot = null;
      wake();
      return { ok: true };
    },
    picture() { return shot && now() - shot.at <= SHOT_MS ? shot.jpg : null; },
  };
}

// Wrong passcodes: ten in 15 minutes from one address and that address waits.
export function createGate(passcode, { now = Date.now, tries = 10, windowMs = 15 * 60_000 } = {}) {
  const bad = new Map();
  const hash = (s) => createHash('sha256').update(String(s)).digest();
  const want = hash(passcode);
  return (given, who) => {
    const t = now(), b = bad.get(who);
    if (b && t - b.at > windowMs) bad.delete(who);
    if ((bad.get(who)?.n || 0) >= tries) return 'wait';
    if (!passcode || timingSafeEqual(hash(given ?? ''), want)) return 'ok';
    if (given) { // no passcode at all is just a page that hasn't asked for it yet
      if (bad.size > 5000) bad.clear();
      const e = bad.get(who) || { n: 0, at: t };
      bad.set(who, { n: e.n + 1, at: e.at });
    }
    return 'no';
  };
}

async function body(req, most) {
  const parts = [];
  let size = 0;
  for await (const c of req) { size += c.length; if (size > most) throw new Error('request too large'); parts.push(c); }
  return size ? JSON.parse(Buffer.concat(parts).toString('utf8')) : {};
}

// /api/remote/*: called after the passcode was checked. Off entirely when no passcode is set.
export async function remoteRoute(remote, req, res, send, { passcode, fromOrb }) {
  const path = req.url.split('?')[0].slice('/api/remote/'.length);
  if (!passcode || req.method !== 'POST') return send(res, 404, { error: 'unknown route' });
  const plain = { 'Cache-Control': 'no-store' };
  if (path === 'link' && fromOrb) return send(res, 200, await remote.link(), plain);
  if (path === 'push' && fromOrb) return send(res, 200, remote.push(await body(req, 3_000_000)), plain);
  if (path === 'view') return send(res, 200, remote.view(await body(req, 10_000)), plain);
  if (path === 'send') { const out = remote.send(await body(req, 10_000)); return send(res, out.ok ? 200 : 409, out, plain); }
  if (path === 'shot') { const jpg = remote.picture(); return jpg ? send(res, 200, jpg, { ...plain, 'Content-Type': 'image/jpeg' }) : send(res, 404, { error: 'no picture' }, plain); }
  return send(res, 404, { error: 'unknown route' });
}
