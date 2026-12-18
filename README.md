# Byteside

A tech news site whose headlines update automatically from Google News, hosted free on GitHub Pages.

## How the live news works

1. Twice an hour (at :17 and :47), GitHub runs `.github/workflows/news.yml`.
2. It runs `scripts/fetch_news.py`, which reads Google News feeds for Tech, AI, Laptops, Phones, Gaming, Security and Audio.
3. The headlines are saved to `news.json` and committed to the repository, and GitHub Pages republishes the site.
4. `index.html` loads `news.json`, shows the newest stories first, and checks again every 10 minutes while the page is open.

Each headline links to the publisher's full article. Until `news.json` exists, the page shows its sample stories.

## Daily sections

Every morning at 6:07 AM IST, `.github/workflows/pages.yml` runs `scripts/fetch_news.py --pages`. It saves fresh **reviews**, **best-picks buying guides** and **how-to guides** from Google News to `pages.json`, and the page fills those sections from it. If a section finds nothing one day, it keeps the previous day's stories. To edit what they search for, change `REVIEWS`, `BEST` and `HOWTO` in the script.

## Set it up (once)

1. Upload everything in this folder to your GitHub repository, keeping the folder structure. The `.github` folder is hidden on some computers, so make sure it is included.
2. In the repository, open **Settings → Actions → General**. Under **Workflow permissions**, choose **Read and write permissions** and save.
3. Open the **Actions** tab, choose **Update news**, and click **Run workflow** to fetch the first headlines now.
4. In **Settings → Pages**, set the source to deploy from your main branch (root folder), if it isn't already.

After that it runs by itself. GitHub may start a scheduled run a few minutes late, and it pauses schedules in repositories with no activity for 60 days. The news commits count as activity.

## Change what it fetches

Open `scripts/fetch_news.py`:

- `HL, GL, CEID` set the edition. It's India English now. For the US, use `"en-US", "US", "US:en"`.
- `FEEDS` holds the search words for each category. Edit them, or add a category (also add it to `CATS` in `index.html`).
- `PER_FEED` is how many stories each category keeps.

To change how often it runs, edit the `cron` line in `.github/workflows/news.yml`. `17,47 * * * *` means twice an hour, and `17 * * * *` means hourly. Avoid minute 0 and 30: GitHub skips more runs then.

## Byteside Daily (AI-written articles)

Every morning at 6:37 AM IST, `.github/workflows/articles.yml` runs `scripts/write_articles.py`. It uses Google's free Gemini API to write two articles from that day's headlines:

- **Today in tech**: a briefing on the 5 or 6 biggest stories.
- **Explained**: a plain-English explainer on one idea in the news.

The AI sees only real headlines and is told not to invent facts, numbers or quotes. Any point it can't tie to a real headline is dropped, and all links come from the news feed. Articles are labelled as AI-written. The newest 30 are kept in `articles.json`.

### One-time setup: free Gemini key (no card needed)

1. Go to **aistudio.google.com**, sign in with a Google account, and choose **Get API key → Create API key**.
2. In this repository on GitHub, open **Settings → Secrets and variables → Actions → New repository secret**.
3. Name it `GEMINI_API_KEY`, paste the key, and save.
4. Open **Actions → Write daily articles → Run workflow** to write today's articles right away.

A second run at 12:53 PM IST writes anything the morning run missed (for example if Gemini was busy); if both articles already exist it does nothing.

Until the key is added, the job skips quietly and the Daily section stays hidden. The free tier allows far more than the 2 requests a day this uses. Google may use free-tier prompts to improve its models, which is fine here because the prompts are public headlines.
