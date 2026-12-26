# Magni

A private training dashboard for one person. It logs your lifting, pulls your runs, sleep and recovery from Garmin, and has a coach called Mimir that uses Claude. It runs on your Mac or a Raspberry Pi.

![Home: readiness, muscle fatigue, this week and the next goal](docs/images/home.jpg)

<table>
  <tr>
    <td width="50%"><img src="docs/images/analyzer.jpg" alt="A run on the map, coloured by heart rate"></td>
    <td width="50%"><img src="docs/images/plan.jpg" alt="The month's planned and finished sessions"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Workout analyzer</b>: route, heart rate and pace</sub></td>
    <td align="center"><sub><b>Plan</b>: drag sessions between days</sub></td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/phone-home.jpg" width="260" alt="Home on a phone">
  <img src="docs/images/phone-log.jpg" width="260" alt="Logging a bench press set on a phone">
</p>
<p align="center"><sub>Screenshots use the made-up demo data. Map: © Kartverket.</sub></p>

## What it does

- **Log workouts:** kg and reps are filled in from last time, with a rest timer. A finished workout is kept on your phone until it's saved.
- **Readiness:** a daily score from sleep, HRV and resting heart rate, pulled down by training.
- **Muscle fatigue:** a body map of what's tired and when it should be fresh.
- **Plan and goals:** plan your weeks, send runs to your Garmin watch, and count down to a goal.
- **Mimir:** ask about your own training, or get a session for today.

Readiness, fatigue and race times are Magni's own estimates.

## Run it

You need Python 3.12 or newer. Double-click `Magni.command`, or:

```sh
./Magni.command
```

It opens http://127.0.0.1:4747 and shows a demo until you add a key. Keep the window open while you use it.

## Connect your data

Paste your keys into `settings.env` (made on the first start), save, and reload the page. Both are optional.

| Setting | Where to get it |
| --- | --- |
| `GARMIN_KEY` | https://connect.garmin.com/app/settings/personalApiToken (expires now and then) |
| `ANTHROPIC_API_KEY` | https://platform.claude.com/settings/keys (billed per question) |

Your keys and history stay on your machine and out of git. Mimir sends Claude your question and a training summary, only when you ask. **Magni has no login, so never open port 4747 to the internet.** More in [Your data and privacy](docs/GUIDE.md#your-data-and-privacy).

## Layout

- `backend/`: the server, Garmin, the training maths and Mimir (Python)
- `web/`: the page, its offline support and the background photos
- `tests/`: the tests, with fake Garmin and Claude servers
- `docs/`: the guide, screenshots and the original design
- `data/`: your history. It's gitignored, so back it up yourself.

## Deploy to the Pi

Work on `development`. Pushing to `production` deploys through [pi-deploy](https://github.com/Knut-Eriksen/pi-deploy):

```sh
git push origin development:production
```

The first time, follow the [setup steps](docs/GUIDE.md#deploy-to-the-pi).

## More

[The guide](docs/GUIDE.md) covers logging, how the estimates work, sending runs to your watch, privacy, Cloudflare and the code.

Run the tests with `.venv/bin/python tests/test_magni.py`. They never touch your accounts.

Photo: [Winter in Tatry Mountains](https://commons.wikimedia.org/wiki/File:Winter_in_Tatry_Mountains_-_Poland.jpg) by Radek Kucharski, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0).
