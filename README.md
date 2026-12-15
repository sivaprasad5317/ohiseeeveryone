# Oh I See Everyone: news bot 🎬

Finds celebrity news, designs a movie-poster style card, and sends it to you on Telegram.
**Nothing is posted until you tap ✅ Approve.** Approved posts go out to Instagram (@ohiseeeveryone) and
the Facebook Page at your next posting slot.

*Bollywood. Hollywood. South Cinema. Everything Celebrities.*

---

## 🚫 Zero-cost rules (read this first)

This runs entirely on free tiers. To keep it that way:

- **Never link a billing account to Google Cloud**, and never start a Google Cloud "free trial" (it asks for a card).
- **Never upgrade Cloudflare to Workers Paid.**
- Never add a card to Gemini / AI Studio. If a free quota runs out, calls simply fail until midnight; you're never charged.
- Keep this repo **public**: GitHub Actions is free and unlimited for public repos.

The bot also counts its own daily usage and stops well below every free limit, then tells you on Telegram.

| Service | Free limit | Bot stops at | Typical day |
|---|---|---|---|
| Cloudflare Workers AI | 10,000 neurons/day | 7,000 | ~1,600 (10 images) |
| Gemini API (free tier) | daily request quota, see AI Studio | 150 calls | ~20–40 |
| Meta Graph API | rate limited per Page | 600 calls | ~50–100 |
| Instagram publishing | 25 posts / 24h (Meta's limit) | your limit (default 7), hard cap 25 | 7 |
| Google Sheets API | 60 writes/min | ~10 writes/run | tiny |
| GitHub Actions | unlimited (public repo) | n/a | ~70 short runs |

---

## 📱 Setup

Follow **[SETUP.md](SETUP.md)**. It walks through every account and key, phone-friendly.
All keys go into **GitHub → Settings → Secrets and variables → Actions**, never into a chat.

`GEMINI_MODEL` is optional: if you leave it empty, the bot picks a stable Flash model your key can use.

## 🧪 Dry run, then go live (all from Telegram)

1. **One-time:** turn on instant Telegram control (SETUP.md step 9). After that you never need GitHub on your phone.
2. Send `/check`: every connection is tested and you get ✅/❌ for each.
3. Send `/run`: it picks the single best fresh story and drafts it. Tap the buttons to try them.
   The bot starts in **dry run** 🧪: nothing is ever posted to Instagram or Facebook.
4. Send `/live` and tap **Yes, go live**. From then on approved posts are really published at your slots.
   Send `/dryrun` to go back to testing, or `/pause` to stop everything.

⏱ **Replies take about a minute.** 👀 on your message means the bot got it; GitHub then needs ~1 minute
to start. Without step 9, replies wait for the 15-minute schedule (07:00 to midnight IST).

`/live` and `/dryrun` win over the old `LIVE` GitHub variable. Ticking **dry run** in a manual GitHub run
always forces dry run for that run.

---

## ⏰ When things post

- **Right now:** tap 🚀 Post now, or send `/post 12`. Works any time of day or night.
- **At a slot:** tap ✅ Approve (slot), or send `/post 12 later`. It goes out at the next free slot
  (default 09:00, 11:00, 13:00, 15:00, 17:30, 19:30, 21:30 IST; change with `/slots`). One post per slot.
  A slot stays open for 3 hours, and slots are checked every 15 minutes from 07:00 to midnight IST.
- **Nothing ever posts without your OK.** Drafts and approvals left for 12 hours expire.
- **Automatic checks (`/auto on`):** at 09:00, 13:00, 16:00 and 21:00 IST the bot finds one fresh story and
  sends you the draft. Tap ✅ Approve and it posts within a minute (if you approve within 3 hours of the check;
  later than that, it waits for the next slot). Ignore it and it's skipped at the next check. Approved posts are
  never skipped. A check missed by more than 2 hours (e.g. GitHub was late) is not done late.
- **On-time checks:** GitHub's own 15-minute timer often runs hours late, so the Cloudflare relay (SETUP.md step 9)
  also starts the bot every 15 minutes from 06:30 to 00:15 IST. Re-run **telegram-setup → connect** once after
  updating to turn this timer on (Cloudflare free plan, no card).
- **Background cost:** with auto off, the 15-minute checks use no AI and no Meta calls unless an approved
  post is due. With `/auto on`, AI is used only at the check times: one draft per check.

## 📲 Phone cheat sheet

| Send this | What happens |
|---|---|
| a link | Drafts that story now (top priority) |
| a photo or video with caption `/direct <your caption>` | Posts it right now to Instagram + Facebook with YOUR caption, word for word (Instagram keeps the first 5 hashtags) |
| a photo or video with caption `/ig <caption>` / `/fb <caption>` | Instagram only / Facebook only, posted now. Both lines in one caption (each on its own line) = a different caption on each |
| a photo or video with caption `/asis <your caption>` | Same, but shows it first with 🚀 Post now / ✅ Approve buttons |
| 2–10 photos sent together as one album, caption on one of them | One carousel post (works with `/direct`, `/asis` or a plain caption). Videos in an album are left out |
| a photo or video **with a caption** (link and/or words) | Your own media: captions are written for it; photo posts as a single image, video as a Reel. Only media you own or may use, max 20 MB |
| `/topic Two stars spotted at a studio` | Drafts from your text (marked RUMOUR unless an outlet confirms it) |
| `/find` | Top 5 fresh stories with "Draft" buttons |
| `/queue` · `/next` | What's waiting / what posts next |
| `/post 12` · `/post 12 later` | Post #12 right now / approve it for the next slot |
| `/skip 12` | Drop it |
| `/format 12 single` · `/format default single` | One draft, or all new drafts: single or carousel |
| `/theme 12 neon` | maroon_gold, teal_navy, neon, festive (re-renders) |
| `/template 12 event` | boxoffice, announcement, headline, event (re-renders) |
| `/edit 12 title Big Win` | Fields: kicker, title, stat_value, stat_label, ribbon_text, headline, ig, fb |
| `/delete 12` | Deletes the Facebook post; tries Instagram, or sends you the link to delete it in the app |
| `/watch @page` · `/unwatch @page` · `/watchlist` | Instagram pages to watch for leads (Business/Creator only) |
| `/feeds` · `/feedadd <url>` · `/feedremove 3` | RSS feeds |
| `/limit` · `/limit 5` | Posts in last 24h / set max (1–25) |
| `/slots 09:00,13:00,19:30` | Posting times (IST) |
| `/run` | Finds ONE fresh story and drafts it |
| `/auto on` · `/auto off` | Automatic news checks (off by default): ONE draft at each check time, posted only if you approve |
| `/autotimes 09:00,13:00,16:00,21:00` | When the automatic checks happen (IST) |
| `/cleanup` | Removes unused stories and skipped/expired posts from the Sheet |
| `/check` | Tests every key and connection |
| `/live` · `/dryrun` | Really post (asks to confirm) / test mode, never posts |
| `/pause` · `/resume` · `/status` · `/help` | Status shows mode, usage and whether instant control is on |

**Draft buttons:** 🚀 Post now · ✅ Approve (slot) · 🖼 Single · 🎠 Carousel · 🎨 New image · 🎭 Change theme · 🧩 Change template · ✍️ New text · ⏭ Skip

---

## 🛡 Accuracy rules built in

- **Confirmed** only if at least one established outlet reports it. Instagram-only or gossip-only stories are
  **rumour**: captions say "reportedly" / "buzz is", the card gets a RUMOUR / REPORTEDLY seal, and the draft shows ⚠️ RUMOUR.
- Box office numbers must appear in the source text (otherwise the stat box is dropped); estimates are labelled.
- Deaths, health, arrests, crimes and pregnancies are skipped unless a **major** outlet reports them.
  Nothing involving minors in a gossip context.
- Every caption is rewritten in our words with a `Source: <outlet>` credit.
- AI images never get a real person's name, and the prompt is checked before generating. No photos are ever used.
- Instagram watchlist posts are leads only: their images and captions are never reused.

## 🎨 The look

Cloudflare AI paints only the background scene (no text, space left for text). Everything else is drawn by
Pillow: gold gradient titles with bevel and glow, red brush underline, ornate stat box, gold ribbon, and the
`—— OH I SEE EVERYONE ——` footer. Free OFL fonts are bundled in `assets/fonts`.
Samples: `samples/placeholder/_sheet_all.jpg`.

Templates: `boxoffice`, `announcement`, `headline`, `event` (+ rumour seal on any).
Themes: `maroon_gold` (default), `teal_navy`, `neon`, `festive`. Size 1080×1350.

## 🗂 Where things live

- **Google Sheet:** Stories, Posts, Feeds, Watchlist, Config (the bot creates the tabs). You can edit Config there too.
- **Images:** the `media` branch of this repo, under `images/YYYY/MM/<id>/`. That branch is rebuilt as a single
  commit each run and old images are pruned, so the repo stays small. Meta gets commit-pinned
  `raw.githubusercontent.com` URLs, checked for HTTP 200 before posting.

## 🔧 Troubleshooting

- **"Session has expired" / code 190:** your Meta token stopped working (it can also be cancelled by a Facebook
  password change or "log out everywhere"). Make a new Page token (SETUP.md step 6: Explorer → Extend →
  `me/accounts`), update the `META_PAGE_TOKEN` secret, send `/check`, then `/post <id>` for anything that failed.
  The bot checks the token once a day and warns you a week before it expires.

- **No 👀 on my messages:** instant control is off or broken. Run Actions → **telegram-setup** → `connect`
  again and read the log. `disconnect` switches back to the 15-minute schedule.
- **"Couldn't start the bot on GitHub":** `GH_DISPATCH_TOKEN` expired or lacks *Actions: Read and write*. Make a new one.

| Problem | Fix |
|---|---|
| No Telegram messages at all | Open your bot and tap **Start**. Check `TELEGRAM_CHAT_ID` is your numeric ID from @userinfobot. |
| `check` says a secret is missing | Secret names must match exactly (see SETUP.md step 7). |
| Google Sheet ❌ "PERMISSION_DENIED" / 404 | Share the Sheet with the service account email as **Editor**; check `SHEET_ID`. Enable Sheets + Drive APIs. |
| Gemini ❌ model not found | Delete the `GEMINI_MODEL` variable (auto-pick) or copy a name from the error message. |
| Gemini 429 | Free quota used up for today; the bot retries next run. |
| Cloudflare ❌ | Token must come from the **Workers AI** template; `CF_ACCOUNT_ID` is the long ID in the dashboard URL. |
| "Placeholder background" in a draft | Cloudflare failed or the daily safe limit was hit. Tap 🎨 New image later. |
| Meta error code 190 | Token expired or revoked: redo SETUP.md step 6c and update `META_PAGE_TOKEN`. |
| Meta error code 10 / 200 | A permission is missing: regenerate the token with every permission in SETUP.md step 6c. |
| "Instagram linked ❌" | Instagram must be a Business account linked to the Page (SETUP.md step 6a). |
| "IG_USER_ID secret is different" | Harmless: the bot uses the account linked to your Page. Set the secret to the number shown, or delete it. |
| Business Discovery fails for a handle | That page must be a public Business/Creator account. |
| Push to media branch fails | Repo → Settings → Actions → General → Workflow permissions → **Read and write**. |
| Bot stopped after ~60 days | GitHub pauses schedules in quiet repos: Actions → run → **Enable workflow**. |
| Feed shows ❌ in `/feeds` | The site changed its RSS. `/feedremove N`, then `/feedadd` a working URL. |

## 💻 For developers

Relay test: `node tests/js/worker.test.mjs`.

```bash
pip install -r requirements.txt
cp .env.example .env              # fill in for local runs
python -m app check               # test keys
python -m app run --dry-run --local data/state.json   # local JSON instead of the Sheet
python -m app fetch | draft | post --id N [--dry-run]
python -m app render --sample [--bg some.jpg]
python tools/mock_dry_run.py      # whole flow against a fake internet, no keys needed
pytest -q                         # tests (all HTTP mocked)
```

Image model: `@cf/black-forest-labs/flux-2-klein-4b` (≈160 neurons per 1024×1280 background).
Graph API: `v26.0`. Both are settable via repo variables `CF_IMAGE_MODEL` and `GRAPH_API_VERSION`.
