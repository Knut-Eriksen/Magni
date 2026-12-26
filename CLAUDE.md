# Magni

A private training dashboard: Python's standard library and SQLite in `backend/`, one plain HTML page in `web/`, no build step. More in [docs/GUIDE.md](docs/GUIDE.md).

## Run and test

```sh
.venv/bin/python backend/magni.py --demo   # made-up data, http://127.0.0.1:4747
.venv/bin/python backend/magni.py          # real data
.venv/bin/python tests/test_magni.py       # must end with "all checks passed"
```

- The tests print some "failed" lines on purpose. Only the last line counts.
- Restart Magni after changing anything in `backend/`.

## Deploy

Work and commit on `development`. `production` is what runs on the Pi, and every push to it deploys through GitHub Actions. Deploy only when the user asks.

1. Run the tests.
2. Commit, and push `development`: `git push origin development`
3. Merge it into production: `git push origin development:production`
4. After a minute or two, check on the Pi (needs Tailscale) that it has the new commit and says `healthy`:

   ```sh
   ssh Rasberry-Pi-5 'cd ~/Magni && git log --oneline -1 && docker compose ps'
   ```

   The Pi answers only itself on port 4747, so `http://raspberrypi:4747` fails from the Mac unless `MAGNI_HOST` is set in `~/Magni/.env`.

Step 3 is a fast-forward merge, so there's no need to check out `production`. If it's refused, `production` has commits that `development` lacks: merge `origin/production` into `development`, test, and try again. Never force-push.

## Keep in mind

- `settings.env` and `data/` hold keys and health history. Never commit them, or print what's in them.
- The Mac and the Pi have separate databases that don't sync. The Pi's is the real one.
- `GARMIN_KEY` can only read. The login in `data/garmin-login/` can change the Garmin account, so use it only for sending runs to the watch.
- Raise `SHAPE` in `backend/garmin.py` when the sync saves something new, so old days are fetched again.
- Text on the page is in plain English.
