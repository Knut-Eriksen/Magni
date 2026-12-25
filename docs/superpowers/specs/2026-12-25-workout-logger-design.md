# Workout logger

Approved 25 December 2026. Log lifting in Magni itself, so Hevy becomes an optional import.

## What it does

- **Start** from Mimir's session today, an earlier workout, or nothing. Repeating a workout stands in for saved routines.
- **Log** kg and reps, filled in from last time. One tap marks a set done. Sets are normal, warm-up, drop or failure. Bodyweight and timed exercises work too.
- **Change** the workout as you go: add, swap, move and remove exercises, and write notes. New exercises need a name, a type and a muscle.
- **Rest timer** starts when a set is done: Mimir's rest time or 2 minutes, with −15 and +15.
- **Finish** shows time, weight lifted and new records. Magni's own workouts can be edited and deleted.

Left out: social features, exercise videos, plate calculator, supersets, saved routines, a timer that rings while the phone is locked.

## Decisions

- **Phone first.** The unfinished workout and the outbox live in `localStorage`. A finished workout stays in the outbox until Magni answers OK. The phone makes the id and the server replaces by id, so retries can't make copies.
- **Own table, `magni`.** Hevy's import and sync delete rows in `hevy`, so logged workouts must not be there. Where both have the same visit, Magni's counts.
- **An exercise is its title.** Hevy's ids change between file import and API key; titles don't. New exercises travel inside the workout, so they work without signal.
- **The server finds records,** in date order, so edits and late uploads stay right.
- **`sw.js` keeps the page and the newest data** for opening without signal. It asks the network first. Browsers only allow this, and keeping the screen on, over HTTPS or on localhost.
- **Forgotten finish:** if the last set was over 30 minutes ago, the workout ends at that set.
- Workout and exercise notes are never sent to Claude.

## Build order

1. `magni.py`: check, store, merge, records, state. Tests in `test_magni.py`.
2. `index.html`: the Log page, outbox and rest timer.
3. `sw.js`, its headers, and the Dockerfile.
4. Start button on Mimir's session, all sets and edit in the analyzer, README.
5. A whole workout in a phone-sized browser, with the connection cut halfway.
