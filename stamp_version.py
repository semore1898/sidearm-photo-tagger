"""Writes the release number into photo_tagger.py just before a build, so the
finished app knows which version it is (used by the "Check for updates" feature).
Runs only for tag builds, such as v1.2.0; test builds keep the "dev" label."""
import os
import pathlib
import re

ref = os.environ.get("GITHUB_REF", "")
tag = os.environ.get("GITHUB_REF_NAME", "")
if ref.startswith("refs/tags/") and tag:
    path = pathlib.Path("photo_tagger.py")
    text = path.read_text(encoding="utf-8")
    version = tag.lstrip("v")
    new, count = re.subn(r'^APP_VERSION = .*$', f'APP_VERSION = "{version}"',
                         text, count=1, flags=re.M)
    if count != 1:
        raise SystemExit("Couldn't find the APP_VERSION line in photo_tagger.py")
    path.write_text(new, encoding="utf-8")
    print(f"Stamped version {version}")
else:
    print("Not a tag build; leaving the version as is.")
