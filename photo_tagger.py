#!/usr/bin/env python3
"""
Photo Tagger
------------
Step 1: view each photo and type the player name(s) into its Keywords metadata.
Step 2: reads those keywords, then writes:
  - Headline  -> first initial + last name, lowercase (multiple players separated by a space)
  - Caption   -> "NAME in TEAM's SPORT game/match against OPPONENT on DATE"
and saves a renamed copy as HEADLINE-vs-opponent.jpg (hyphens instead of spaces).

Step 1 writes keywords directly into the photos in the folder you pick.
Step 2 never changes those photos; tagged copies go into a "Tagged" folder
inside that folder.

Requires: Python 3 (tkinter is included), Pillow (pip install pillow) for the
photo preview, and ExifTool (https://exiftool.org).
Works on Mac and Windows.
"""

import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import ssl
import tempfile
import threading
import tkinter as tk
import urllib.request
import webbrowser
import zipfile
from html.parser import HTMLParser
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageOps, ImageTk
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

APP_VERSION = "dev"   # the GitHub build replaces this with the release number
# Where new versions are published, as "owner/repo" (the part of your repo's web
# address after github.com/). Leave the placeholder to switch update checks off.
UPDATE_REPO = "semore1898/sidearm-photo-tagger"

MATCH_SPORTS = {"volleyball", "tennis", "soccer"}
SPORTS = [
    "Baseball", "Men's Basketball", "Women's Basketball", "Bowling",
    "Cross Country", "Football", "Golf", "Men's Soccer", "Women's Soccer",
    "Softball", "Swimming", "Tennis", "Track and Field", "Volleyball",
]


def is_match_sport(sport):
    """True for volleyball, tennis, soccer (men's/women's prefix ignored)."""
    s = sport.lower().strip()
    for prefix in ("men's ", "women's ", "mens ", "womens "):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s in MATCH_SPORTS
EXTS = {".jpg", ".jpeg"}


# ---------------------------------------------------------------- exiftool
def find_exiftool():
    here = os.path.dirname(os.path.abspath(__file__))
    names = ["exiftool.exe", "exiftool"] if os.name == "nt" else ["exiftool"]
    # Packaged .app: exiftool is bundled in "exiftool_bundle"
    bases = [b for b in (getattr(sys, "_MEIPASS", None), here) if b]
    if os.name != "nt":
        for base in bases:
            p = os.path.join(base, "exiftool_bundle", "exiftool")
            if os.path.isfile(p):
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    pass
                return p
    for base in bases:
        for n in names:
            p = os.path.join(base, n)
            if os.path.isfile(p):
                return p
    found = shutil.which("exiftool")
    if found:
        return found
    for p in ("/opt/homebrew/bin/exiftool", "/usr/local/bin/exiftool"):
        if os.path.isfile(p):
            return p
    return None


def safe(text):
    """Flatten line breaks and control characters in anything we hand to ExifTool."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text)).strip()


def run(cmd):
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # no console window
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", **kwargs)


def _names_from(data):
    raw = data.get("Keywords") or data.get("Subject") or []
    if not isinstance(raw, list):
        raw = [raw]
    names = []
    for item in raw:
        for part in re.split(r"[;,]", safe(item)):
            part = part.strip()
            if part and part not in names:
                names.append(part)
    return names


def read_keywords(exiftool, path):
    r = run([exiftool, "-json", "-charset", "iptc=utf8", "-IPTC:Keywords",
             "-XMP-dc:Subject", path])
    if r.returncode != 0 or not r.stdout.strip():
        return []
    return _names_from(json.loads(r.stdout)[0])


def read_keywords_batch(exiftool, paths):
    """Keywords for many photos with a few ExifTool runs instead of one each.
    Returns {normalized path: [names]}. Photos ExifTool couldn't read are left out."""
    paths = list(paths)
    result = {}
    for start in range(0, len(paths), 200):
        chunk = paths[start:start + 200]
        argfile = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False,
                                             encoding="utf-8") as tf:
                tf.write("\n".join(["-json", "-charset", "iptc=utf8",
                                    "-IPTC:Keywords", "-XMP-dc:Subject"] + chunk))
                argfile = tf.name
            r = run([exiftool, "-@", argfile])
        finally:
            if argfile and os.path.exists(argfile):
                os.unlink(argfile)
        if not r.stdout.strip():
            continue
        try:
            entries = json.loads(r.stdout)
        except ValueError:
            continue
        for entry in entries:
            if entry.get("SourceFile"):
                result[os.path.normpath(entry["SourceFile"])] = _names_from(entry)
    return result


IGNORE_TAG = "_ignore"  # keyword that tells Step 2 to leave a photo alone
TEAM_TAG = "Team"       # keyword for a team photo: generic caption and file name


def is_team_name(name):
    return name.casefold() == TEAM_TAG.casefold()


def split_ignore(names):
    """('Becca Heineman', '_ignore') -> (['Becca Heineman'], True)"""
    clean = [n for n in names if n.casefold() != IGNORE_TAG]
    return clean, len(clean) != len(names)


# ------------------------------------------------------------ text builders
def clean_word(w):
    return re.sub(r"[^A-Za-z0-9]", "", w)


def handle(name):
    """'Becca Heineman' -> 'bheineman'"""
    words = [w for w in name.split() if clean_word(w)]
    if not words:
        return ""
    if len(words) == 1:
        return clean_word(words[0]).lower()
    return (clean_word(words[0])[0] + clean_word(words[-1])).lower()


def possessive(team):
    """FHU -> FHU's, Lions -> Lions' (AP style for names ending in s)."""
    return team + ("'" if team.lower().endswith("s") else "'s")


def join_names(names):
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def caption_player_names(names, player_numbers):
    """Add roster jersey numbers to caption names: 'Rico Yarbrough (0)'."""
    caption_names = []
    for name in names:
        number = player_numbers.get(name.casefold(), "")
        caption_names.append(f"{name} ({number})" if number else name)
    return join_names(caption_names)


def build_texts(names, team, sport, opponent, date, player_numbers):
    """Headline, caption and file-name base for one photo.
    Returns (headline, caption, base, generic) where generic means no player name."""
    noun = "match" if is_match_sport(sport) else "game"
    names = [n for n in names if not is_team_name(n)]
    handles = [handle(n) for n in names if handle(n)]
    if handles:
        headline = " ".join(handles)
        caption = (f"{caption_player_names(names, player_numbers)} in "
                   f"{possessive(team)} {sport.lower()} {noun} against "
                   f"{opponent} on {date}")
        return headline, caption, f"{'-'.join(handles)}-vs-{slug(opponent)}", False
    caption = f"{team} {sport.lower()} in action against {opponent} on {date}"
    return "", caption, f"team-vs-{slug(opponent)}", True


def slug(text):
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[^A-Za-z0-9]+", "-", text.strip().lower())
    return text.strip("-")


def process(exiftool, folder, team, sport, opponent, date, photographer, crop_boxes,
            player_numbers, mark_done, log, done):
    try:
        team, sport, opponent, date, photographer = (safe(team), safe(sport), safe(opponent),
                                                         safe(date), safe(photographer))
        out = os.path.join(folder, "Tagged")
        os.makedirs(out, exist_ok=True)
        noun = "match" if is_match_sport(sport) else "game"
        opp_slug = slug(opponent)
        files = sorted(f for f in os.listdir(folder)
                       if os.path.splitext(f)[1].lower() in EXTS
                       and not f.startswith("."))
        if not files:
            log("No .jpg files found in that folder.")
            return
        used = {}
        ok = skipped = ignored = 0
        processed = {}
        tags = load_tags(folder)
        batch = read_keywords_batch(
            exiftool, [os.path.normpath(os.path.join(folder, f)) for f in files])
        for f in files:
            src = os.path.normpath(os.path.join(folder, f))
            names, is_ignored = effective_names(src, tags, batch, exiftool)
            if is_ignored:
                log(f"Ignored (left alone): {f}")
                ignored += 1
                continue
            headline, caption, base, generic = build_texts(
                names, team, sport, opponent, date, player_numbers)
            if generic:
                log(f"No player on {f} (used generic caption)")
                skipped += 1
            count = used.get(base, 0) + 1
            used[base] = count
            fname = f"{base}.jpg" if count == 1 else f"{base}-{count}.jpg"
            dest = os.path.join(out, fname)
            crop = crop_boxes.get(src) if crop_boxes else None
            if crop and HAVE_PIL:
                try:
                    with Image.open(src) as source_image:
                        oriented = ImageOps.exif_transpose(source_image)
                        l, t, r, b = crop
                        cropped = oriented.crop((int(round(l)), int(round(t)),
                                                 int(round(r)), int(round(b))))
                        save_kwargs = {}
                        exif = oriented.getexif()
                        if exif:
                            exif[274] = 1  # pixels are now physically oriented
                            save_kwargs["exif"] = exif.tobytes()
                        if oriented.info.get("icc_profile"):
                            save_kwargs["icc_profile"] = oriented.info["icc_profile"]
                        # Website-ready output: exact 1920x1080 pixels (16:9).
                        resampling = getattr(Image, "Resampling", Image).LANCZOS
                        website_image = cropped.resize((1920, 1080), resampling)
                        website_image.save(dest, format="JPEG", quality=95, **save_kwargs)
                except Exception as crop_error:
                    log(f"CROP ERROR on {f}: {crop_error}")
                    continue
            else:
                shutil.copy2(src, dest)

            args = [
                "-charset", "utf8",
                "-codedcharacterset=utf8",
                "-overwrite_original", "-m",
            ]
            if crop and HAVE_PIL:
                # Pillow drops IPTC/XMP when it re-saves a cropped photo, so copy
                # everything back from the original. The pixels are already
                # rotated upright, so force Orientation to normal afterwards.
                args += ["-TagsFromFile", src, "-all:all",
                         "-Orientation#=1", "-ThumbnailImage="]
            # The copy gets exactly the names chosen in the app as its keywords.
            args += ["-IPTC:Keywords=", "-XMP-dc:Subject="]
            for n in map(safe, names):
                args += [f"-IPTC:Keywords+={n}", f"-XMP-dc:Subject+={n}"]
            args += [
                f"-IPTC:Headline={headline}",
                f"-XMP-photoshop:Headline={headline}",
                f"-IPTC:Caption-Abstract={caption}",
                f"-XMP-dc:Description={caption}",
                f"-EXIF:ImageDescription={caption}",
                dest,
            ]
            if photographer:
                args[-1:-1] = [f"-EXIF:Copyright={photographer}",
                               f"-IPTC:CopyrightNotice={photographer}",
                               f"-XMP-dc:Rights={photographer}"]
            with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False,
                                             encoding="utf-8") as tf:
                tf.write("\n".join(args))
                argfile = tf.name
            r = run([exiftool, "-@", argfile])
            os.unlink(argfile)
            if r.returncode != 0:
                log(f"ERROR on {f}: {r.stderr.strip()}")
                continue
            log(f"{f}  ->  {fname}")
            ok += 1
            processed[src] = names
        if mark_done and processed:
            good = mark_ignored(folder, processed)
            log(f"\nMarked {len(processed)} photo(s) as ignored so the next game "
                "skips them." if good else
                "\nCouldn't save the ignore marks in this folder.")
        log(f"\nDone. {ok} tagged ({skipped} had no player name and got the "
            f"generic caption). {ignored} ignored.\nSaved in: {out}")
    except Exception as e:  # noqa
        log(f"Unexpected error: {e}")
    finally:
        done()


# --------------------------------------------------------------- roster import
class _RosterParser(HTMLParser):
    """Pulls player names out of a Sidearm roster page."""

    def __init__(self):
        super().__init__()
        self.tables, self.links = [], []
        self._table = self._row = self._cell = None
        self._skip = 0
        self._href = None
        self._link_text = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "table":
            self._table = []
            self.tables.append(self._table)
        elif tag == "tr" and self._table is not None:
            self._row = []
            self._table.append(self._row)
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "a":
            href = a.get("href") or ""
            if re.search(r"/roster/[^/?#]+/\d+", href):
                self._href, self._link_text = href, []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(re.sub(r"\s+", " ", " ".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr":
            self._row = None
        elif tag == "table":
            self._table = None
        elif tag == "a" and self._href:
            text = re.sub(r"\s+", " ", " ".join(self._link_text)).strip()
            if text:
                self.links.append(text)
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        d = data.strip()
        if not d:
            return
        if self._cell is not None:
            self._cell.append(d)
        if self._href:
            self._link_text.append(d)


def parse_roster_players(html):
    """Return roster records with names and jersey numbers when available."""
    p = _RosterParser()
    p.feed(html)
    players, seen = [], set()
    number_headers = {"no", "no.", "#", "num", "number", "jersey", "jersey number"}
    name_headers = {"name", "full name", "player"}
    for table in p.tables:
        header = None
        for row_i, row in enumerate(table):
            low = [c.strip().lower() for c in row]
            if "title" in low:
                break
            name_col = next((i for i, value in enumerate(low) if value in name_headers), None)
            if name_col is not None:
                number_col = next((i for i, value in enumerate(low) if value in number_headers), None)
                header = (row_i, name_col, number_col)
                break
        if header is None:
            continue
        row_i, name_col, number_col = header
        for row in table[row_i + 1:]:
            if name_col >= len(row):
                continue
            name = re.sub(r"^\d+\s+", "", row[name_col]).strip()
            number = row[number_col].strip().lstrip("#") if number_col is not None and number_col < len(row) else ""
            if not re.fullmatch(r"\d{1,3}", number):
                number = ""
            key = name.casefold()
            if name and 1 <= len(name.split()) <= 5 and not re.search(r"\d", name) and key not in seen:
                players.append({"name": name, "number": number})
                seen.add(key)
    if not players:
        for text in p.links:
            if re.fullmatch(r"[A-Za-z.'’\- ]+", text) and "bio" not in text.lower():
                name = text.strip()
                if name.casefold() not in seen:
                    players.append({"name": name, "number": ""})
                    seen.add(name.casefold())
    return players


def parse_roster_names(html):
    """Backward-compatible names-only roster parser."""
    return [player["name"] for player in parse_roster_players(html)]


def normalize_player(value):
    """Accept old name-only entries, structured records, or editable roster lines."""
    if isinstance(value, dict):
        name = str(value.get("name", "")).strip()
        number = str(value.get("number", "")).strip().lstrip("#")
    else:
        line = str(value).strip()
        match = re.match(r"^#?(\d{1,3})\s*(?:\|\s*|\s+)(.+)$", line)
        if match:
            number, name = match.group(1), match.group(2).strip()
        else:
            number, name = "", line
    if not re.fullmatch(r"\d{1,3}", number):
        number = ""
    return {"name": name, "number": number}


def player_label(player):
    player = normalize_player(player)
    return f"#{player['number']} {player['name']}" if player["number"] else player["name"]


def fetch_html(url):
    url = url.strip()
    if not url.lower().startswith("http"):
        url = "https://" + url
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/605.1.15 (KHTML, like Gecko) Safari/605.1.15"})
    with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
        return r.read().decode("utf-8", errors="replace")


# --------------------------------------------------------------------- GUI
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".photo_tagger.json")
OLD_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".fhu_photo_tagger.json")


def load_config():
    for path in (CONFIG_PATH, OLD_CONFIG_PATH):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa
            continue
    return {}


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


CROPS_FILENAME = ".photo_tagger_crops.json"


def load_crops(folder):
    """Crops saved for this folder: {full path: (left, top, right, bottom)}."""
    try:
        with open(os.path.join(folder, CROPS_FILENAME), encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:  # noqa
        return {}
    crops = {}
    for name, box in raw.items():
        path = os.path.normpath(os.path.join(folder, name))
        if os.path.exists(path) and isinstance(box, list) and len(box) == 4:
            crops[path] = tuple(float(v) for v in box)
    return crops


def save_crops(folder, crop_boxes):
    here = os.path.normpath(folder)
    data = {os.path.basename(p): list(box) for p, box in crop_boxes.items()
            if os.path.dirname(os.path.normpath(p)) == here}
    path = os.path.join(folder, CROPS_FILENAME)
    try:
        if data:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        elif os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


TAGS_FILENAME = ".photo_tagger_tags.json"


def load_tags(folder):
    """Tags chosen in Step 1, kept in a small file in the photo folder:
    {full path: {"names": [...], "ignored": bool}}."""
    try:
        with open(os.path.join(folder, TAGS_FILENAME), encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:  # noqa
        return {}
    tags = {}
    for name, entry in raw.items():
        if isinstance(entry, dict) and isinstance(entry.get("names"), list):
            tags[os.path.normpath(os.path.join(folder, name))] = {
                "names": [str(n) for n in entry["names"]],
                "ignored": bool(entry.get("ignored"))}
    return tags


def save_tags(folder, tags):
    here = os.path.normpath(folder)
    data = {os.path.basename(p): e for p, e in tags.items()
            if os.path.dirname(os.path.normpath(p)) == here}
    path = os.path.join(folder, TAGS_FILENAME)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


def effective_names(path, tags, batch, exiftool):
    """(names, ignored) for a photo. A tag saved in the app wins; otherwise use
    the keywords already inside the photo (for example from Lightroom)."""
    entry = tags.get(path)
    if entry is not None:
        return list(entry["names"]), bool(entry["ignored"])
    names = batch.get(path) if batch is not None else None
    if names is None:
        names = read_keywords(exiftool, path)
    return split_ignore(names)


def mark_ignored(folder, names_by_path):
    """Mark photos as ignored in the tags file (used after Step 2 if asked)."""
    tags = load_tags(folder)
    for p, names in names_by_path.items():
        tags[p] = {"names": list(names), "ignored": True}
    return save_tags(folder, tags)


def scan_folder(exiftool, folder, team, sport, opponent, date, roster_names,
                crop_boxes, player_numbers):
    """What Step 2 is about to do, without changing anything."""
    files = [os.path.normpath(os.path.join(folder, f))
             for f in sorted(os.listdir(folder))
             if os.path.splitext(f)[1].lower() in EXTS and not f.startswith(".")]
    batch = read_keywords_batch(exiftool, files)
    tags = load_tags(folder)
    stats = dict(total=len(files), tagged=0, team=0, untagged=0, ignored=0,
                 crops=0, unknown=[], sample=None)
    for src in files:
        clean, is_ignored = effective_names(src, tags, batch, exiftool)
        if is_ignored:
            stats["ignored"] += 1
            continue
        players = [n for n in clean if not is_team_name(n)]
        stats["tagged" if players else "team" if clean else "untagged"] += 1
        if src in crop_boxes:
            stats["crops"] += 1
        if roster_names:
            for n in players:
                if n.casefold() not in roster_names and n not in stats["unknown"]:
                    stats["unknown"].append(n)
        if stats["sample"] is None:
            h, c, base, _g = build_texts(clean, team, sport, opponent, date,
                                         player_numbers)
            stats["sample"] = (os.path.basename(src), f"{base}.jpg", h, c)
    return stats


# ----------------------------------------------------------------- updates
def update_enabled():
    return "/" in UPDATE_REPO and not UPDATE_REPO.startswith("your-github-username")


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa
        return ssl.create_default_context()


def version_tuple(text):
    return [int(n) for n in re.findall(r"\d+", text)] or [0]


def is_newer(remote, local):
    a, b = version_tuple(remote), version_tuple(local)
    n = max(len(a), len(b))
    return a + [0] * (n - len(a)) > b + [0] * (n - len(b))


def latest_release(repo):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"User-Agent": "PhotoTagger",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15, context=ssl_context()) as r:
        return json.loads(r.read().decode("utf-8"))


def pick_asset(release):
    """The file in the release that matches this computer (and this app's chip)."""
    assets = release.get("assets") or []
    if sys.platform == "darwin":
        arch = "apple-silicon" if platform.machine() == "arm64" else "intel"
        for ext in (".pkg", ".dmg"):
            for a in assets:
                name = a.get("name", "")
                if name.endswith(ext) and f"-mac-{arch}" in name:
                    return a
    elif os.name == "nt":
        for a in assets:
            if a.get("name", "").endswith("-windows.zip"):
                return a
    return None


def download_asset(asset, repo, dest_dir, progress=None):
    """Download a release file into dest_dir, checking its checksum when GitHub
    provides one. Only downloads from this repo's own release page."""
    url = asset.get("browser_download_url", "")
    if not url.startswith(f"https://github.com/{repo}/releases/download/"):
        raise ValueError("The download address isn't on the project's release page.")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(asset["name"]))
    part = dest + ".part"
    sha = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "PhotoTagger"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ssl_context()) as r, \
                open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
            done = 0
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:") and digest[7:].lower() != sha.hexdigest():
            raise ValueError("The download didn't match its checksum, so it was discarded.")
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.unlink(part)
    return dest


def open_download(path):
    """Mac: open the installer. Windows: unzip beside the zip and open the folder."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        folder = os.path.splitext(path)[0]
        with zipfile.ZipFile(path) as z:
            z.extractall(folder)
        os.startfile(folder)  # noqa
        return folder
    return path


def show_update_dialog(root, release, cfg):
    tag = release.get("tag_name", "")
    win = tk.Toplevel(root)
    win.title("Update available")
    win.geometry("520x420")
    win.transient(root)
    ttk.Label(win, text=f"Photo Tagger {tag} is available.\nYou have version "
              f"{APP_VERSION}.", font=("", 13, "bold")).pack(anchor="w", padx=14,
                                                              pady=(14, 6))
    notes = tk.Text(win, height=10, wrap="word")
    notes.pack(fill="both", expand=True, padx=14)
    body = (release.get("body") or "").strip() or "(No release notes.)"
    notes.insert("1.0", body[:1500])
    notes.config(state="disabled")
    status = ttk.Label(win, text="", wraplength=480)
    status.pack(anchor="w", padx=14, pady=(8, 2))
    bar = ttk.Progressbar(win, mode="determinate", maximum=100)
    row = ttk.Frame(win)
    row.pack(pady=10)

    def finish_ok(msg):
        status.config(text=msg)
        bar.pack_forget()
        close_btn.config(state="normal")

    def start():
        asset = pick_asset(release)
        if asset is None:
            webbrowser.open(release.get("html_url", f"https://github.com/{UPDATE_REPO}/releases"))
            win.destroy()
            return
        for b in (dl_btn, later_btn, skip_btn):
            b.config(state="disabled")
        bar.pack(fill="x", padx=14, pady=(0, 4))
        status.config(text="Downloading...")

        def progress(done, total):
            if total:
                root.after(0, lambda: bar.config(value=done * 100 / total))

        def work():
            try:
                dest = download_asset(asset, UPDATE_REPO,
                                      os.path.join(os.path.expanduser("~"), "Downloads"),
                                      progress)
                where = open_download(dest)
                if sys.platform == "darwin":
                    msg = ("Downloaded. The installer is opening. Quit Photo Tagger "
                           "before you finish installing.")
                else:
                    msg = (f"Downloaded and unzipped to:\n{where}\nClose Photo Tagger "
                           "and run the new one from that folder.")
            except Exception as e:  # noqa
                msg = f"Couldn't download the update: {e}"
            root.after(0, lambda: finish_ok(msg))

        threading.Thread(target=work, daemon=True).start()

    def skip_version():
        cfg["skip_version"] = tag
        save_config(cfg)
        win.destroy()

    dl_btn = ttk.Button(row, text="Download and install", command=start)
    dl_btn.pack(side="left", padx=4)
    later_btn = ttk.Button(row, text="Later", command=win.destroy)
    later_btn.pack(side="left", padx=4)
    skip_btn = ttk.Button(row, text="Skip this version", command=skip_version)
    skip_btn.pack(side="left", padx=4)
    close_btn = ttk.Button(row, text="Close", command=win.destroy, state="disabled")
    close_btn.pack(side="left", padx=4)


def check_for_updates(root, cfg, manual=False):
    """Ask GitHub for the newest release, in the background."""
    if APP_VERSION == "dev":
        if manual:
            messagebox.showinfo("Updates", "This is a development copy, so there's "
                                "nothing to compare. Updates work in the installed app.")
        return
    if not update_enabled():
        if manual:
            messagebox.showinfo("Updates", "Update checking isn't set up: set "
                                "UPDATE_REPO near the top of photo_tagger.py.")
        return

    def note(title, text):
        if manual:
            root.after(0, lambda: messagebox.showinfo(title, text))

    def work():
        try:
            release = latest_release(UPDATE_REPO)
        except Exception as e:  # noqa
            note("Updates", f"Couldn't check for updates: {e}")
            return
        tag = release.get("tag_name", "")
        if not is_newer(tag, APP_VERSION):
            note("Updates", f"You're up to date (version {APP_VERSION}).")
            return
        if not manual and cfg.get("skip_version") == tag:
            return
        root.after(0, lambda: show_update_dialog(root, release, cfg))

    threading.Thread(target=work, daemon=True).start()


def list_photos(folder):
    return [os.path.normpath(os.path.join(folder, f))
            for f in sorted(os.listdir(folder))
            if os.path.splitext(f)[1].lower() in EXTS and not f.startswith(".")]


class TaggerTab(ttk.Frame):
    """Step 1: look at each photo and type the player name(s)."""

    @property
    def W(self):  # current width of the photo preview
        w = self.preview.winfo_width()
        return w if w > 1 else 820

    @property
    def H(self):  # current height of the photo preview
        h = self.preview.winfo_height()
        return h if h > 1 else 460

    def __init__(self, parent, exiftool, cfg, sport_var):
        super().__init__(parent)
        self.exiftool = exiftool
        self.cfg = cfg
        self.sport_var = sport_var
        self.roster = []
        self.files, self.i, self.photo = [], 0, None
        self.prev_names = []
        self.saving = False
        self.ignored = False
        self.folder = ""
        self.states = {}       # path -> "tagged" | "untagged" | "ignored"
        self.tags = {}         # tags chosen in Step 1 (saved in the folder, not the photos)
        self.file_names = {}   # keywords already inside the photos (read-only)
        self.ignored_var = tk.BooleanVar(value=False)
        self.fitted = True     # preview is "fit to window" (re-fits when resized)
        self._resize_job = None
        self._sash_ready = False
        self.cols = 4          # columns in the name table (changes with window width)
        self._shown = []
        self.team_btn = None
        self.team_var = tk.BooleanVar(value=False)
        self.cell_w = self.calc_cell_width()

        srow = ttk.Frame(self)
        srow.pack(fill="x", padx=10, pady=(8, 2))
        ttk.Label(srow, text="Sport").pack(side="left")
        ttk.Combobox(srow, textvariable=sport_var, values=SPORTS,
                     width=22).pack(side="left", padx=6)
        self.roster_label = ttk.Label(srow, text="")
        self.roster_label.pack(side="left", padx=6)
        ttk.Button(srow, text="Edit roster...",
                   command=self.edit_roster).pack(side="right")
        sport_var.trace_add("write", lambda *a: self.load_roster())

        # Two panes with a draggable bar between them: photo on top, names below.
        self.paned = tk.PanedWindow(self, orient="vertical", sashwidth=10,
                                    sashrelief="raised", bd=0, opaqueresize=True)
        self.paned.pack(fill="both", expand=True)
        top = ttk.Frame(self.paned)
        bottom = ttk.Frame(self.paned)
        self.paned.add(top, minsize=200, stretch="always")
        self.paned.add(bottom, minsize=240, stretch="always")
        self.paned.bind("<Configure>", self.on_paned_configure)
        self.paned.bind("<ButtonRelease-1>", self.save_sash)

        self.info = ttk.Label(top, text="Choose a photo folder above.")
        self.info.pack(anchor="w", padx=10, pady=(4, 2))
        zoom_row = ttk.Frame(top)
        zoom_row.pack(side="bottom", pady=(3, 3))

        # Interactive photo preview: scroll to zoom, drag to pan.
        self.preview = tk.Canvas(top, bg="#222", highlightthickness=0,
                                 cursor="crosshair", width=200, height=100)
        self.preview.pack(fill="both", expand=True, padx=10)
        self.preview.bind("<Configure>", self.on_preview_resize)
        self.original_img = None
        self.preview_photo = None
        self.zoom = 1.0
        self.preview_x = 0.0
        self.preview_y = 0.0
        self._drag_anchor = None
        self.crop_boxes = {}  # file path -> (left, top, right, bottom), in oriented image pixels
        self.crop_mode = False
        self._crop_drag_anchor = None
        self.preview.bind("<MouseWheel>", self.on_preview_wheel)
        self.preview.bind("<Button-4>", lambda e: self.zoom_at(e.x, e.y, 1.2))
        self.preview.bind("<Button-5>", lambda e: self.zoom_at(e.x, e.y, 1 / 1.2))
        self.preview.bind("<ButtonPress-1>", self.start_pan)
        self.preview.bind("<B1-Motion>", self.pan_preview)
        self.preview.bind("<Double-Button-1>", self.reset_zoom)
        self.preview.bind("<ButtonRelease-1>", self.crop_release)
        self.preview.bind("<Motion>", self.crop_hover)
        try:
            self.preview.bind("<TouchpadScroll>", self.on_touchpad_scroll)
        except tk.TclError:
            pass  # older Tk: trackpad scrolling arrives as <MouseWheel>
        self.preview.bind("<Shift-MouseWheel>", self.on_preview_hscroll)
        self.pinch_ok = False
        self._pinch_monitor = self._pinch_handler = None
        mod = "Command" if sys.platform == "darwin" else "Control"
        for key in ("equal", "plus"):
            self.bind_all(f"<{mod}-{key}>", lambda e: self.zoom_keys(1.25))
        self.bind_all(f"<{mod}-minus>", lambda e: self.zoom_keys(1 / 1.25))
        self.bind_all(f"<{mod}-Key-0>", lambda e: self.reset_zoom())
        back_key, fwd_key = (("<Command-bracketleft>", "<Command-bracketright>")
                             if sys.platform == "darwin" else
                             ("<Alt-Left>", "<Alt-Right>"))
        self.bind_all(back_key, lambda e: self.back() if self.winfo_ismapped() else None)
        self.bind_all(fwd_key, lambda e: self.advance() if self.winfo_ismapped() else None)

        ttk.Button(zoom_row, text="−", width=4,
                   command=lambda: self.zoom_at(self.W / 2, self.H / 2, 1 / 1.25)
                   ).pack(side="left", padx=2)
        ttk.Button(zoom_row, text="+", width=4,
                   command=lambda: self.zoom_at(self.W / 2, self.H / 2, 1.25)
                   ).pack(side="left", padx=2)
        ttk.Button(zoom_row, text="Fit / Reset",
                   command=self.reset_zoom).pack(side="left", padx=2)
        self.crop_button = ttk.Button(zoom_row, text="16:9 Crop",
                                      command=self.toggle_crop_mode)
        self.crop_button.pack(side="left", padx=2)
        self.clear_crop_button = ttk.Button(zoom_row, text="Clear Crop",
                                            command=self.clear_crop)
        self.clear_crop_button.pack(side="left", padx=2)
        self.zoom_label = ttk.Label(zoom_row, text="", width=8)
        self.zoom_label.pack(side="left", padx=(10, 2))
        self.setup_pinch()
        if self.pinch_ok:
            ttk.Label(zoom_row, text="Pinch to zoom, two-finger scroll to pan"
                      ).pack(side="left", padx=4)

        ttk.Label(bottom, text="Click player names below (click again to undo), "
                  "or type. Enter = save and next."
                  ).pack(anchor="w", padx=10, pady=(8, 2))
        self.var = tk.StringVar()
        self.entry = ttk.Entry(bottom, textvariable=self.var, font=("", 14))
        self.entry.pack(fill="x", padx=10)
        self.var.trace_add("write", lambda *a: self.sync())
        self.entry.bind("<Return>", lambda e: self.save_next())

        footer = ttk.Frame(bottom)  # buttons and status stay put under the table
        footer.pack(side="bottom", fill="x")
        wrap = ttk.Frame(bottom)
        wrap.pack(fill="both", expand=True, padx=10, pady=4)
        self.canvas = tk.Canvas(wrap, height=60, highlightthickness=0)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.btn_frame = ttk.Frame(self.canvas)
        self.btn_window = self.canvas.create_window((0, 0), window=self.btn_frame,
                                                    anchor="nw")
        self.canvas.bind("<Configure>", self.on_table_resize)
        self.btn_frame.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all(
            "<MouseWheel>", self.on_wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))
        self.buttons = {}
        self.syncing = False

        row = ttk.Frame(footer)
        row.pack(pady=4)
        ttk.Button(row, text="< Back", command=self.back).pack(side="left", padx=3)
        ttk.Button(row, text="Same as previous",
                   command=self.same_as_prev).pack(side="left", padx=3)
        ttk.Button(row, text="Skip (ignore)", command=self.skip).pack(side="left", padx=3)
        ttk.Checkbutton(row, text="Ignored", variable=self.ignored_var,
                        command=self.toggle_ignored).pack(side="left", padx=3)
        ttk.Button(row, text="Save and next (Enter)",
                   command=self.save_next).pack(side="left", padx=3)
        ttk.Button(row, text="Next untagged \u203a",
                   command=self.next_untagged).pack(side="left", padx=3)

        self.status = ttk.Label(footer, text="")
        self.status.pack(anchor="w", padx=10)
        self.load_roster()

    # ---- resizable layout
    def on_paned_configure(self, event):
        """Put the divider at its saved spot (default: photo gets ~58%) once."""
        if self._sash_ready or event.height < 300:
            return
        self._sash_ready = True
        try:
            ratio = float(self.cfg.get("sash_ratio", 0.58))
        except (TypeError, ValueError):
            ratio = 0.58
        ratio = min(0.8, max(0.25, ratio))
        self.after_idle(lambda: self.paned.sash_place(0, 0, int(event.height * ratio)))

    def save_sash(self, _event=None):
        try:
            h = self.paned.winfo_height()
            y = self.paned.sash_coord(0)[1]
            if h > 300:
                self.cfg["sash_ratio"] = round(y / h, 3)
                save_config(self.cfg)
        except Exception:  # noqa
            pass

    def on_preview_resize(self, _event=None):
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(60, self.apply_preview_resize)

    def apply_preview_resize(self):
        self._resize_job = None
        if self.original_img is None:
            return
        if self.fitted:
            self.reset_zoom()
        else:
            self.render_preview()

    def calc_cell_width(self):
        try:
            import tkinter.font as tkfont
            return tkfont.nametofont("TkDefaultFont").measure("0") * 20 + 30
        except Exception:  # noqa
            return 190

    def on_table_resize(self, event):
        """As the window gets wider or narrower, the name table re-flows."""
        self.canvas.itemconfigure(self.btn_window, width=event.width)
        cols = max(1, event.width // self.cell_w)
        if cols != self.cols:
            self.cols = cols
            if self.team_btn is not None:
                self.layout_buttons(self._shown, reset_scroll=False)

    # ---- roster
    def load_roster(self):
        sport = self.sport_var.get().strip()
        self.roster = [normalize_player(p) for p in self.cfg.get("rosters", {}).get(sport, [])]
        self.roster = [p for p in self.roster if p["name"]]
        if not sport:
            msg = "Pick a sport to load its roster"
        elif self.roster:
            msg = f"{len(self.roster)} players on roster"
        else:
            msg = "No roster saved yet. Click Edit roster."
        self.roster_label.config(text=msg)
        self.build_buttons()

    def edit_roster(self):
        sport = self.sport_var.get().strip()
        if not sport:
            messagebox.showinfo("Pick a sport", "Choose a sport first.")
            return
        win = tk.Toplevel(self)
        win.title(f"{sport} roster")
        win.geometry("460x600")
        ttk.Label(win, text="Roster page web address (the roster page for this team on "
                  "your school's athletics site)").pack(anchor="w", padx=10,
                                                     pady=(10, 2))
        url_var = tk.StringVar(value=self.cfg.get("roster_urls", {}).get(sport, ""))
        urow = ttk.Frame(win)
        urow.pack(fill="x", padx=10)
        ttk.Entry(urow, textvariable=url_var).pack(side="left", fill="x",
                                                   expand=True)
        text = tk.Text(win)

        def do_import():
            url = url_var.get().strip()
            if not url:
                messagebox.showinfo("Web address", "Paste the roster page "
                                    "address first.", parent=win)
                return
            win.config(cursor="watch")
            win.update_idletasks()
            try:
                players = parse_roster_players(fetch_html(url))
            except Exception as e:  # noqa
                win.config(cursor="")
                messagebox.showerror("Couldn't load the page", str(e), parent=win)
                return
            win.config(cursor="")
            if not players:
                messagebox.showwarning(
                    "No names found",
                    "That page didn't have a roster table I could read. You "
                    "can still paste the names below, one per line.",
                    parent=win)
                return
            text.delete("1.0", "end")
            text.insert("1.0", "\n".join(player_label(p) for p in players))
            status.config(text=f"Found {len(players)} players. Check names and numbers, then "
                               "click Save roster.")

        ttk.Button(urow, text="Import", command=do_import).pack(side="left",
                                                                padx=(6, 0))
        status = ttk.Label(win, text="One player per line. Use #12 Jane Smith (or 12 | Jane Smith) to include a jersey number. You can edit the "
                           "list by hand.")
        status.pack(anchor="w", padx=10, pady=6)
        text.pack(fill="both", expand=True, padx=10)
        text.insert("1.0", "\n".join(player_label(p) for p in self.roster))

        def save():
            players = [normalize_player(ln) for ln in text.get("1.0", "end").splitlines()
                       if ln.strip()]
            self.cfg.setdefault("rosters", {})[sport] = [p for p in players if p["name"]]
            self.cfg.setdefault("roster_urls", {})[sport] = url_var.get().strip()
            save_config(self.cfg)
            win.destroy()
            self.load_roster()

        ttk.Button(win, text="Save roster", command=save).pack(pady=8)

    # ---- loading / showing
    def load(self, folder):
        try:
            self.files = list_photos(folder)
        except OSError:
            self.files = []
        self.folder = os.path.normpath(folder)
        self.states = {}
        self.file_names = {}
        self.tags = load_tags(self.folder)
        self.crop_boxes = load_crops(self.folder)
        self.i = 0
        if not self.files:
            self.info.config(text="No .jpg files found in that folder.")
            self.original_img = None
            self.preview.delete("all")
            return
        self.show()
        self.refresh_states()

    # ---- progress counter and jumping around
    def update_info(self):
        if not self.files:
            return
        path = self.files[self.i]
        vals = [self.states.get(p, "untagged") for p in self.files]
        self.info.config(
            text=f"Photo {self.i + 1} of {len(self.files)}: {os.path.basename(path)}"
                 + ("  (ignored)" if self.states.get(path) == "ignored" else "")
                 + f"     {vals.count('tagged')} tagged, {vals.count('ignored')} "
                   f"ignored, {vals.count('untagged')} to go")

    def effective(self, path):
        """(names, ignored) for a photo: the app's saved tag, else its own keywords."""
        entry = self.tags.get(path)
        if entry is not None:
            return list(entry["names"]), bool(entry["ignored"])
        names = self.file_names.get(path)
        if names is None:
            names = read_keywords(self.exiftool, path)
            self.file_names[path] = names
        return split_ignore(names)

    def set_tag(self, path, names, ignored):
        """Save one photo's tag in the folder's tags file. Photos aren't touched."""
        disk = load_tags(self.folder)  # re-read first so nothing else gets overwritten
        disk[path] = {"names": list(names), "ignored": bool(ignored)}
        if not save_tags(self.folder, disk):
            return False
        self.tags = disk
        return True

    def refresh_states(self, paths=None):
        """Re-read the saved tags and work out which photos are tagged or ignored."""
        if not self.files:
            return
        self.tags = load_tags(self.folder)
        token = self.folder
        missing = [p for p in self.files if p not in self.file_names]

        def recompute():
            for p in self.files:
                names, is_ignored = self.effective_quick(p)
                self.states[p] = ("ignored" if is_ignored
                                  else "tagged" if names else "untagged")
            self.update_info()

        if not missing:
            recompute()
            return

        def work():
            try:
                batch = read_keywords_batch(self.exiftool, missing)
            except Exception:  # noqa
                batch = {}

            def apply():
                if token != self.folder:
                    return
                for p in missing:
                    self.file_names[p] = batch.get(p, [])
                recompute()
            self.after(0, apply)

        threading.Thread(target=work, daemon=True).start()

    def effective_quick(self, path):
        """Like effective(), but never starts an ExifTool run."""
        entry = self.tags.get(path)
        if entry is not None:
            return list(entry["names"]), bool(entry["ignored"])
        return split_ignore(self.file_names.get(path, []))

    def next_untagged(self):
        n = len(self.files)
        for step in range(1, n + 1):
            k = (self.i + step) % n
            p = self.files[k]
            if self.states.get(p, "untagged") == "untagged":
                self.i = k
                self.show()
                return
        self.status.config(text="No untagged photos left.")

    def persist_crops(self):
        if self.folder:
            save_crops(self.folder, self.crop_boxes)

    def crop_release(self, _event=None):
        if self.crop_mode:
            self.persist_crops()

    def show(self):
        path = self.files[self.i]
        self.crop_mode = False
        self._crop_drag_anchor = None
        self.crop_button.config(text="16:9 Crop")
        self.preview.config(cursor="crosshair")
        existing, self.ignored = self.effective(path)
        self.ignored_var.set(self.ignored)
        self.states[path] = ("ignored" if self.ignored
                             else "tagged" if existing else "untagged")
        self.update_info()
        if HAVE_PIL:
            try:
                img = Image.open(path)
                img = ImageOps.exif_transpose(img).convert("RGB")
                self.original_img = img
                self.reset_zoom()
            except Exception as e:  # noqa
                self.original_img = None
                self.preview.delete("all")
                self.preview.create_text(
                    self.W / 2, self.H / 2,
                    text=f"Can't show photo: {e}", fill="white",
                    width=self.W - 30)
        else:
            self.original_img = None
            self.preview.delete("all")
            self.preview.create_text(
                self.W / 2, self.H / 2,
                text="Photo preview needs Pillow (pip install pillow)",
                fill="white", width=self.W - 30)
        self.var.set(", ".join(existing))
        self.entry.focus_set()
        self.entry.icursor("end")
        if self.ignored:
            self.status.config(text="Ignored: Step 2 will leave this photo alone. "
                               "Untick Ignored, or pick a name or Team, to use it.")
        else:
            self.status.config(text="Already tagged. Edit or press Enter to keep."
                               if existing else "")

    # ---- zoomable photo preview and 16:9 crop selection
    def current_path(self):
        return self.files[self.i] if self.files and 0 <= self.i < len(self.files) else None

    def crop_rect(self, create=False):
        """Current 16:9 crop rectangle in oriented image pixels, or None if this
        photo has no crop. A default centered box is made only when create=True
        (when you click 16:9 Crop), so untouched photos are never cropped."""
        if self.original_img is None:
            return None
        path = self.current_path()
        if path and path in self.crop_boxes:
            return self.crop_boxes[path]
        if not create:
            return None
        iw, ih = self.original_img.size
        # Largest 16:9 rectangle that fits the photo.
        if iw / ih > 16 / 9:
            ch, cw = ih, ih * 16 / 9
        else:
            cw, ch = iw, iw * 9 / 16
        left, top = (iw - cw) / 2, (ih - ch) / 2
        rect = (left, top, left + cw, top + ch)
        if path:
            self.crop_boxes[path] = rect
        return rect

    def toggle_crop_mode(self):
        if self.original_img is None:
            return
        was_crop_mode = self.crop_mode
        self.crop_mode = not self.crop_mode
        self._drag_anchor = None
        self._crop_drag_anchor = None
        self.crop_button.config(text="Done Cropping" if self.crop_mode else "16:9 Crop")
        self.preview.config(cursor="fleur" if self.crop_mode else "crosshair")
        if self.crop_mode:
            self.crop_rect(create=True)  # centered starting box for this photo
        elif was_crop_mode:
            # Once Done Cropping is clicked, fit the selected 16:9 result in
            # the preview instead of continuing to show the uncropped portrait.
            self.persist_crops()
            self.reset_zoom()
            return
        self.render_preview()

    def clear_crop(self):
        path = self.current_path()
        if path:
            self.crop_boxes.pop(path, None)
            self.persist_crops()
        self.crop_mode = False
        self._crop_drag_anchor = None
        self.crop_button.config(text="16:9 Crop")
        self.preview.config(cursor="crosshair")
        self.reset_zoom()

    CROP_ASPECT = 16 / 9
    HANDLE_PX = 6    # half-size of the square corner handles
    HIT_PX = 14      # how close the pointer must be to grab a corner

    def crop_screen_rect(self, rect):
        l, t, r, b = rect
        z = self.zoom
        return (self.preview_x + l * z, self.preview_y + t * z,
                self.preview_x + r * z, self.preview_y + b * z)

    def crop_handle_at(self, sx, sy, rect):
        """Which corner ("nw", "ne", "sw", "se") is under the pointer, if any."""
        x1, y1, x2, y2 = self.crop_screen_rect(rect)
        corners = {"nw": (x1, y1), "ne": (x2, y1), "sw": (x1, y2), "se": (x2, y2)}
        best, best_d = None, self.HIT_PX
        for name, (cx, cy) in corners.items():
            d = max(abs(sx - cx), abs(sy - cy))
            if d <= best_d:
                best, best_d = name, d
        return best

    def draw_crop_overlay(self):
        """Dim the excluded area, show thirds guide lines and corner handles."""
        rect = self.crop_rect()
        if rect is None:
            return
        l, t, r, b = rect
        x1, y1, x2, y2 = self.crop_screen_rect(rect)
        iw, ih = self.original_img.size
        ix1, iy1 = self.preview_x, self.preview_y
        ix2, iy2 = ix1 + iw * self.zoom, iy1 + ih * self.zoom
        # Tk stipple keeps the photo visible underneath the shaded portions.
        shade = dict(fill="#000000", stipple="gray50", outline="")
        self.preview.create_rectangle(ix1, iy1, ix2, y1, **shade)
        self.preview.create_rectangle(ix1, y2, ix2, iy2, **shade)
        self.preview.create_rectangle(ix1, y1, x1, y2, **shade)
        self.preview.create_rectangle(x2, y1, ix2, y2, **shade)
        self.preview.create_rectangle(x1, y1, x2, y2, outline="white", width=2,
                                      dash=(7, 3))
        # Faint rule-of-thirds guide lines; they follow the selection as it changes.
        for k in (1, 2):
            gx = x1 + (x2 - x1) * k / 3
            gy = y1 + (y2 - y1) * k / 3
            self.preview.create_line(gx, y1, gx, y2, fill="#dcdcdc", dash=(2, 5))
            self.preview.create_line(x1, gy, x2, gy, fill="#dcdcdc", dash=(2, 5))
        # Corner handles: drag one to resize (the shape stays 16:9).
        h = self.HANDLE_PX
        for cx, cy in ((x1, y1), (x2, y1), (x1, y2), (x2, y2)):
            self.preview.create_rectangle(cx - h, cy - h, cx + h, cy + h,
                                          fill="white", outline="#333333")
        # Size readout; orange when the crop is smaller than 1920 wide and so
        # will be enlarged (a little softer) when exported.
        w_px, h_px = int(round(r - l)), int(round(b - t))
        small = w_px < 1920
        self.preview.create_text(
            x1 + 16, y1 + 16, anchor="nw",
            fill="#ffb347" if small else "white", font=("TkDefaultFont", 10, "bold"),
            text=f"16:9 CROP  {w_px} x {h_px}" + ("  (will be enlarged)" if small else ""))

    def resized_crop(self, corner, rect, px, py, iw, ih):
        """New 16:9 rectangle when a corner is dragged to image point (px, py).
        The opposite corner stays put and the shape never leaves the photo."""
        l, t, r, b = rect
        fx, fy = {"se": (l, t), "nw": (r, b), "ne": (l, b), "sw": (r, t)}[corner]
        right = corner in ("se", "ne")
        down = corner in ("se", "sw")
        max_w = min((iw - fx) if right else fx,
                    ((ih - fy) if down else fy) * self.CROP_ASPECT)
        min_w = min(max_w, 200.0)
        dx = (px - fx) if right else (fx - px)
        dy = (py - fy) if down else (fy - py)
        w = max(max(dx, 0.0), max(dy, 0.0) * self.CROP_ASPECT)
        w = min(max(w, min_w), max_w)
        h = w / self.CROP_ASPECT
        x1, x2 = (fx, fx + w) if right else (fx - w, fx)
        y1, y2 = (fy, fy + h) if down else (fy - h, fy)
        return (x1, y1, x2, y2)

    def crop_press(self, event):
        rect = self.crop_rect()
        if rect is None:
            return
        l, t, r, b = rect
        px, py = (event.x - self.preview_x) / self.zoom, (event.y - self.preview_y) / self.zoom
        handle = self.crop_handle_at(event.x, event.y, rect)
        if handle:
            self._crop_drag_anchor = (handle, px, py, rect)
        elif l <= px <= r and t <= py <= b:
            self._crop_drag_anchor = ("move", px, py, rect)
        else:
            self._crop_drag_anchor = None

    def crop_drag(self, event):
        if not self._crop_drag_anchor:
            return
        mode, start_x, start_y, rect = self._crop_drag_anchor
        px, py = (event.x - self.preview_x) / self.zoom, (event.y - self.preview_y) / self.zoom
        l, t, r, b = rect
        iw, ih = self.original_img.size
        if mode == "move":
            dx, dy = px - start_x, py - start_y
            width, height = r - l, b - t
            nl = min(max(0, l + dx), iw - width)
            nt = min(max(0, t + dy), ih - height)
            new = (nl, nt, nl + width, nt + height)
        else:
            new = self.resized_crop(mode, rect, px, py, iw, ih)
        path = self.current_path()
        if path:
            self.crop_boxes[path] = new
        self.render_preview()

    def crop_hover(self, event):
        """Show a resize cursor over the corners and a move cursor elsewhere."""
        if not self.crop_mode or self.original_img is None:
            return
        cursor = "fleur"
        rect = self.crop_rect()
        if rect:
            handle = self.crop_handle_at(event.x, event.y, rect)
            if handle:
                cursor = "size_nw_se" if handle in ("nw", "se") else "size_ne_sw"
        try:
            if str(self.preview.cget("cursor")) != cursor:
                self.preview.config(cursor=cursor)
        except tk.TclError:
            self.preview.config(cursor="fleur")

    def display_size(self):
        """Size of what the preview shows: the crop (when set) or the full photo."""
        rect = None if self.crop_mode else self.crop_rect()
        if rect:
            return rect[2] - rect[0], rect[3] - rect[1]
        return self.original_img.width, self.original_img.height

    def reset_zoom(self, event=None):
        """Fit what's being shown in the preview window."""
        if self.original_img is None:
            return
        w, h = self.display_size()
        self.fitted = True
        self.zoom = min(self.W / w, self.H / h)
        self.preview_x = (self.W - w * self.zoom) / 2
        self.preview_y = (self.H - h * self.zoom) / 2
        self.render_preview()

    def render_preview(self):
        if self.original_img is None:
            return
        # Crop mode shows the whole photo with a dimmed overlay. Otherwise show
        # the crop, if there is one.
        src = self.original_img
        if not self.crop_mode:
            rect = self.crop_rect()
            if rect:
                l, t, r, b = (int(round(v)) for v in rect)
                src = src.crop((l, t, r, b))
        z = self.zoom
        if getattr(self, "zoom_label", None) is not None:
            self.zoom_label.config(text=f"{round(z * 100)}%")
        self.preview.delete("all")
        # Only resize the part that's actually on screen. (Resizing the whole
        # photo at 8x zoom would need gigabytes of memory.)
        vx1 = max(0.0, -self.preview_x / z)
        vy1 = max(0.0, -self.preview_y / z)
        vx2 = min(float(src.width), (self.W - self.preview_x) / z)
        vy2 = min(float(src.height), (self.H - self.preview_y) / z)
        if vx2 > vx1 and vy2 > vy1:
            box = (int(vx1), int(vy1), int(math.ceil(vx2)), int(math.ceil(vy2)))
            piece = src.crop(box)
            resampling = getattr(Image, "Resampling", Image)
            method = resampling.BILINEAR if z > 1 else resampling.LANCZOS
            piece = piece.resize((max(1, int(round(piece.width * z))),
                                  max(1, int(round(piece.height * z)))), method)
            self.preview_photo = ImageTk.PhotoImage(piece)
            self.preview.create_image(self.preview_x + box[0] * z,
                                      self.preview_y + box[1] * z,
                                      image=self.preview_photo, anchor="nw")
        if self.crop_mode:
            self.draw_crop_overlay()

    def zoom_at(self, x, y, factor):
        """Zoom around the pointer (or the center when using the buttons)."""
        if self.original_img is None:
            return
        new_zoom = max(0.05, min(8.0, self.zoom * factor))
        if abs(new_zoom - self.zoom) < 0.0001:
            return
        image_x = (x - self.preview_x) / self.zoom
        image_y = (y - self.preview_y) / self.zoom
        self.fitted = False
        self.zoom = new_zoom
        self.preview_x = x - image_x * self.zoom
        self.preview_y = y - image_y * self.zoom
        self.render_preview()

    def on_preview_wheel(self, event):
        if event.delta == 0:
            return
        if sys.platform == "darwin":
            if self.pinch_ok:  # pinch zooms, so scrolling pans
                self.pan_by(0, event.delta * 8)
                return "break"
            n = max(-10, min(10, event.delta))  # bigger swipes zoom faster
            factor = 1.05 ** n
        else:
            factor = 1.2 if event.delta > 0 else 1 / 1.2
        self.zoom_at(self.preview.canvasx(event.x),
                     self.preview.canvasy(event.y), factor)
        return "break"

    def on_preview_hscroll(self, event):
        if self.pinch_ok and event.delta:
            self.pan_by(event.delta * 8, 0)
            return "break"

    def on_touchpad_scroll(self, event):
        """Newer Tk (8.7 / 9.0, e.g. Homebrew Python) sends trackpad two-finger
        scrolling as <TouchpadScroll>, not <MouseWheel>."""
        try:
            res = self.preview.tk.call("tk::PreciseScrollDeltas", event.delta)
            dx, dy = (float(v) for v in self.preview.tk.splitlist(res))
        except Exception:  # noqa
            return
        if self.pinch_ok:
            self.pan_by(dx, dy)
        elif dy:
            factor = 1.01 ** max(-40.0, min(40.0, dy))
            self.zoom_at(self.preview.canvasx(event.x),
                         self.preview.canvasy(event.y), factor)
        return "break"

    def pan_by(self, dx, dy):
        if self.original_img is None or self.crop_mode and self._crop_drag_anchor:
            return
        self.fitted = False
        self.preview_x += dx
        self.preview_y += dy
        self.render_preview()

    # ---- pinch to zoom (Mac trackpad)
    def setup_pinch(self):
        """Tk can't see pinch gestures, so listen for them through macOS itself.
        Needs: pip install pyobjc-framework-Cocoa. Without it, scrolling zooms.
        To switch pinch off, add  "pinch": false  to ~/.photo_tagger.json"""
        self._pinch_accum = 0.0
        if sys.platform != "darwin" or self.cfg.get("pinch") is False:
            return
        try:
            from AppKit import NSEvent
        except Exception:  # noqa
            return

        def handler(event):
            # Runs inside macOS's own event handling, so it must NOT touch Tk.
            # It only adds up the pinch amount; a Tk timer applies it below.
            try:
                self._pinch_accum += float(event.magnification())
            except Exception:  # noqa
                pass
            return event

        try:
            self._pinch_handler = handler  # keep a reference alive
            self._pinch_monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                1 << 30, handler)  # 30 = NSEventTypeMagnify
        except Exception:  # noqa
            self._pinch_monitor = None
        self.pinch_ok = self._pinch_monitor is not None
        if self.pinch_ok:
            self.after(30, self.pinch_poll)

    def pinch_poll(self):
        try:
            amount, self._pinch_accum = self._pinch_accum, 0.0
            if amount:
                self.on_pinch(amount)
            self.after(30, self.pinch_poll)
        except tk.TclError:
            pass  # window closed

    def on_pinch(self, magnification):
        if self.original_img is None or not self.preview.winfo_ismapped():
            return
        x = self.preview.winfo_pointerx() - self.preview.winfo_rootx()
        y = self.preview.winfo_pointery() - self.preview.winfo_rooty()
        if not (0 <= x <= self.W and 0 <= y <= self.H):
            return
        factor = max(0.5, min(2.0, 1.0 + magnification * 1.5))
        self.zoom_at(x, y, factor)

    def zoom_keys(self, factor):
        if self.original_img is not None:
            self.zoom_at(self.W / 2, self.H / 2, factor)

    def start_pan(self, event):
        if self.original_img is not None:
            if self.crop_mode:
                self.crop_press(event)
                self._drag_anchor = None
            else:
                self._drag_anchor = (event.x, event.y,
                                     self.preview_x, self.preview_y)

    def pan_preview(self, event):
        if self.crop_mode:
            self.crop_drag(event)
            return
        if self._drag_anchor is None:
            return
        start_x, start_y, image_x, image_y = self._drag_anchor
        self.fitted = False
        self.preview_x = image_x + event.x - start_x
        self.preview_y = image_y + event.y - start_y
        self.render_preview()

    # ---- name buttons
    def on_wheel(self, e):
        step = -e.delta if sys.platform == "darwin" else -e.delta // 120
        self.canvas.yview_scroll(int(step), "units")

    def build_buttons(self):
        for w in self.btn_frame.winfo_children():
            w.destroy()
        self.buttons = {}
        # "Team" is always the first button, whether or not there's a roster.
        self.team_btn = ttk.Checkbutton(self.btn_frame, text=TEAM_TAG,
                                        variable=self.team_var, style="Toolbutton",
                                        width=20, command=self.toggle_team)
        for player in self.roster:
            name = player["name"]
            v = tk.BooleanVar(value=False)
            b = ttk.Checkbutton(self.btn_frame, text=player_label(player), variable=v,
                                style="Toolbutton", width=20,
                                command=lambda n=name: self.toggle(n))
            self.buttons[name] = (b, v)
        self.layout_buttons([p["name"] for p in self.roster])
        self.sync()

    def layout_buttons(self, show, reset_scroll=True):
        self._shown = list(show)
        for b, _ in self.buttons.values():
            b.grid_forget()
        if self.team_btn is not None:
            self.team_btn.grid_forget()
        cols = max(1, self.cols)
        for k in range(40):
            self.btn_frame.columnconfigure(
                k, weight=1 if k < cols else 0,
                uniform="names" if k < cols else "")
        cells = ([self.team_btn] if self.team_btn is not None else []) + [
            self.buttons[n][0] for n in show if n in self.buttons]
        for idx, widget in enumerate(cells):
            widget.grid(row=idx // cols, column=idx % cols, padx=2, pady=2,
                        sticky="ew")
        if reset_scroll:
            self.canvas.yview_moveto(0)

    def sync(self):
        """Keep the buttons in step with what's typed in the box."""
        if self.syncing:
            return
        typed = {n.lower() for n in self.parse()}
        self.team_var.set(TEAM_TAG.lower() in typed)
        if not self.buttons:
            return
        for name, (_, v) in self.buttons.items():
            v.set(name.lower() in typed)
        # Narrow the buttons while a partial name is being typed
        t = self.token().lower()
        roster_names = [p["name"] for p in self.roster]
        exact = any(t == n.lower() for n in roster_names)
        if t and not exact:
            show = [n for n in roster_names if t in n.lower()]
        else:
            show = roster_names
        shown_now = [n for n, (b, _) in self.buttons.items() if b.winfo_manager()]
        if show != shown_now:
            self.layout_buttons(show)

    def toggle(self, name):
        names = [n for n in self.parse() if not is_team_name(n)]
        lower = [n.lower() for n in names]
        if name.lower() in lower:
            names = [n for n in names if n.lower() != name.lower()]
        else:
            names.append(name)
        self.syncing = True
        self.var.set(", ".join(names))
        self.syncing = False
        self.sync()
        self.entry.focus_set()
        self.entry.icursor("end")

    def toggle_team(self):
        """Team replaces any players; click it again to undo."""
        names = [] if any(is_team_name(n) for n in self.parse()) else [TEAM_TAG]
        self.syncing = True
        self.var.set(", ".join(names))
        self.syncing = False
        self.sync()
        self.entry.focus_set()
        self.entry.icursor("end")

    def token(self):
        return self.var.get().rsplit(",", 1)[-1].strip()

    # ---- actions
    def parse(self):
        lookup = {p["name"].lower(): p["name"] for p in self.roster}
        names = []
        for part in re.split(r"[;,]", self.var.get()):
            part = part.strip()
            if part:
                part = TEAM_TAG if is_team_name(part) else lookup.get(part.lower(), part)
                if part not in names:
                    names.append(part)
        return names

    def save_next(self):
        """Write the selected names to this photo, then advance only on success."""
        if not self.files or self.saving:
            return

        names = self.parse()
        if not names:
            self.status.config(text="Choose a player or Team first, or press Skip (ignore).")
            return

        path = self.files[self.i]
        if not self.set_tag(path, names, False):
            self.status.config(text="Couldn't save: this folder doesn't allow a small "
                                    "tags file to be written in it.")
            return

        self.prev_names = names
        self.states[path] = "tagged"
        lower = {p["name"].lower() for p in self.roster}
        unknown = [n for n in names
                   if self.roster and n.lower() not in lower and not is_team_name(n)]
        was_ignored = self.ignored
        self.ignored = False
        self.ignored_var.set(False)
        self.update_info()
        self.advance("Saved." + (" No longer ignored." if was_ignored else "") +
                     (f" (not on roster: {', '.join(unknown)})" if unknown else ""))

    def advance(self, msg=""):
        if self.i < len(self.files) - 1:
            self.i += 1
            self.show()
            if msg:
                self.status.config(text=msg)
        else:
            self.status.config(text=(msg + " " if msg else "") +
                               "That was the last photo. Go to step 2.")

    # ---- ignore (Step 2 leaves these photos completely alone)
    def skip(self):
        """Mark this photo ignored and go to the next one."""
        if not self.files or self.saving:
            return
        path = self.files[self.i]
        names, _ = self.effective(path)
        if not self.set_tag(path, names, True):
            self.status.config(text="Couldn't save: this folder doesn't allow a small "
                                    "tags file to be written in it.")
            return
        self.states[path] = "ignored"
        self._drag_anchor = None
        self.advance("Skipped: marked ignored. Step 2 will leave it alone.")

    def toggle_ignored(self):
        """The Ignored checkbox: tick to ignore this photo, untick to use it."""
        path = self.current_path()
        if not path:
            return
        want = bool(self.ignored_var.get())
        names, _ = self.effective(path)
        if not self.set_tag(path, names, want):
            self.ignored_var.set(not want)
            self.status.config(text="Couldn't save: this folder doesn't allow a small "
                                    "tags file to be written in it.")
            return
        self.ignored = want
        self.states[path] = ("ignored" if want else "tagged" if names else "untagged")
        self.update_info()
        self.status.config(text="Ignored: Step 2 will leave this photo alone."
                           if want else "No longer ignored.")

    def back(self):
        if self.files and self.i > 0:
            self.i -= 1
            self.show()

    def same_as_prev(self):
        if self.prev_names:
            self.var.set(", ".join(self.prev_names))
            self.entry.focus_set()
            self.entry.icursor("end")


def build_rename_tab(parent, exiftool, folder_var, sport_var, team_var, cfg, tagger):
    """Step 2: caption, headline, and rename."""
    pad = {"padx": 10, "pady": 4}
    opp_var, date_var = tk.StringVar(), tk.StringVar()
    photographer_var = tk.StringVar(value=cfg.get("photographer", ""))
    mark_done_var = tk.BooleanVar(value=bool(cfg.get("mark_done", False)))

    ttk.Label(parent, text="Uses the player names saved in step 1. Photos marked "
              "Ignored are left alone. Tagged copies go into a 'Tagged' folder.",
              wraplength=780).pack(anchor="w", **pad)
    ttk.Label(parent, text="Your team or school name (e.g. FHU)"
              ).pack(anchor="w", **pad)
    ttk.Entry(parent, textvariable=team_var).pack(fill="x", **pad)
    ttk.Label(parent, text="Sport (pick one or type your own, e.g. "
              "Women's Tennis)").pack(anchor="w", **pad)
    ttk.Combobox(parent, textvariable=sport_var, values=SPORTS).pack(fill="x", **pad)
    ttk.Label(parent, text="Opponent (e.g. Cumberlands)").pack(anchor="w", **pad)
    ttk.Entry(parent, textvariable=opp_var).pack(fill="x", **pad)
    ttk.Label(parent, text="Date (e.g. October 3, 2026)").pack(anchor="w", **pad)
    ttk.Entry(parent, textvariable=date_var).pack(fill="x", **pad)
    ttk.Label(parent, text="Photographer (written to Copyright metadata)").pack(anchor="w", **pad)
    ttk.Entry(parent, textvariable=photographer_var).pack(fill="x", **pad)
    ttk.Checkbutton(parent, variable=mark_done_var,
                    text="When finished, mark these photos as ignored (so the next "
                         "game in this folder skips them)").pack(anchor="w", **pad)

    logbox = tk.Text(parent, height=14, state="disabled")
    run_btn = ttk.Button(parent, text="Tag and rename photos")

    def log(msg):
        def _w():
            logbox.config(state="normal")
            logbox.insert("end", msg + "\n")
            logbox.see("end")
            logbox.config(state="disabled")
        parent.after(0, _w)

    def finished():
        def _f():
            run_btn.config(state="normal")
            tagger.refresh_states()
        parent.after(0, _f)

    def go():
        folder = folder_var.get().strip()
        team = team_var.get().strip()
        sport, opp, date = (sport_var.get().strip(), opp_var.get().strip(),
                            date_var.get().strip())
        photographer = photographer_var.get().strip()
        cfg["photographer"] = photographer
        save_config(cfg)
        if not (folder and team and sport and opp and date):
            messagebox.showwarning(
                "Missing info",
                "Fill in the folder, team name, sport, opponent, and date.")
            return
        if not os.path.isdir(folder):
            messagebox.showwarning("Folder not found", folder)
            return
        mark_done = bool(mark_done_var.get())
        cfg["mark_done"] = mark_done
        save_config(cfg)
        roster = [normalize_player(p) for p in cfg.get("rosters", {}).get(sport, [])]
        player_numbers = {p["name"].casefold(): p["number"]
                          for p in roster if p["name"] and p["number"]}
        roster_names = {p["name"].casefold() for p in roster if p["name"]}
        crop_boxes = dict(tagger.crop_boxes)
        run_btn.config(state="disabled")
        logbox.config(state="normal")
        logbox.delete("1.0", "end")
        logbox.config(state="disabled")
        log("Checking photos...")

        def check():
            try:
                stats = scan_folder(exiftool, folder, team, sport, opp, date,
                                    roster_names, crop_boxes, player_numbers)
            except Exception as e:  # noqa
                log(f"Couldn't check the folder: {e}")
                finished()
                return
            parent.after(0, lambda: confirm(stats))

        def confirm(stats):
            todo = stats["tagged"] + stats["team"] + stats["untagged"]
            if todo == 0:
                messagebox.showinfo(
                    "Nothing to do",
                    f"All {stats['total']} photos are ignored or there are no "
                    "photos in the folder.")
                log("Nothing to do.")
                finished()
                return
            lines = [f"{stats['total']} photos in this folder:",
                     f"   {stats['tagged']} will be tagged and renamed"]
            if stats["team"]:
                lines.append(f"   {stats['team']} are team photos "
                             "(generic caption and file name)")
            if stats["untagged"]:
                lines.append(f"   {stats['untagged']} have no tag at all "
                             "(they also get the generic caption)")
            if stats["ignored"]:
                lines.append(f"   {stats['ignored']} are ignored and left alone")
            if stats["crops"]:
                lines.append(f"   {stats['crops']} will be cropped to 16:9 (1920x1080)")
            if stats["unknown"]:
                shown = ", ".join(stats["unknown"][:8])
                more = len(stats["unknown"]) - 8
                lines += ["", f"Not on the {sport} roster (typos?): {shown}"
                              + (f" and {more} more" if more > 0 else "")]
            if stats["sample"]:
                orig, newname, headline, caption = stats["sample"]
                lines += ["", f"Example, first photo ({orig}):",
                          f"   File: {newname}", f"   Caption: {caption}"]
            if mark_done:
                lines += ["", "Afterwards, the original photos will be marked as "
                              "ignored."]
            lines += ["", "Go ahead?"]
            if not messagebox.askyesno("Ready to tag?", "\n".join(lines)):
                log("Cancelled. Nothing was changed.")
                finished()
                return
            threading.Thread(
                target=process,
                args=(exiftool, folder, team, sport, opp, date, photographer,
                      crop_boxes, player_numbers, mark_done, log, finished),
                daemon=True).start()

        threading.Thread(target=check, daemon=True).start()

    run_btn.config(command=go)
    run_btn.pack(pady=8)
    logbox.pack(fill="both", expand=True, **pad)


def main():
    exiftool = find_exiftool()
    root = tk.Tk()
    root.title("Photo Tagger")
    root.geometry("900x900")
    root.minsize(700, 620)

    if not exiftool:
        messagebox.showerror(
            "ExifTool not found",
            "Install ExifTool from exiftool.org.\n\n"
            "Mac: install the .pkg (or 'brew install exiftool').\n"
            "Windows: rename exiftool(-k).exe to exiftool.exe and put it "
            "(with its exiftool_files folder) next to this script.")
        root.destroy()
        return

    cfg = load_config()
    folder_var = tk.StringVar(value=cfg.get("folder", ""))
    sport_var = tk.StringVar(value=cfg.get("sport", ""))
    team_var = tk.StringVar(value=cfg.get("team", ""))

    def remember_sport(*_):
        cfg["sport"] = sport_var.get().strip()
        save_config(cfg)

    top = ttk.Frame(root)
    top.pack(fill="x", padx=10, pady=(10, 4))
    ttk.Label(top, text="Photo folder").pack(side="left")
    ttk.Entry(top, textvariable=folder_var).pack(side="left", fill="x",
                                                 expand=True, padx=6)

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=6, pady=6)
    tab1, tab2 = ttk.Frame(nb), ttk.Frame(nb)
    nb.add(tab1, text="1. Tag players")
    nb.add(tab2, text="2. Caption and rename")

    tagger = TaggerTab(tab1, exiftool, cfg, sport_var)
    tagger.pack(fill="both", expand=True)
    build_rename_tab(tab2, exiftool, folder_var, sport_var, team_var, cfg, tagger)
    nb.bind("<<NotebookTabChanged>>",
            lambda e: tagger.refresh_states() if nb.index("current") == 0 else None)
    sport_var.trace_add("write", remember_sport)

    def remember_team(*_):
        cfg["team"] = team_var.get().strip()
        save_config(cfg)

    team_var.trace_add("write", remember_team)

    def pick():
        d = filedialog.askdirectory(title="Folder of photos")
        if d:
            folder_var.set(d)
            cfg["folder"] = d
            save_config(cfg)
            tagger.load(d)

    ttk.Button(top, text="Browse...", command=pick).pack(side="left")
    ttk.Button(top, text="Check for updates",
               command=lambda: check_for_updates(root, cfg, manual=True)
               ).pack(side="left", padx=(6, 0))

    start = folder_var.get()
    if start and os.path.isdir(start):
        root.after(200, lambda: tagger.load(start))
    root.after(3000, lambda: check_for_updates(root, cfg))  # quiet check at launch
    root.mainloop()


if __name__ == "__main__":
    main()
