# Pourville surf alerts (automatic)

Every 3 hours a GitHub Actions job fetches the Pourville forecast from Open-Meteo, rewrites
`data/forecast.json` (the page reads it), and sends a phone notification through ntfy when a
new "good to surf" window appears. Free, no server, nothing to keep running on your computer.

## One-time setup (about 15 minutes)

1. **Install ntfy** on your phone (free app, iOS or Android). Subscribe to a topic with a long,
   random name only you know, for example `pourville-k3x9q2m7` (anyone who knows the name can read it).
2. **Create a GitHub repository** (public is simplest) and upload everything in this folder,
   keeping the structure (`.github/workflows/update.yml` must keep its path).
3. **Add the secret:** repository Settings > Secrets and variables > Actions > New repository secret.
   Name `NTFY_TOPIC`, value your topic name.
4. **Turn on the page:** Settings > Pages > Source "Deploy from a branch", branch `main`, folder `/ (root)`.
   Your page will be at `https://YOUR-USER.github.io/YOUR-REPO/`.
5. **Add the page link to alerts (optional):** Settings > Secrets and variables > Actions > Variables >
   New variable `PAGE_URL` with that address. Tapping the notification then opens the page.
6. **Run it once:** Actions tab > "Update surf forecast" > Run workflow. After a minute,
   `data/forecast.json` appears and the page shows fresh data.

## Changing what counts as a good window

Edit `rules.json` (wave size, period, wind, tide, energy, swell directions). Use `"notify": ["go", "maybe"]`
to also be alerted on near misses. These rules are separate from the sliders on the page, which only
change what you see in your own browser.

## Things to know

- **Data source:** Open-Meteo (free for non-commercial use, please keep attribution). It is not the same
  model as Surf-Forecast, so wave heights and periods will differ somewhat. Wave energy is estimated from
  height and period. Check the first few days against Surf-Forecast and a webcam before trusting it.
- **Tides:** taken from the model's sea level (which includes tides). It is a coarse model, not
  coastal-navigation grade, so tide times can be off by a while on this macrotidal coast. If the tides
  look wrong, swap in a harbour tide source for Dieppe.
- **Schedule:** GitHub can delay scheduled runs, and pauses them after 60 days without repository
  activity. If alerts stop, open the Actions tab and re-enable the workflow.
- **Not tested live:** the script was tested against simulated Open-Meteo responses only, because the
  testing environment could not reach the real API. The first manual run is the real test. If it fails,
  the Actions log will show why, and the old data stays in place.
