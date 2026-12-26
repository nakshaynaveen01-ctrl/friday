// One memory for every Friday: the orb, the web page and WhatsApp share one conversation and one list of facts.
// It lives in the online copy's database. The laptop has no database keys: it asks the online copy (same passcode), so this file runs in both places.
import { createHash } from 'node:crypto';

const PRIVATE = /pass ?word|passcode|\botp\b|\bcvv\b|\bpin\b|card number|account number|aadhaar|api key|\bsecret\b|\btokens?\b|\b[A-Za-z0-9_-]{32,}\b/i;
export const isPrivate = (t) => PRIVATE.test(String(t || ''));
const line = (t, n) => String(t ?? '').trim().slice(0, n);

export function createShared({ mem, channel, summarize, online = null, now = Date.now }) {
  let readyAt = 0, missedAt = 0; // the laptop only: when the online copy last answered for this, and when it last didn't
  const fold = () => mem.maybeSummarize(channel, summarize).catch((e) => console.error('[shared] summary', e.message));

  async function relay(path, body, ms) {
    const r = await fetch(online.url + path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'x-friday-passcode': online.passcode, ...(online.job ? { 'x-friday-job': '1' } : {}) }, body: JSON.stringify(body), signal: AbortSignal.timeout(ms) });
    if (!r.ok) throw new Error(`online copy ${r.status}`);
    return r.json();
  }

  // The last lines of the one conversation, for the page.
  async function recent(n = 10) {
    if (online && !mem.enabled) {
      try { const out = await relay('/api/memory/recent', {}, 6000); readyAt = now(); return out; }
      catch (e) { readyAt = 0; missedAt = now(); console.warn('[shared] online copy not reached:', e.message); }
    }
    const rows = await mem.recentMessages(channel, n);
    return { shared: mem.enabled, messages: rows.map(({ role, content }) => ({ role, content })) };
  }

  async function add(user, assistant) {
    if (isPrivate(user) || isPrivate(assistant)) return [];
    const ids = await mem.addTurn(channel, user, assistant);
    fold();
    return ids;
  }

  // The orb brings what was said on the laptop and what it was taught, and takes home what is new elsewhere.
  async function sync({ turns = [], add: facts = [], drop = [], cursor = null, have = '' } = {}) {
    const mine = new Set();
    for (const t of (Array.isArray(turns) ? turns : []).slice(0, 20)) {
      const id = String(t?.id || ''), user = line(t?.user, 4000), assistant = line(t?.assistant, 4000);
      if (!/^[\w-]{8,40}$/.test(id) || !user || !assistant || isPrivate(user) || isPrivate(assistant)) continue;
      if (!(await mem.firstSeen(`turn:${id}`))) continue; // sent twice because an answer got lost on the way
      try { for (const x of await mem.addTurn(channel, user, assistant)) mine.add(x); }
      catch (e) { await mem.unsee(`turn:${id}`).catch(() => {}); throw e; }
    }
    if (mine.size) fold();
    const texts = (list) => (Array.isArray(list) ? list : []).slice(0, 100).map((f) => line(f, 300)).filter(Boolean);
    if (texts(drop).length) await mem.removeFacts(texts(drop));
    for (const f of texts(facts)) if (!isPrivate(f)) await mem.addFact(f, 'fact');
    const rows = await mem.since(channel, Number.isFinite(cursor) ? cursor : null);
    const known = { facts: (await mem.listFacts('fact')).map((r) => r.fact), rules: (await mem.listFacts('rule')).map((r) => r.fact) };
    const mark = createHash('sha1').update(JSON.stringify(known)).digest('hex').slice(0, 12);
    return {
      rows: rows.filter((r) => !mine.has(r.id)).map((r) => ({ role: r.role, content: r.content.slice(0, 1500), at: Date.parse(r.created_at) || 0 })),
      cursor: rows.length ? rows[rows.length - 1].id : cursor ?? 0,
      mark, ...(mark === have ? {} : known), summary: await mem.getSummary(channel),
    };
  }

  return {
    recent, add, sync,
    // Can the online copy answer a page opened on the laptop? Then the whole turn goes there: one brain, one history, one place that holds a prepared mail.
    async online() {
      if (!online || mem.enabled) return false;
      if (now() - readyAt >= 10 * 60_000 && now() - missedAt >= 60_000) await recent(); // not asked for a while: look again (after a miss, only once a minute)
      return now() - readyAt < 10 * 60_000;
    },
    async ask(text) {
      const out = await relay('/api/chat', { shared: true, messages: [{ role: 'user', content: text }] }, 90_000);
      readyAt = now();
      return out;
    },
    // Did it surely never arrive? Only then may the laptop answer by itself: anything else could do the same thing twice.
    neverArrived(e) {
      const never = ['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'ENETUNREACH', 'EHOSTUNREACH', 'UND_ERR_CONNECT_TIMEOUT'].includes(e.cause?.code) || /^online copy (401|404)$/.test(e.message);
      if (never) { readyAt = 0; missedAt = now(); }
      return never;
    },
    // A fact the laptop's own copy saved, passed on.
    tell: (facts) => (online?.job && !mem.enabled && facts.length ? relay('/api/memory/sync', { add: facts, cursor: Number.MAX_SAFE_INTEGER }, 20_000).catch((e) => console.warn('[shared] fact not passed on:', e.message)) : null),
  };
}
