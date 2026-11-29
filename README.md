# Opportunity Radar

A static site that lists free-to-apply opportunities (creative tech & XR, art & photography calls, grants, funded PhDs, calls for papers & festivals, studio support, graduate jobs).

- `index.html`: the whole interface (no build step)
- `data/opps.json`: the opportunities
- `data/meta.json`: when the list was last updated

Your Saved / Applied / Hidden choices are stored in your browser. Use "Export choices" to back them up or move them to another device.

## Put it on GitHub Pages
1. Create a new repository on github.com (for example `opportunity-radar`).
2. Upload everything in this folder (Add file → Upload files), keeping the `data` folder.
3. Settings → Pages → Source: "Deploy from a branch", Branch: `main`, folder `/ (root)` → Save.
4. After a minute your site is at `https://<your-username>.github.io/opportunity-radar/`.

## Or put it on Vercel
1. Push the folder to a GitHub repo (steps 1–2 above).
2. On vercel.com: Add New → Project → import the repo → Framework preset "Other" → Deploy.
3. Every time `data/opps.json` changes in the repo, Vercel redeploys automatically.

## Updating the list
Replace `data/opps.json` and `data/meta.json` with newer versions and commit. Refresh the page and the new items appear.

## Daily updates without Claude (free)
The folder includes a GitHub Action (`.github/workflows/daily.yml`) that runs `scripts/fetch_feeds.py` every morning on GitHub's free runners. It reads the RSS/Atom feeds in `data/feeds.json`, keeps items that look like opportunities, drops anything that mentions a fee, and saves them to `data/auto.json`. The page shows them with an "Auto-found · check fee & deadline" tag.

To switch it on after uploading: Settings → Actions → General → allow actions, and under "Workflow permissions" choose "Read and write permissions". Then Actions → "Daily opportunity sweep" → "Run workflow" to test it once.

To add more sources, add {"name", "url", "category_hint"} entries to `data/feeds.json`.
