# Setup guide (phone-friendly)

Do the steps in order. Each one gives you one or two values. **Don't paste any of them into a chat.** They all go into GitHub Secrets in step 7.

> 🚫 **Zero-cost rules.** Never add a card or billing account anywhere. Never link billing to Google Cloud, never click "Upgrade" or "Workers Paid" in Cloudflare, and never accept a Google Cloud "free trial" (it asks for a card). If any screen asks for a card, stop and tell me.

Tip: some of these sites work better on a phone if you switch your browser to "Desktop site".

---

## 1. GitHub repo (5 min)

1. Sign in at github.com and tap **+ → New repository**.
2. Name it `ohiseeeveryone`, choose **Public**, and leave every box unticked (no README).
3. Tap **Create repository**.
4. Send me the repo address (e.g. `yourname/ohiseeeveryone`). I'll push the code there.

Why public: GitHub Actions is free and unlimited for public repos, and Instagram needs public image URLs. Your keys stay private in Secrets.

## 2. Telegram bot (3 min)

1. In Telegram, open **@BotFather** and send `/newbot`.
2. Give it a name (e.g. `Oh I See Everyone Desk`) and a username ending in `bot`.
3. BotFather replies with a token like `123456:ABC...`. → **TELEGRAM_BOT_TOKEN**
4. Open **@userinfobot** and send it anything. It replies with your numeric ID. → **TELEGRAM_CHAT_ID**
5. Open your new bot and tap **Start** (bots can't message you until you do).

## 3. Cloudflare Workers AI (5 min, free plan)

1. Sign up at dash.cloudflare.com (email only, no card).
2. Your **Account ID** is in the address bar after you log in: `dash.cloudflare.com/<THIS-LONG-ID>/...` → **CF_ACCOUNT_ID**
3. Go to **My Profile → API Tokens → Create Token**. Use the **Workers AI** template, then tap **Continue to summary** and **Create Token**. → **CF_API_TOKEN** (it's shown only once)
4. Don't touch Workers Paid. The free plan gives 10,000 neurons a day; we use about 3,000.

## 4. Gemini API key (3 min, no billing)

1. Go to aistudio.google.com and sign in.
2. Tap **Get API key → Create API key**. → **GEMINI_API_KEY**
3. If you see "Set up billing" or "Upgrade", ignore it. The key works on the free tier without it.
4. In AI Studio's model list, note which Flash model is marked free and tell me its name. We'll put it in `GEMINI_MODEL`.

## 5. Google Sheet + service account (15 min, no billing)

This is the fiddliest step. Desktop-site mode helps.

1. Go to console.cloud.google.com. Dismiss any "free trial" banner (never start it).
2. Create a project called `ohiseeeveryone`.
3. Go to **APIs & Services → Library**. Enable **Google Sheets API**, then **Google Drive API**.
4. Go to **IAM & Admin → Service Accounts → Create service account**. Name it `sheets-bot`, skip roles, and tap **Done**.
5. Open the account, go to the **Keys** tab, then **Add key → Create new key → JSON**. A `.json` file downloads.
   → The **whole file contents** become **GOOGLE_SERVICE_ACCOUNT_JSON**.
6. Copy the service account's email (`sheets-bot@...iam.gserviceaccount.com`).
7. At sheets.google.com, create a blank sheet called `Oh I See Everyone`. Tap **Share**, paste that email, and pick **Editor**.
8. The Sheet ID is the long part of its address: `docs.google.com/spreadsheets/d/<THIS>/edit`. → **SHEET_ID**

The tool creates the tabs (Stories, Posts, Feeds, Watchlist, Config) on its first run, so leave the sheet empty.

## 6. Meta: Instagram + Facebook Page (25 min, the hardest step)

**6a. Accounts**
1. Instagram app → **Settings → Account type and tools → Switch to professional account → Business**.
2. Link @ohiseeeveryone to the Facebook Page. In the Page's settings go to **Linked accounts → Instagram → Connect** (or use Meta Business Suite → Settings → Instagram accounts).

**6b. Developer app**
1. At developers.facebook.com, register as a developer with your Facebook account (free).
2. Go to **My Apps → Create App**. Pick **Other**, then **Business** type, and name it `OISE Poster`.
3. Leave the app in **Development mode**. You're its admin, and you own the Page and the Instagram account, so we shouldn't need Meta's App Review. We'll confirm this in the dry run.

**6c. Token**
1. Open **Graph API Explorer** (developers.facebook.com/tools/explorer) and choose your app.
2. Under **Permissions**, add:
   `pages_show_list`, `pages_manage_posts`, `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights` (needed for Business Discovery), and `business_management` (needed if your Page is managed in Meta Business Suite).
3. Tap **Generate Access Token** and approve the popup for your Page and Instagram account.
4. Copy the token into the **Access Token Debugger** (developers.facebook.com/tools/debug/accesstoken). Tap **Debug**, then **Extend Access Token**. Copy the new long-lived token.
5. Back in Graph API Explorer, paste the long-lived token and run `me/accounts`. Find your Page, then:
   - its `id` → **PAGE_ID**
   - its `access_token` → **META_PAGE_TOKEN** (this one doesn't expire unless you change your password or remove the app)
6. Run `<PAGE_ID>?fields=instagram_business_account`. The `id` inside → **IG_USER_ID**

## 7. Put everything into GitHub Secrets (5 min)

In your repo, go to **Settings → Secrets and variables → Actions → New repository secret**. Add one at a time:

| Secret | From step |
|---|---|
| `TELEGRAM_BOT_TOKEN` | 2 |
| `TELEGRAM_CHAT_ID` | 2 |
| `CF_ACCOUNT_ID` | 3 |
| `CF_API_TOKEN` | 3 |
| `GEMINI_API_KEY` | 4 |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | 5 (whole JSON file) |
| `SHEET_ID` | 5 |
| `META_PAGE_TOKEN` | 6 |
| `PAGE_ID` | 6 |
| `IG_USER_ID` | 6 (optional, found from the Page) |
| `CF_WORKERS_TOKEN` | 9 |
| `GH_DISPATCH_TOKEN` | 9 |

Then open the **Variables** tab (not secrets) and add:

| Variable | Value |
|---|---|
| `GEMINI_MODEL` | optional: the free Flash model from step 4 (leave it out and the bot picks one) |
| `CF_IMAGE_MODEL` | `@cf/black-forest-labs/flux-2-klein-4b` |
| `GRAPH_API_VERSION` | `v26.0` |

## 8. Test, then go live

1. **Actions → run → Run workflow**, command **check**. You get ✅/❌ for every key on Telegram.
2. Do step 9 so you can drive everything from Telegram.

## 9. Instant Telegram control (10 min, free)

This puts a tiny relay on Cloudflare's **free Workers plan** (100,000 requests a day, no card). When you message
the bot, the relay reacts 👀 and wakes GitHub at once, so replies take about a minute instead of 15.

1. **Cloudflare token:** dash.cloudflare.com → My Profile → API Tokens → Create Token → template
   **Edit Cloudflare Workers** → Account: your account, Zone: *All zones* → Create. Copy it.
   GitHub secret: `CF_WORKERS_TOKEN`.
   ⚠️ If Cloudflare ever asks for a card or a paid plan, stop. You don't need it.
2. **GitHub token:** github.com → Settings → Developer settings → Personal access tokens → **Fine-grained** →
   Generate. Repository access: **Only select repositories** → this repo. Permissions → **Actions: Read and write**.
   Expiry: the longest offered (put a reminder in your calendar). GitHub secret: `GH_DISPATCH_TOKEN`.
3. **Actions → telegram-setup → Run workflow** → `connect`. You get "🔗 Instant Telegram control is ON".
4. In Telegram send `/status`, then `/check`, then `/run`. You get a draft in about a minute; nothing posts yet.
5. When you're happy, send `/live` and tap **Yes, go live**. `/dryrun` goes back to testing anytime.
6. To post a draft on the spot: tap **🚀 Post now**, or send `/post 3` (the draft number).

To undo: **telegram-setup** → `disconnect` (the bot falls back to the 15-minute schedule).
