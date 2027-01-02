<p align="center">
  <img src="plugin/app/src/main/res/mipmap-xxxhdpi/ic_launcher.webp" width="128" alt="MV Walls icon">
</p>

<h1 align="center">MV Walls</h1>
<p align="center"><img src="https://img.shields.io/endpoint?url=https%3A%2F%2Fmv-walls-worker.mvwalls.workers.dev%2Fbadge%3Fm%3Dphotos%26v%3D2&style=flat-square" alt="Wallpapers"></p>

A hand-picked collection of 1080p-and-higher wallpapers for **Android TV**, with a small app for setup inside the launcher (needs a 3rd party Android TV launcher, listed below).

## About the app
**What it comes with:**
- **Collections:** Architecture · Landscapes · Sea · Mountains · Space · Animals · Art
- **Seasons:** Spring · Summer · Fall · Winter

**What it does and how to use it:**
- The app pulls a batch of photos and sends it to the launcher. The launchers handles showing the wallpapers and options like shuffle, filters, etc. It pulls a new batch
each hour automatically.
- **Collections and Seasons:** Collections are the main albums of photos. Seasons are tags that are added to photos that look like a certain season. Each season can be deselected entirely (example: if you don't want snow wallpapers in the summer) and deselecting a season will deselect those photos within all collections.
- **App navigation:** **OK** opens a collection or shows a photo full screen. **Hold OK** opens options. 
- **Select:** cycles **all → none → custom**. Custom remembers your own picks. Deselected photos never show.
- **Show:** filters by selected or not selected. **Sort** orders by newest or by name.
- **Search:** the first tab at the top. Finds photos by title, author, collection or season (small typos are fine) and opens them like a collection.
- **Slideshow:** when selected on main screen, plays a slideshow of all photos, when selected within collection, plays a slideshow of that collection only. 
- **Suggestions & bugs:** open a photo → Suggest changes to fix collections, seasons or cropping, report an image issue, or report a bug. Each one opens or adds to a GitHub issue in this repo. No personal info is sent.
- **Suggest changes** (Hold OK on a photo): you can suggest certain changes from within the app, like changing a collection or season of a photo. Tick the collection and season a photo should be in, and press Send. Every suggestion is reviewed by hand. 
- **Settings:** wallpapers per hour, app themes, blur, reshuffle, credits, check for updates.
- **Updates:** the app will tell you when a new version is available and you can update it from the app itself. Android will ask to allow unknown installs from the app, make sure to allow it. It only asks the first time.
- **Backup:** the app does not have a native backup option. Projectivy backup includes wallpaper plugin backups (your settings and selected photos), Monet does not. 

Every wallpaper is shown once in random order before any repeats. New batch gets loaded automatically every hour. Your choices stay on your TV only. 

The app is tested on the Google TV Streamer and the Google Chromecast with Google TV. It should work on all certified Android TV / Google TV devices, but I can only confirm the ones I tested. 

**Privacy:** the app has no accounts, ads or tracking. A suggestion sends only the photo, the collections you ticked, the app version and your TV model (all required for troubleshooting). Once a day the app sends an anonymous check-in (a scrambled device ID, app version and TV model) so I can count installs and active TVs. No IP address or personal info is stored and even the device ID is scrambled.

## Install

**What you need:**
- Android TV or Google TV device (running Android 6.0 or newer).
- Launcher that supports wallpaper plugins, currently: [Projectivy Launcher](https://github.com/spocky/miproja1), [Monet launcher](https://github.com/Klevico/Monet-Launcher), ([AT4K](https://github.com/avadhesh18/at4k/) soon, probably).

**How to install:** 
1. Download the latest APK **`MV-Walls-v….apk`** from
   **[GitHub Releases](https://github.com/markoman013/mv-walls/releases/latest)**.
2. Install it on your TV:
   - From your TV: **Downloader code** **`2843035`**
   - From your phone or PC (via ADB), using one of these tools:
     ([atvTools](https://atvtools.app/), [Tellyscope](https://github.com/man15h/tellyscope) for mobile, [ATV Optimizer](https://github.com/bryanroscoe/shield_optimizer) for desktop, etc.).
3. Pick **MV Walls** as the wallpaper source:
   - **Projectivy:** Settings → Appearance → Wallpaper → Plugins → **MV Walls**. Projectivy will pull a new batch every hour and enter/exit plugin config will re-pull it immediately).
   - **Monet:** Settings → Backgrounds → Plugins, pick **MV Walls**. Monet's **Refresh** button pulls a new batch right away, instead of waiting for the full hour. Monet also lets you choose whether to shuffle (the pulled batch) or to show it in order. 
   - **AT4K:** Talked to the dev, hoping for implementation of plugins soon!

The app has no icon of its own so it doesn't show in the launcher or Android settings app list. You can only open it from your launcher's wallpaper settings. To remove it, use **Settings → Uninstall MV Walls** inside the app.

## Credits

Every photo is from a public source and each photos's source, author and licence is listed in [CREDITS.md](CREDITS.md) and shown in the app.
If you own an image here and want it removed, open an issue and it will be taken down.

The app is based on Spocky's
[Projectivy wallpaper provider template](https://github.com/spocky/projectivy-plugin-wallpaper-provider) (Apache-2.0). 
