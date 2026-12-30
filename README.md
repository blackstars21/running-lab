# Running Lab

A personal running, lifting and rehab app built with Streamlit.

**This repository is public, by the owner's choice (30 Dec 2026).** Anyone can read the training history in it (runs with GPS, and lifting). Never add a token or passcode to it.

## Put it online (Streamlit Community Cloud)

1. Make a GitHub token at <https://github.com/settings/personal-access-tokens/new>:
   - Repository access: **Only select repositories**, then `running-lab`
   - Permissions: **Contents: Read and write**
   - Note the expiry date. Saving stops working when the token expires.
2. Go to <https://share.streamlit.io>, sign in with GitHub and allow access to private repositories.
3. Click **Create app**, then **Yup, I have an app**.
4. Repository `blackstars21/running-lab`, branch `main`, file `app.py`.
5. Open **Advanced settings**. Choose Python **3.14**. Paste this into **Secrets**, with your own values:

   ```toml
   GITHUB_TOKEN = "paste the token here"
   GITHUB_REPO = "blackstars21/running-lab"
   GITHUB_BRANCH = "data"
   ```

6. Click **Save**, then **Deploy**.

The app has two places: **App** (Today, Plan, Race, Training, Coach, More) and **Log** (Morning, Pain, Rehab, Experiments). The old `/?view=dashboard` address opens the Training tab.

## New web page

A plain web page version of the app is in `web/`. To open it, double-click `web/Open Running Lab.bat` and keep the window it opens running.

- It has: Today, Plan, Race, Training, Coach (builds the prompt to copy), More (adding watch files, Strava and Hevy imports, settings, calibration, backup), the Log, and real data on this laptop.
- Online at <https://running-lab.scratch-2026-12-22-6a461e.workers.dev>. The bottom tab bar was checked on the iPhone on 30 Dec 2026; the rest of the iPhone checklist (ticket 11) has not been confirmed.
- On the iPhone, **Share > Add to Home Screen** in Safari opens it full screen, with the tab bar at the bottom edge.

**Online version.** `online/` holds a small Cloudflare server that does what the laptop one does: anyone can view, saving and deleting need the passcode. To publish a change, or replace a secret (for example when the token expires), run from the `online` folder:

```
npx wrangler deploy
npx wrangler secret put GITHUB_TOKEN
npx wrangler secret put PASSCODE
```

Only the page files are uploaded. The two secrets are typed into Cloudflare by you and kept there. Use a long passcode, since anyone can try the address. To try the online server on this computer with made-up data: `node online/build.mjs`, then `node online/pretend.mjs`.

**Real data.** The page shows your real data when `running-lab-secrets.env`, in your user folder (not in this repository), holds these two lines:

```
GITHUB_TOKEN=your token
PASSCODE=your passcode
```

Make the token as described under "Put it online" above. Never paste it into a chat. Without a token the page shows made-up data and saves only in the browser.

- Viewing needs no passcode. Saving and deleting do. It is asked once, and again after you close the tab.
- It reads and saves the same `data` branch as the current app. It keeps its own working copy in `running-lab-local` in your user folder.
- The online Streamlit app re-reads what this page saves before you save in it.
- To look without any chance of saving: `python web/serve.py --read-only`. For made-up data: `python web/serve.py --sample`.

## How saving works

The hosted app copies what you add to the `data` branch: runs, settings, the pain, morning and rehab logs,
experiment cards, and the dashboard's history after each import. Saving to `data` does not restart the app.

The copies of your data on the `main` branch are only the starting point.

## Run it on a computer

```
pip install -r requirements.txt
python -m streamlit run app.py
python -m unittest discover -s tests
```
