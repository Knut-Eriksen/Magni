# <img src="docs/logo.png" width="36" alt="" align="top"> Magni

A training dashboard for one person. It shows your Garmin data, logs your lifting, and has a coach called Mimir that uses Claude.

![Home: readiness, muscle fatigue, this week and the next goal](docs/images/home.jpg)

<table>
  <tr>
    <td width="50%"><img src="docs/images/analyzer.jpg" alt="A run on the map, coloured by heart rate"></td>
    <td width="50%"><img src="docs/images/plan.jpg" alt="The week's planned and finished sessions"></td>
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

Map: © Kartverket. The screenshots show an earlier background: [Winter in Tatry Mountains](https://commons.wikimedia.org/wiki/File:Winter_in_Tatry_Mountains_-_Poland.jpg) by Radek Kucharski, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0), cropped and darkened.

Exercise animations: [free-exercise-3d](https://github.com/webmatehq/free-exercise-3d), public domain ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)), made smaller.

Background photos, cropped, made smaller and some darkened. Each edited photo has the same licence as its original:

- [Vihren and Kutelo](https://commons.wikimedia.org/wiki/File:Vihren_%26_Kutelo_Pirin_Mountains_Bulgaria_2025.jpg) by kallerna, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Tête de Lauranoure](https://commons.wikimedia.org/wiki/File:T%C3%AAte_de_Lauranoure_-_France_-_2020.jpg) by Radek Kucharski, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0)
- [Kościelec](https://commons.wikimedia.org/wiki/File:Ko%C5%9Bcielec_view_2.jpg) by kallerna, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Matterhorn from the air](https://commons.wikimedia.org/wiki/File:Aerial_image_of_Matterhorn_%28view_from_the_south%29.jpg) by Carsten Steger, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Monte Rosa](https://commons.wikimedia.org/wiki/File:Dufourspitze_%28Monte_Rosa%29_and_Monte_Rosa_Glacier_as_seen_from_Gornergrat,_Wallis,_Switzerland,_2012_August.jpg) by Ximonic (Simo Räsänen), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Gornergrat](https://commons.wikimedia.org/wiki/File:Panorama_vom_Gornergrat-Zermatt.jpg) by Tobi 87, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0)
- [Fishtail Mountain](https://commons.wikimedia.org/wiki/File:Machhapuchhre_or_Fishtail_Mountain_6,993_m_%2822,943_ft%29-_IMG_5246.jpg) by Bijay Chaurasia, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Matterhorn at night](https://commons.wikimedia.org/wiki/File:050_Matterhorn_with_plane_flying_night_sky_Photo_by_Giles_Laurent.jpg) by Giles Laurent, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
- [Verkhoyansk Range](https://commons.wikimedia.org/wiki/File:Verkhoyansk_Range,_Republic_of_Sakha_%28Yakutia%29,_Russia_-_2019.jpg) by Ilya Varlamov, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0)
- [Marmolada](https://commons.wikimedia.org/wiki/File:Marmolada_Sunset.jpg) by Dmitry A. Mottl, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0)
- [Everest](https://commons.wikimedia.org/wiki/File:Sunset_view_of_Everest.jpg) by Nir B. Gurung, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0)
