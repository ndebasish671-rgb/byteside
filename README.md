# Byteside

A tech news site whose headlines update automatically from Google News, hosted free on GitHub Pages.

## How the live news works

1. Every 30 minutes, GitHub runs `.github/workflows/news.yml`.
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

To change how often it runs, edit the `cron` line in `.github/workflows/news.yml`. `*/30` means every 30 minutes, and `0 * * * *` means hourly.
