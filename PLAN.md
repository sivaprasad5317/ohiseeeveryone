# Oh I See Everyone: build plan

## How it works (one GitHub Actions run, every 15 min, 07:00–24:00 IST)

```
Telegram getUpdates (stored offset) ─► commands.py ─► Sheet (Posts / Config / Watchlist / Feeds)
RSS feeds (every run) ─┐
IG Business Discovery (≤ every 2h) ─┼─► ranker.py (normalise + fuzzy dedupe + Gemini grouping, score)
Your links / /topic ───┘                 │
                                          ▼
                    gemini.py (strict JSON → pydantic, 3 retries, rumour + safety rules)
                                          ▼
          imagegen.py (Cloudflare FLUX.2 klein 4B, background only, name filter) ─► composer/ (Pillow)
                                          ▼
              storage.py (commit images/YYYY/MM/<id>/ to this repo, check raw URL = 200)
                                          ▼
          telegram_bot.py: album preview + captions + buttons ─► you approve
                                          ▼
          scheduler.py (next free slot, rolling-24h limit, hard cap 25) ─► meta.py (FB + IG)
```

## Verified facts (5 Dec 2026)

| Thing | Choice | Why |
|---|---|---|
| Image model | `@cf/black-forest-labs/flux-2-klein-4b` (env `CF_IMAGE_MODEL`) | 26.05 neurons per 512×512 output tile. A 1024×1280 background is 6 tiles ≈ **156 neurons**, so 10 posts + regenerations ≈ 3,000 of the free 10,000/day. Multipart form input (prompt, width, height, seed, guidance), 4 fixed steps, base64 JSON output. |
| Rejected | flux-2-klein-9b | ≈1,420 neurons per image, only ~7/day free. |
| Rejected | flux-1-schnell | Cheapest (~96 neurons at 8 steps) but square 1024 only, so a 4:5 crop loses detail. Kept as a fallback option in env. |
| Graph API | `v26.0` (env `GRAPH_API_VERSION`) | Latest stable, released 29 Jul 2026. |
| Gemini | env `GEMINI_MODEL` | Google's docs pages are blocked from my sandbox, so I couldn't confirm the free model list. The tool calls the free `models.list` endpoint at startup, checks your chosen model exists, and the README shows how to confirm it is free in AI Studio. |

## Safe daily limits (tracked in Config counters, alert on Telegram when hit)

- Cloudflare neurons: stop at 7,000/day (free 10,000). About 45 images.
- Gemini calls: stop at 150/day (well under free daily quotas).
- Meta calls: stop at 600/day. IG publishes: hard cap 25, plus checking `content_publishing_limit`.

## File tree

```
ohiseeeveryone/
├─ .github/workflows/run.yml        # cron */15 01:30–18:29 UTC (= 07:00–23:59 IST) + workflow_dispatch
├─ app/
│  ├─ __main__.py                   # python -m app run|fetch|draft|render --sample|post --id N [--dry-run]
│  ├─ main.py                       # orchestrates one run (a–e)
│  ├─ config.py                     # env + Config sheet values, safe limits
│  ├─ models.py                     # pydantic: Draft JSON, Story, Post
│  ├─ sheets.py                     # gspread wrapper (Stories, Posts, Feeds, Watchlist, Config)
│  ├─ sources_rss.py                # feedparser, default feed list
│  ├─ sources_ig.py                 # Business Discovery, 2h throttle
│  ├─ ranker.py                     # normalise, rapidfuzz dedupe, freshness/sources/mine score
│  ├─ safety.py                     # rumour rules, sensitive topics, real-name filter for prompts
│  ├─ gemini.py                     # JSON drafting, retries, validation
│  ├─ imagegen.py                   # Cloudflare Workers AI
│  ├─ composer/
│  │  ├─ spec.py                    # CardSpec
│  │  ├─ fonts.py                   # bundled OFL fonts, weights, glyph fallback
│  │  ├─ themes.py                  # maroon_gold, teal_navy, neon, festive
│  │  ├─ effects.py                 # gold gradient, bevel, stroke, shadow, glow, vignette, auto-fit
│  │  ├─ ornaments.py               # dividers, ornate frame, ribbon, rumour seal, brush, footer
│  │  ├─ templates.py               # boxoffice, announcement, headline, event + carousel slides
│  │  └─ placeholder.py             # offline stage background for tests/samples
│  ├─ storage.py                    # git commit images, raw URL check
│  ├─ telegram_bot.py               # Bot API calls (album, buttons, edits)
│  ├─ commands.py                   # all /commands + button callbacks
│  ├─ scheduler.py                  # slots, rolling-24h limit, expiry
│  └─ meta.py                       # FB + IG single/carousel, idempotent, delete
├─ assets/
│  ├─ fonts/                        # Cinzel, Cinzel Decorative, Playfair Display, Montserrat, Oswald (+ OFL licences)
│  ├─ ornaments/brush_stroke.png    # generated once by tools/make_assets.py
│  └─ reference/sample_boxoffice.jpg  # ← you add this
├─ images/YYYY/MM/<id>/             # published cards (public raw URLs)
├─ samples/                         # design review renders
├─ tests/                           # pytest, all HTTP mocked
├─ tools/make_assets.py
├─ .env.example  requirements.txt  README.md
```

## Order of work

1. Composer + 16 samples (4 templates × 4 themes) + rumour + carousel slides on a placeholder background. ← now
2. One real AI background (needs your Cloudflare account ID + token).
3. **Wait for your OK on the design.**
4. Everything else, tests, mocked dry run.
