# Magni

A training dashboard for one person. It shows your Garmin data, logs your lifting, and has a coach called Mimir that uses Claude.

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

The screenshots show made-up demo data.

## Run it

You need a Mac with Python 3.12 or newer.

```sh
git clone https://github.com/Knut-Eriksen/Magni.git
cd Magni
./Magni.command
```

It opens http://127.0.0.1:4747 and shows the demo until you add your Garmin key.

## Add your keys

Paste them into `settings.env`, which is made on the first start, and reload the page.

- `GARMIN_KEY`: your data, from [Garmin Connect](https://connect.garmin.com/app/settings/personalApiToken)
- `ANTHROPIC_API_KEY`: the coach, from the [Claude Console](https://platform.claude.com/settings/keys). You pay per question.

**Magni has no login. Never open it to the internet.**

[The guide](docs/GUIDE.md) has the rest: [privacy](docs/GUIDE.md#your-data-and-privacy), [runs on your watch](docs/GUIDE.md#runs-on-your-watch) and [running it on a Raspberry Pi](docs/GUIDE.md#deploy-to-the-pi).

Map: © Kartverket. Background photo: [Winter in Tatry Mountains](https://commons.wikimedia.org/wiki/File:Winter_in_Tatry_Mountains_-_Poland.jpg) by Radek Kucharski, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0), cropped and darkened.
