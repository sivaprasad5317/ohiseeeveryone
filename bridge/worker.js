// Oh I See Everyone: Telegram → GitHub bridge (Cloudflare Workers free plan, no card).
//
// 1. Telegram sends every message/button tap here (webhook).
// 2. We keep it in KV (only from the owner's chat) and react instantly (👀 / "On it…").
// 3. We start the GitHub workflow right away, so you don't wait for the 15-min timer.
// 4. The workflow pulls the saved updates from /pull and acks them on /ack.
// 5. A Cloudflare timer (cron) starts the bot every 15 minutes, because GitHub's own timer often runs
//    hours late. That's what makes the automatic news checks and posting slots happen on time.
//
// Deployed and configured automatically by .github/workflows/telegram-setup.yml.

const enc = new TextEncoder();

async function sha256(text) {
  const d = await crypto.subtle.digest("SHA-256", enc.encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function tg(env, method, body) {
  return fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function startRun(env, source = "telegram") {
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/run.yml/dispatches`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${env.GH_TOKEN}`,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "oise-telegram-bridge",
      "content-type": "application/json",
    },
    body: JSON.stringify({ ref: env.GH_BRANCH || "main", inputs: { command: "run", dry_run: "false", source } }),
  });
  if (r.status !== 204) {
    const t = (await r.text()).slice(0, 200);
    await tg(env, "sendMessage", {
      chat_id: env.OWNER_CHAT_ID,
      text: `⚠️ Couldn't start a run on GitHub (HTTP ${r.status}). If this keeps happening, the GH_DISPATCH_TOKEN may have expired.\n${t}`,
    });
  }
}

async function acknowledge(env, u) {
  if (u.callback_query) {
    return tg(env, "answerCallbackQuery", { callback_query_id: u.callback_query.id, text: "⏳ On it… (about a minute)" });
  }
  if (u.message) {
    return tg(env, "setMessageReaction", {
      chat_id: u.message.chat.id,
      message_id: u.message.message_id,
      reaction: [{ type: "emoji", emoji: "👀" }],
    });
  }
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname === "/telegram" && request.method === "POST") {
      const expected = (await sha256(`${env.TELEGRAM_BOT_TOKEN}:webhook`)).slice(0, 64);
      if (request.headers.get("x-telegram-bot-api-secret-token") !== expected) return new Response("forbidden", { status: 403 });
      const u = await request.json();
      const from = u.message?.from?.id ?? u.callback_query?.from?.id;
      const chat = u.message?.chat?.id ?? u.callback_query?.message?.chat?.id;
      if (String(from) !== String(env.OWNER_CHAT_ID) || String(chat) !== String(env.OWNER_CHAT_ID)) {
        return new Response("ok"); // strangers: ignored, nothing stored, no run started
      }
      const key = "u:" + String(u.update_id).padStart(12, "0");
      await env.UPDATES.put(key, JSON.stringify(u), { expirationTtl: 3 * 24 * 3600 });
      ctx.waitUntil(Promise.allSettled([acknowledge(env, u), startRun(env)]));
      return new Response("ok");
    }

    const pullKey = await sha256(`${env.TELEGRAM_BOT_TOKEN}:bridge`);
    if (url.pathname === "/pull" || url.pathname === "/ack") {
      if (request.headers.get("x-bridge-key") !== pullKey) return new Response("forbidden", { status: 403 });
    }

    if (url.pathname === "/pull") {
      const list = await env.UPDATES.list({ prefix: "u:" });
      const updates = [];
      for (const k of list.keys.slice(0, 100)) {
        const v = await env.UPDATES.get(k.name);
        if (v) updates.push(JSON.parse(v));
      }
      updates.sort((a, b) => a.update_id - b.update_id);
      return json({ updates });
    }

    if (url.pathname === "/ack" && request.method === "POST") {
      const { ids = [] } = await request.json();
      await Promise.all(ids.slice(0, 200).map((id) => env.UPDATES.delete("u:" + String(id).padStart(12, "0"))));
      return json({ ok: true, deleted: ids.length });
    }

    return new Response("Oh I See Everyone bridge is running ✅");
  },

  // Cloudflare cron trigger (free plan): reliable 15-minute timer for slots and automatic news checks.
  async scheduled(event, env, ctx) {
    ctx.waitUntil(startRun(env, "timer"));
  },
};
