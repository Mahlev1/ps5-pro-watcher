# PS5 Pro watcher (GitHub)

Checks Best Buy Canada for a PS5 Pro about every 5 minutes, and sends an alert to your phone
and desktop through ntfy when one is in stock. It runs on GitHub's servers, so your laptop can be off.
It never adds to cart or buys anything.

Other stores aren't checked from here: Staples and Visions block GitHub's servers, and Canada Computers
doesn't show stock to them. Use the "Notify me" button on those stores' PS5 Pro pages instead.

## One-time setup (about 10 minutes, all in the browser)

1. **GitHub account.** Sign in to a *personal* GitHub account at github.com, or create one.
2. **New repository.** Click **+ → New repository**. Name it `ps5-pro-watcher`, choose **Public**, tick **Add a README file**, and click **Create repository**.
   Public matters: GitHub's free plan only gives public repositories unlimited Actions minutes, and this runs about 288 times a day.
   Nothing private is in the code. Your ntfy topic goes in a secret (step 5), which nobody else can see.
3. **Upload the script.** On the repository page click **Add file → Upload files**, drag in `watch.py`, and click **Commit changes**.
4. **Add the schedule.** Click **Add file → Create new file**. For the name, type exactly `.github/workflows/watch.yml`
   (the slashes make the folders). Paste in the contents of `.github/workflows/watch.yml` from this folder and click **Commit changes**.
5. **Add your ntfy topic.** Go to **Settings → Secrets and variables → Actions → New repository secret**.
   Name: `NTFY_TOPIC`. Secret: your topic name (the same one you subscribed to in the ntfy phone app). Click **Add secret**.
6. **Test it.** Open the **Actions** tab (click **I understand… enable them** if asked), pick **PS5 Pro watcher**,
   click **Run workflow**, tick **Send a test alert to my phone**, and click **Run workflow**.
   Within a minute your phone should get "PS5 Pro watcher test". Click the run to see a table of what each Best Buy listing showed.
7. **Desktop alerts (optional).** In Chrome, open https://ntfy.sh/app, subscribe to the same topic, and allow notifications.
   Keep that tab open (it can be pinned) to get Windows pop-ups.

After step 6 it runs by itself every 5 minutes.

## Good to know

- **Timing:** GitHub starts scheduled runs late when it's busy, sometimes by 10+ minutes.
- **Repeat alerts:** while something stays in stock you'll get an alert every run (about every 5 minutes).
- **Failure emails:** if the Best Buy check fails, the run is marked failed and GitHub emails you. One or two are normal.
  If every run fails, Best Buy may be blocking GitHub's servers. The run page shows the error.
- **60-day pause:** GitHub turns off schedules in a repository with no changes for 60 days. It emails you first.
  To restart, open **Actions → PS5 Pro watcher** and click **Enable workflow**.
- **Change the price cap or postal code:** edit `MAX_PRICE` or `POSTAL_CODE` in `.github/workflows/watch.yml` on GitHub (pencil icon).
- **Stop it:** **Actions → PS5 Pro watcher → … → Disable workflow**.
