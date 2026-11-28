# Photo Tagger

A desktop app for sports information staff who publish game photos to a website
(built with Sidearm sites in mind). It speeds up two chores:

1. **Tag players.** Look at each photo, click the player's name from the roster,
   and the name is saved into the photo's Keywords metadata.
2. **Caption and rename.** Enter your team, sport, opponent, and date. The app
   reads the keywords, writes a headline and caption into each photo, and saves a
   renamed copy.

## Download

Get the latest installer from the **Releases** page of this repository (the link
is on the right side of the repo's front page).

| Computer | Download |
|---|---|
| Mac with Apple silicon (M1 or newer) | `Photo-Tagger-...-mac-apple-silicon.pkg` or `.dmg` |
| Older Mac with an Intel chip | `Photo-Tagger-...-mac-intel.pkg` or `.dmg` |
| Windows | `Photo-Tagger-...-windows.zip` (unzip it, then run `Photo Tagger.exe`) |

Not sure which Mac you have? Apple menu, About This Mac, and look for "Chip".

The apps are not signed, so the first launch shows a warning:
- **Mac:** right-click the app (or the `.pkg`) and choose **Open**, then confirm.
- **Windows:** on the blue "Windows protected your PC" screen, click
  **More info**, then **Run anyway**.

## What it produces

For a volleyball match against Cumberlands on October 3, 2026, with team name
"FHU":

| Keyword on photo | Headline | Caption | File name |
|---|---|---|---|
| Becca Heineman | `bheineman` | Becca Heineman (12) in FHU's volleyball match against Cumberlands on October 3, 2026 | `bheineman-vs-cumberlands.jpg` |
| Marija Milic, Marija Cabadaj | `mmilic mcabadaj` | Marija Milic (3) and Marija Cabadaj (7) in FHU's volleyball match against Cumberlands on October 3, 2026 | `mmilic-mcabadaj-vs-cumberlands.jpg` |

- Headline is first initial plus last name, lowercase, with a space between
  players.
- Jersey numbers in parentheses come from the roster, when it has them.
- Volleyball, tennis, and soccer say "match"; every other sport says "game".
  Men's and women's versions work (for example "Women's Soccer").
- Team names ending in "s" get a trailing apostrophe only (Lions' ...).
- Duplicate file names are numbered: `bheineman-vs-cumberlands-2.jpg`.
- Team photos (the **Team** button) and photos with no tag at all get a generic
  caption, such as "FHU volleyball in action against Cumberlands on October 3,
  2026", no headline, and the file name `team-vs-cumberlands.jpg`.
- Headline and caption go into both the IPTC and XMP fields.
- If you enter a photographer, each copy's Copyright field is set to that name.
  Leave it blank to keep the copyright already on the photos.

## Using it

**Step 1: Tag players**
1. Choose the folder of photos (Browse). Step 1 doesn't change your photos: your
   choices are saved in a small hidden file, `.photo_tagger_tags.json`, in that
   folder. (Photos that already have keywords inside them, for example from
   Lightroom, are read as they are until you tag them here.)
2. Pick the sport. Click **Edit roster**, paste the roster page address from
   your athletics site, and click **Import** (names and jersey numbers), or type
   names one per line. Rosters are saved per sport.
3. Click player names under each photo (click again to undo), or type. Click
   **Team** for a team or group shot. It's always the first button, and it
   replaces any players. Press Enter to save and move on. The line above the
   photo shows how many photos are tagged, ignored, and still to go. **Next
   untagged** jumps to the next photo without a tag.

The name buttons re-flow as you resize the window, and the bar between the photo
and the names can be dragged to make the photo shorter or taller. Its position
is remembered.

Zoom with the + / - buttons, Command or Ctrl plus / minus, or scrolling. Drag to
pan and double-click to fit. On a Mac you can install `pyobjc-framework-Cocoa`
to pinch to zoom (see Setup). Use **16:9 Crop** to frame a photo: drag inside the box to move it, or drag a
corner handle to make it larger or smaller (it always stays 16:9) and crop in
closer to the action. Faint thirds guide lines follow the box. The readout shows
the crop size in pixels and turns orange when it's under 1920 wide, since it will
be enlarged a bit on export. Cropped copies are exported at 1920 x 1080, and the
crops are remembered between sessions in a small file inside the photo folder.

Shortcuts: Command+[ (Alt+Left on Windows) goes back, Command+] (Alt+Right)
moves to the next photo without changing anything.

**Skip (ignore)** marks the photo ignored and moves on. Step 2 leaves ignored
photos completely alone: no copy, no caption, no rename. That's how you pass over
photos from other games in the same folder. The **Ignored** checkbox shows
whether the current photo is ignored; untick it to use the photo after all.
Picking a name or Team on an ignored photo also un-ignores it.

**Step 2: Caption and rename**
1. Enter your team or school name, sport, opponent, date, and photographer.
2. Click **Tag and rename photos**. The app first shows a summary: how many
   photos will be tagged, are team photos, are ignored, or have no tag; any names that aren't on
   the roster (likely typos); and an example caption and file name. Confirm and
   it makes the copies in a `Tagged` folder inside your photo folder.
3. Tick **When finished, mark these photos as ignored** if you're working through
   a folder with several games, so the next game's run skips them.

> Your original photos are never changed. Step 2 makes copies in `Tagged` and
> writes the names (as keywords), headline, caption, and copyright into the
> copies only. Keep the photos' file names the same between Steps 1 and 2, and
> keep the tags file with them if you move the folder.

Roster import reads the standard roster table found on Sidearm-powered athletics
sites. If a page is laid out differently, paste the names in by hand.

Your settings (last folder, team name, rosters) are saved in `.photo_tagger.json`
in your home folder. Nothing is sent anywhere except the roster page request you
start yourself.

## Updates

The installed app checks GitHub for a newer release a few seconds after it
starts. If there is one, it shows the release notes and offers to download it:
- **Mac:** the right installer for your chip is downloaded to your Downloads
  folder and opened. Quit Photo Tagger, then finish the install.
- **Windows:** the zip is downloaded to Downloads and unzipped, and the folder is
  opened. Run the new `Photo Tagger.exe` from there.

**Later** asks again next launch, **Skip this version** stops asking about that
version, and the **Check for updates** button next to Browse checks any time.
Downloads are verified against the checksum GitHub publishes for each file.

For this to work in your copy of the repo, set `UPDATE_REPO` near the top of
`photo_tagger.py` to `"your-username/your-repo"`. The version number comes from
the release tag (`v1.2.0`), which the GitHub build stamps into the app.

## Run it from source

You need Python 3, Pillow, and ExifTool.

```
pip install pillow certifi
python3 photo_tagger.py
```

- **Mac pinch to zoom (optional):** `pip install pyobjc-framework-Cocoa`. To turn
  pinch off, add `"pinch": false` to `.photo_tagger.json`.
- **ExifTool** (by Phil Harvey) comes from https://exiftool.org.
  - **Mac:** install the `.pkg`, or `brew install exiftool`.
  - **Windows:** download the Windows executable, rename `exiftool(-k).exe` to
    `exiftool.exe`, and put it and its `exiftool_files` folder next to
    `photo_tagger.py`.

## Build the apps yourself

**On GitHub (easiest).** The workflow in `.github/workflows/build.yml` builds the
Mac apps (Apple silicon and Intel) and the Windows app, downloads ExifTool for
you, and attaches everything to a Release.
- To publish: create a tag that starts with `v`, such as `v1.0`, and push it.
- To test without publishing: open the **Actions** tab, choose **Build apps**,
  and click **Run workflow**. The files appear as downloads on the run's page.

An optional `icon.png` (square, 1024 x 1024 is best) in the repo's top folder
becomes the app icon on both systems.

**On a Mac.** Download the ExifTool `.tar.gz`, unpack it, and rename the folder to
`exiftool_bundle` (it should contain `exiftool` and `lib`), next to
`build_mac_app.sh`. Then run `bash build_mac_app.sh`. The `.app`, `.pkg`, and
`.dmg` appear in `dist/`.

## Credits

Uses [ExifTool](https://exiftool.org) by Phil Harvey for reading and writing
metadata, and [Pillow](https://python-pillow.org) for photo previews.

## License

MIT. See `LICENSE`.
