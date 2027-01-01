# Magni guide

The details. For a quick start, see the [README](../README.md).

The first Garmin update fetches all your workouts and a year of daily numbers, and can take a minute.

## Log your lifting

Press the plus button. Start Mimir's session, repeat an earlier workout, or start empty. Kg and reps are filled in from last time. The set you're on is big, with − and + (hold to go faster) or tap the number to type. Press Done to save it and start the rest timer, and the next set opens by itself. Tap any other set or exercise to jump to it. Tap "Set 1 of 3" to make it a warm-up, drop or failure set, or to remove it.

Everything is kept on your phone first. A finished workout waits there until Magni has saved it, so a bad signal costs you nothing. An unfinished workout is only on the phone you started it on.

Over HTTPS (see [Cloudflare](#cloudflare-optional)), Magni also keeps the screen on and opens without signal. Over plain `http://` it can't: turn off auto-lock while you train, and open the page before you lose signal. The rest timer can't ring while the phone is locked.

<img src="images/phone-log.jpg" width="260" alt="Logging a bench press set on a phone">

Workouts imported from Hevy earlier are kept and still count everywhere. Magni no longer talks to Hevy: a `HEVY_KEY` left in `settings.env` does nothing and can be deleted.

## Exercises

About a hundred common gym exercises are ready to pick, with their muscles filled in. Search by name or muscle, or make your own. The list is `LIBRARY` in `backend/muscles.py`.

## Workouts for later

On the Log page, start empty, add your exercises and press "Save for later". It waits there until you press Start, and counts for nothing before that. To change it, start it, edit it and save it again before the first set. Next time, it starts with the weights you last lifted.

## Muscle fatigue

The body on Home and on the Log page shows how tired each muscle probably is right now. Tap a muscle to see why, and when it should be fresh. The bar under each workout shows how much of the tiredness left now came from it, biggest first. Hard sets count fully for the main muscle and half for the ones that help. Choose both when you make an exercise, or open one from the Log page and change them there. Until you do, Magni judges by the name. Runs, hikes, rides, skiing and swimming count by time and heart rate, and on foot the metres you climb count extra. Half of it is gone after 30 hours. If a muscle is sore and Magni doesn't show it, tap the muscle and press "I'm sore". It then counts as at least tired and fades over about two days, and Mimir plans around it. Press "Still sore" to start the two days again, or "Not sore" to take it back. It's an estimate from your training, not a measurement: if it often disagrees with how you feel, change `HALF` and `LEVELS` in `backend/training.py`. A strength session that only Garmin recorded isn't counted, because Garmin doesn't say which muscles you used.

## Workout names

Magni names what your watch records. Runs get the distance and how hard they were, such as "3 km easy": hard means at least 30% of the time in heart-rate zones 4 and 5, easy means at least 60% in zones 1 and 2, and steady is the rest. Ski trips, hikes and walks get the place you went to, such as "Fiskarmo fjellski". That's the summit if the highest point was on one, or else a farm, cabin, lake or similar near where you turned around. A ridge or valley counts too when it's clearly closer. Without a good name within 500 metres, or outside Norway, Garmin's name stays. Each update looks up three trips, newest first, so older ones get their names little by little. The rules are in `backend/places.py`.

## Readiness

Your sleep, HRV and resting heart rate set the score in the morning, and 75 is a normal day. Training pulls it down as soon as it's synced or logged, and half of that drop is gone after 12 hours. To make training cost more or less, change `COST` in `backend/training.py`. Readiness, race times and estimated maxes are Magni's own estimates.

## The plan

The calendar on the Plan page is the only plan. "Plan my week" writes every session for the next 7 days, with exercises and weights for the gym days. It keeps a steady routine of Lift A, a run and Lift B, with the same exercises each week and small steps in weight. Ask if you want something different.

On the Pi, Mimir plans the coming Monday to Sunday by itself every Sunday after 18:00. It keeps what's already planned and never changes sessions you added. It skips the week if you haven't trained for two weeks. To turn it off, remove `MAGNI_PLAN_AHEAD` from `compose.yaml`. Tired on the day? Ask Mimir to make today's session easier, and it changes that day's entry. You can also ask it to move or remove a session, including ones you added. It only does that when you ask, never on Sunday evening. Gym days further ahead, and ones you add yourself, get their exercises when you ask.

The Plan page shows one week at a time. The arrows change week, and so does tapping a day in the small month. Tap a session to see what's in it, and press + to add one. A ✓ means you did it.

Drag a session to another day, also in the small month. On a phone, hold it for a moment first. You can also tap the session and press Move. If a moved run is already on your watch, press "Send runs to watch" again. A gym session takes its exercises along.

![The week's planned and finished sessions](images/plan.jpg)

## Runs on your watch

The Garmin key can only read, so sending runs needs its own login. Do it once, on the machine that runs Magni:

```sh
docker compose run --rm magni python backend/magni.py --garmin-login   # on the Pi, in ~/Magni
.venv/bin/python backend/magni.py --garmin-login                       # on the Mac
```

Then press "Send runs to watch" on the Plan page. It puts the runs planned for the next 28 days in your Garmin calendar and queues them for the watch you used last. They arrive at its next sync. Press it again after changing the plan: Magni replaces its own old runs and touches nothing else.

This uses [garminconnect](https://github.com/cyberjunky/python-garminconnect), which is unofficial and signs in as if it were Garmin's own app, so it can stop working. Fetching your data doesn't depend on it.

## Your data and privacy

- Keys stay in `settings.env` and history in `data/magni.db`. Both are ignored by git. On the Pi, both are in `data/`.
- `data/garmin-login` can change your Garmin account, so keep that folder and its backups private. Your password is never saved. Delete the folder to turn sending off.
- Magni has no login. On the Mac it only answers the Mac itself, and on the Pi only the Pi itself and its Tailscale address. Never open port 4747 to the internet without a login in front (see [Cloudflare](#cloudflare-optional)). Garmin's workout names can include the town, and stay in Magni. Profile details are never stored.
- Opening a workout, or finding a name for a trip, saves its route in `data/magni.db`, so your home may be in there. Whole routes are never sent anywhere, to Mimir either.
- To name a ski trip, hike or walk, Magni sends Kartverket one or two points from it: where you turned around and the highest place. It never sends the date, or a point within 500 metres of where the trip started or ended. Mimir doesn't see the names.
- The map comes from Kartverket in Norway and OpenStreetMap elsewhere. Magni fetches the squares itself and keeps them in `data/map`, so your browser never contacts them. They can see which areas you look at, but not the route or who you are beyond your internet address.
- Over HTTPS your browser keeps a copy of the page and your newest data, so Magni opens without signal. Clear the site's data to remove it from a phone, but not while a workout is waiting to be sent.
- Asking Mimir sends Claude your question, the recent chat, and a summary: recovery, training load, muscle fatigue, best times, goals, plan, notes, lifts and your last 12 sessions. If your question needs more, Mimir also opens the workouts it's about, and Claude gets their speed, heart rate, height, hills and sets, but never the route or Garmin's name for them. Your weight and your workout notes are never sent, and nothing goes to Claude otherwise. On the Pi, the same is also sent when Mimir plans your week on Sunday evening.
- Nothing is sent to Garmin until you press "Send runs to watch".

## Deploy to the Pi

Work on `development`. Pushing `production` deploys to the Pi through [pi-deploy](https://github.com/Knut-Eriksen/pi-deploy). Set it up once.

**1. On the Pi**, get the code and allow only Tailscale:

```sh
gh auth setup-git && gh repo clone Knut-Eriksen/Magni ~/Magni
echo "MAGNI_HOST=$(tailscale ip -4)" > ~/Magni/.env
```

**2. On the Mac**, stop Magni first, then copy your history and keys:

```sh
scp data/magni.db settings.env pi@<pi>:Magni/data/
```

**3. On the Pi**, add the runner last, so the first deploy finds everything in place:

```sh
~/pi-deploy/add-runner.sh Magni
```

**Every deploy after that**, from the Mac:

```sh
git push origin development:production
```

Open `http://<tailscale-ip>:4747` or `http://raspberrypi:4747` with Tailscale on. From then on, use the Pi's Magni: the Mac's copy has its own history and they don't sync. Back up `~/Magni/data`.

### Cloudflare (optional)

1. In Cloudflare Zero Trust, add a self-hosted Access application for the whole hostname, with one Allow policy for your own email.
2. Point the tunnel's published application at `http://localhost:4747`.
3. Open the address in a private window. Continue only if Cloudflare asks you to log in.
4. On the Pi, add `MAGNI_DOMAIN=<hostname>` to `~/Magni/.env` and run `docker compose up -d`. Until then Magni refuses the address.

If a workout stays on "Waiting to send" although you're online, your Cloudflare login has probably run out. Reload the page and log in: the workout is still there.

## Files

In `backend/`, `magni.py` starts Magni and is the web server. `store.py` keeps settings and history, `garmin.py` talks to Garmin, `places.py` names workouts, `muscles.py` has the exercises, `training.py` does the maths, and `mimir.py` is the coach. In `web/`, `index.html` is the page. `sw.js` lets it open without signal, and `photos/` has the backgrounds: one a day, and another from 18:00 to 06:00. To add one, put `name.webp` and `name-phone.webp` there, add the name to the list in `index.html`, and restart Magni. `moves/` has the exercise animations: to add one, put `name.webp` and `name-still.webp` there, add it to `CLIPS` in `muscles.py`, and restart Magni. `demo.py` makes the demo data. `docs/mockup.html` is the original design.

Check everything with `.venv/bin/python tests/test_magni.py`. It uses fake services and never touches your accounts.
