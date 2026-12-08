// node tests/js/worker.test.mjs  — exercises bridge/worker.js with fake Telegram/GitHub/KV
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import worker from "../../bridge/worker.js";

const sha = (t) => createHash("sha256").update(t).digest("hex");
const kv = new Map();
const env = {
  TELEGRAM_BOT_TOKEN: "123:abc", GH_TOKEN: "ghp", GH_REPO: "o/r", GH_BRANCH: "main", OWNER_CHAT_ID: "42",
  UPDATES: {
    put: async (k, v) => kv.set(k, v), get: async (k) => kv.get(k) ?? null, delete: async (k) => kv.delete(k),
    list: async ({ prefix }) => ({ keys: [...kv.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })) }),
  },
};
const calls = [];
globalThis.fetch = async (url, init) => { calls.push([url, JSON.parse(init.body)]); return new Response(null, { status: url.includes("github") ? 204 : 200 }); };
const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
const hook = (u, secret = sha("123:abc:webhook").slice(0, 64)) =>
  worker.fetch(new Request("https://w/telegram", { method: "POST", headers: { "x-telegram-bot-api-secret-token": secret }, body: JSON.stringify(u) }), env, ctx);

// wrong secret → 403
assert.equal((await hook({ update_id: 1 }, "nope")).status, 403);
// stranger → ignored, nothing stored, no run
assert.equal((await hook({ update_id: 2, message: { message_id: 5, chat: { id: 7 }, from: { id: 7 }, text: "/pause" } })).status, 200);
assert.equal(kv.size, 0);
// owner message → stored, 👀 reaction, GitHub run started
await hook({ update_id: 3, message: { message_id: 6, chat: { id: 42 }, from: { id: 42 }, text: "/status" } });
await hook({ update_id: 4, callback_query: { id: "cb", data: "ap:1", from: { id: 42 }, message: { message_id: 9, chat: { id: 42 } } } });
await Promise.all(waits);
assert.equal(kv.size, 2);
assert.ok(calls.some(([u, b]) => u.endsWith("/setMessageReaction") && b.reaction[0].emoji === "👀"));
assert.ok(calls.some(([u, b]) => u.endsWith("/answerCallbackQuery") && b.callback_query_id === "cb"));
const runs = calls.filter(([u]) => u.includes("api.github.com/repos/o/r/actions/workflows/run.yml/dispatches"));
assert.equal(runs.length, 2);
assert.deepEqual(runs[0][1], { ref: "main", inputs: { command: "run", dry_run: "false", source: "telegram" } });
// pull needs the key that Python derives (sha256("<token>:bridge"))
assert.equal((await worker.fetch(new Request("https://w/pull"), env, ctx)).status, 403);
const key = sha("123:abc:bridge");
const pulled = await (await worker.fetch(new Request("https://w/pull", { headers: { "x-bridge-key": key } }), env, ctx)).json();
assert.deepEqual(pulled.updates.map((u) => u.update_id), [3, 4]);
// ack deletes
await worker.fetch(new Request("https://w/ack", { method: "POST", headers: { "x-bridge-key": key }, body: JSON.stringify({ ids: [3, 4] }) }), env, ctx);
assert.equal(kv.size, 0);
console.log("worker.js: all checks passed");

// cron timer starts a run with source "timer"
calls.length = 0;
const w2 = [];
await worker.scheduled({ cron: "*/15 1-18 * * *" }, env, { waitUntil: (p) => w2.push(p) });
await Promise.all(w2);
assert.equal(calls[0][1].inputs.source, "timer");
console.log("worker.js: timer ok");
