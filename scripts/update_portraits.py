#!/usr/bin/env python3
"""Draw a pixel portrait of the number-one artist on each list in _data/lastfm.json.

Usage: update_portraits.py [--refresh]
       update_portraits.py --artist NAME --image URL_OR_FILE
       update_portraits.py --logos

Each portrait is a 64x64 grid in five tones, written to _data/portraits.json as
SVG path data; the site colours the tones from its own palette. Portraits are
made once: a run only draws a number one that has none yet (or every one with
--refresh) and drops artists who are no longer number one.

The photo comes from Deezer (the artist's own picture) or Wikidata (the image
on the artist's entry, from Wikimedia Commons). Whichever shows a face more
clearly is used, cropped to the head; with no face in either, the middle of the
first photo found. Neither source needs a key.

--artist with --image draws one portrait from a photo you choose, for when the
automatic one is wrong. A portrait set this way survives --refresh.

--logos draws the logo of each team on the dashboard the same way, on a 48x48
grid, into _data/logos.json. The logos come from ESPN, like the records. They
do not change with the lists, so this is run by hand.

Needs Pillow, numpy and OpenCV (scripts/requirements.txt).
"""

import argparse
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import cv2
import numpy as np
from PIL import Image, ImageOps

from update_dashboard import ESPN_TEAM_API, TEAMS

HERE = os.path.dirname(__file__)
LISTS_FILE = os.path.join(HERE, "..", "_data", "lastfm.json")
DATA_FILE = os.path.join(HERE, "..", "_data", "portraits.json")
LOGOS_FILE = os.path.join(HERE, "..", "_data", "logos.json")
# YuNet, from github.com/opencv/opencv_zoo (MIT licence).
FACE_MODEL = os.path.join(HERE, "face_detection_yunet_2023mar.onnx")
DEEZER_API = "https://api.deezer.com/search/artist"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/wiki/"
USER_AGENT = "lastfm-site-updater/1.0"

GRID = 64  # cells per side of a portrait
LOGO_GRID = 48  # and of a logo, which is shown smaller
TONES = 5  # darkest to lightest
CLEAR = -1  # a cell the image leaves see-through
HEAD = 2.0  # crop side, in face widths
# A Wikidata entry counts as the artist only if its description says so.
MUSICAL = re.compile(
    r"\b(musician|singer|rapper|band|duo|trio|group|dj|producer|songwriter)\b", re.I
)


def fetch(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            # Wikimedia throttles bursts and says how long to wait.
            if error.code != 429 or attempt == 3:
                raise
            time.sleep(min(int(error.headers.get("Retry-After") or 10), 60))


def deezer_photo(name):
    """(image url, page to credit) for the artist's Deezer picture, or None."""
    hits = json.loads(fetch(DEEZER_API, {"q": name, "limit": 5})).get("data", [])
    for hit in hits:
        picture = hit.get("picture_xl", "")
        # Artists without a picture get a placeholder, served from an empty id.
        if hit.get("name", "").lower() == name.lower() and "/artist//" not in picture:
            return picture, hit.get("link", "")
    return None


def wikidata_photo(name):
    """(image url, page to credit) for the image on the artist's Wikidata entry, or None."""
    found = json.loads(
        fetch(
            WIKIDATA_API,
            {"action": "wbsearchentities", "search": name, "language": "en", "format": "json", "limit": 5},
        )
    )
    if "error" in found:
        raise LookupError(found["error"].get("info", "Wikidata error"))
    for hit in found.get("search", []):
        if not MUSICAL.search(hit.get("description") or ""):
            continue
        claims = json.loads(
            fetch(WIKIDATA_API, {"action": "wbgetclaims", "entity": hit["id"], "property": "P18", "format": "json"})
        )
        images = claims.get("claims", {}).get("P18", [])
        if not images:
            return None
        title = urllib.parse.quote(images[0]["mainsnak"]["datavalue"]["value"].replace(" ", "_"))
        return COMMONS + "Special:FilePath/" + title + "?width=800", COMMONS + "File:" + title
    return None


def open_image(source):
    data = fetch(source) if source.startswith("https://") else open(source, "rb").read()
    return Image.open(io.BytesIO(data))


def open_photo(source):
    return open_image(source).convert("RGB")


def find_face(photo):
    """The largest face as (confidence, x, y, width, height) in pixels, or None."""
    small = photo.copy()
    small.thumbnail((640, 640))
    scale = photo.width / small.width
    pixels = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
    detector = cv2.FaceDetectorYN.create(FACE_MODEL, "", (small.width, small.height), 0.6, 0.3, 50)
    faces = detector.detect(pixels)[1]
    if faces is None:
        return None
    face = max(faces, key=lambda f: f[2] * f[3])
    return (float(face[14]), *(float(v) * scale for v in face[:4]))


def head_crop(photo, face):
    """A square around the face, or the top middle of the photo without one."""
    width, height = photo.size
    if face is None:
        side = min(width, height)
        left, top = (width - side) / 2, 0
    else:
        _, x, y, w, h = face
        side = min(max(w, h) * HEAD, width, height)
        # Centred a little above the middle of the face, to keep the hair in.
        left = min(max(x + w / 2 - side / 2, 0), width - side)
        top = min(max(y + h * 0.45 - side / 2, 0), height - side)
    return photo.crop((round(left), round(top), round(left + side), round(top + side)))


def pixelate(photo):
    """The photo as a GRID x GRID array of tones, 0 (darkest) to TONES - 1."""
    grey = ImageOps.autocontrast(photo.convert("L"), cutoff=1)
    cells = np.asarray(grey.resize((GRID, GRID), Image.LANCZOS), dtype=float)
    low, high = np.percentile(cells, [2, 98])
    steps = np.arange(1, TONES) / TONES
    # Halfway between even steps of brightness and an equal share of cells per
    # tone: a dark or pale photo still uses the whole range, without flattening.
    cuts = (low + (high - low) * steps + np.percentile(cells, 100 * steps)) / 2
    return np.digitize(cells, cuts)


def pixelate_logo(logo):
    """The logo as a LOGO_GRID x LOGO_GRID array of tones, CLEAR outside it."""
    logo = logo.convert("RGBA")
    logo = logo.crop(logo.getchannel("A").getbbox())
    side = max(logo.size)
    square = Image.new("RGBA", (side, side))
    square.paste(logo, ((side - logo.width) // 2, (side - logo.height) // 2))
    alpha = np.asarray(square.getchannel("A"), dtype=float) / 255
    grey = np.asarray(square.convert("RGB").convert("L"), dtype=float)

    def shrink(values):
        cells = Image.fromarray(values.astype(np.float32)).resize((LOGO_GRID, LOGO_GRID), Image.BOX)
        return np.asarray(cells, dtype=float)

    # Averaged by how solid each pixel is, so a clear one adds no colour.
    cover = shrink(alpha)
    cells = shrink(grey * alpha) / np.maximum(cover, 1e-6)
    # A logo is flat colours, so even steps of brightness: each colour keeps
    # its own tone whatever share of the logo it covers.
    tones = np.digitize(cells, 256 * np.arange(1, TONES) / TONES)
    tones[cover < 0.5] = CLEAR
    return tones


def svg_paths(tones):
    """(base, paths): the commonest tone, to paint the whole square with, and a
    path per tone of one-cell-high strokes for the rest (empty for the base).
    With CLEAR cells there is no base (None) and every tone gets its strokes."""
    if (tones == CLEAR).any():
        base = None
    else:
        base = int(np.bincount(tones.ravel(), minlength=TONES).argmax())
    paths = [""] * TONES
    for y, row in enumerate(tones):
        x = 0
        while x < len(row):
            end = x
            while end < len(row) and row[end] == row[x]:
                end += 1
            if row[x] not in (base, CLEAR):
                paths[row[x]] += f"M{x} {y}h{end - x}"
            x = end
    return base, paths


def entry(tones, credit):
    base, paths = svg_paths(tones)
    return {"source": credit, "size": len(tones), "base": base, "paths": paths}


def draw(photo, credit):
    return entry(pixelate(photo), credit)


def team_logo(sport, team):
    """The logo of a team as ESPN's team page shows it."""
    data = json.loads(fetch(ESPN_TEAM_API.format(sport=sport, team=team)))["team"]
    logos = data["logos"]
    logo = next((item for item in logos if "default" in item.get("rel", [])), logos[0])
    return entry(pixelate_logo(open_image(logo["href"])), logo["href"])


def portrait(name):
    """The portrait for an artist, or None if no source has a photo."""
    best = None
    for find in (deezer_photo, wikidata_photo):
        try:
            found = find(name)
            if not found:
                continue
            photo = open_photo(found[0])
        except (OSError, ValueError, LookupError) as error:
            print(f"warning: {find.__name__} failed for {name!r} ({error})", file=sys.stderr)
            continue
        face = find_face(photo)
        confidence = face[0] if face else 0
        if best is None or confidence > best[0]:
            best = (confidence, head_crop(photo, face), found[1])
    return draw(best[1], best[2]) if best else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="redraw every automatic portrait")
    parser.add_argument("--artist", help="draw only this artist, from --image")
    parser.add_argument("--image", help="photo to use for --artist: an https URL or a file")
    parser.add_argument("--logos", action="store_true", help="draw the team logos instead")
    args = parser.parse_args()
    if bool(args.artist) != bool(args.image):
        parser.error("--artist and --image go together")

    if args.logos:
        logos = {key: team_logo(sport, team) for key, (sport, team) in TEAMS.items()}
        write(LOGOS_FILE, logos)
        print("logos: " + ", ".join(sorted(logos)))
        return

    try:
        with open(DATA_FILE) as f:
            portraits = json.load(f)
    except FileNotFoundError:
        portraits = {}

    if args.artist:
        photo = open_photo(args.image)
        credit = args.image if args.image.startswith("https://") else ""
        portraits[args.artist] = {**draw(head_crop(photo, find_face(photo)), credit), "manual": True}
        print(f"{args.artist}: drawn from {args.image}")
    else:
        with open(LISTS_FILE) as f:
            lists = json.load(f)
        # Only the number one on each list is shown with a portrait.
        names = {
            section["items"][0]["name"]
            for key, section in lists.items()
            if key.startswith("top_artists") and section["items"]
        }
        portraits = {name: kept for name, kept in portraits.items() if name in names}
        for name in sorted(names):
            if name in portraits and not (args.refresh and not portraits[name].get("manual")):
                continue
            drawn = portrait(name)
            if drawn:
                portraits[name] = drawn
            print(f"{name}: {drawn['source'] if drawn else 'no photo found'}")
            time.sleep(1)  # stay well inside the sources' rate limits

    write(DATA_FILE, portraits)


def write(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()
