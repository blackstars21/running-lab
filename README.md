# Running Lab

A personal running, lifting and rehab app built with Streamlit.

This repository is public by the owner's choice. It holds their training history (runs with GPS, and lifting).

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

Community Cloud allows only one app from a private repository at a time.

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
