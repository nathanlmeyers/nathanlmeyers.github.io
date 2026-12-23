#!/usr/bin/env python3
"""Refresh _data/lastfm.json from the Last.fm API.

Usage: update_lastfm.py [--sections all|recent|overall]

  overall  top artists of all time
  recent   top artists and top tracks of the last 3 months

Sections that are not requested are kept as they are, unless they are missing
from the data file, in which case they are fetched too.

Environment:
  LASTFM_API_KEY   required
  LASTFM_USER      Last.fm username (default: natedogg7768)
  YOUTUBE_API_KEY  optional. With it, tracks link straight to a video;
                   without it, they link to a YouTube search for the track.

Each track with a video link is also checked (no key needed) for whether that
video can be embedded; the site embeds the highest-ranked track that can.
"""

import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

DATA_FILE = os.path.join(os.path.dirname(__file__), "..", "_data", "lastfm.json")
LASTFM_API = "https://ws.audioscrobbler.com/2.0/"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_OEMBED = "https://www.youtube.com/oembed"
USER_AGENT = "lastfm-site-updater/1.0"
LIMIT = 10

SECTIONS = {
    "overall": ["top_artists_overall"],
    "recent": ["top_artists_3month", "top_tracks_3month"],
}


def get_json(url, params):
    request = urllib.request.Request(
        url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Both APIs describe the failure in a JSON body; never echo the URL (it holds the key).
        body = error.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {error.code} from {url}: {body}") from None


def lastfm(method, **params):
    data = get_json(
        LASTFM_API,
        {
            "method": method,
            "user": os.environ.get("LASTFM_USER", "natedogg7768"),
            "api_key": os.environ["LASTFM_API_KEY"],
            "format": "json",
            "limit": LIMIT,
            **params,
        },
    )
    if "error" in data:
        raise RuntimeError(f"Last.fm error {data['error']}: {data.get('message')}")
    return data


def lastfm_url(url):
    return url if url.startswith("https://www.last.fm/") else ""


def top_artists(period):
    artists = lastfm("user.gettopartists", period=period)["topartists"]["artist"]
    return [
        {"name": a["name"], "url": lastfm_url(a["url"]), "playcount": int(a["playcount"])}
        for a in artists
    ]


def youtube_link(artist, track, cache):
    """Return (url, is_direct_video_link)."""
    key = (artist.lower(), track.lower())
    if key in cache:
        return cache[key], True
    query = f"{artist} {track}"
    api_key = os.environ.get("YOUTUBE_API_KEY")
    if api_key:
        try:
            result = get_json(
                YOUTUBE_API,
                {"part": "id", "type": "video", "maxResults": 1, "q": query, "key": api_key},
            )
            video_id = result["items"][0]["id"]["videoId"]
            return "https://www.youtube.com/watch?v=" + urllib.parse.quote(video_id), True
        except (RuntimeError, OSError, LookupError, ValueError) as error:
            print(f"warning: no YouTube video for {query!r} ({error}); linking to search", file=sys.stderr)
    return "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query}), False


def youtube_embed_id(url):
    """The id of a video the site can embed for a track, or "" if there is none.

    oEmbed answers only for videos that exist and whose owner allows embedding. It
    also names the channel: "<artist> - Topic" channels hold YouTube's generated
    audio-only uploads (a still of the album cover), which are not music videos.
    """
    try:
        info = get_json(YOUTUBE_OEMBED, {"url": url, "format": "json"})
    except (RuntimeError, OSError, ValueError) as error:
        print(f"warning: {url} cannot be embedded ({error})", file=sys.stderr)
        return ""
    if info.get("author_name", "").endswith(" - Topic"):
        return ""
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("v", [""])[0]


def top_tracks(period, previous):
    # Reuse video links found on earlier runs so each track costs one YouTube search, ever.
    cache = {
        (t["artist"].lower(), t["name"].lower()): t["youtube"]
        for t in previous
        if t.get("youtube_direct")
    }
    tracks = []
    for t in lastfm("user.gettoptracks", period=period)["toptracks"]["track"]:
        artist = t["artist"]["name"]
        url, direct = youtube_link(artist, t["name"], cache)
        tracks.append(
            {
                "name": t["name"],
                "artist": artist,
                "url": lastfm_url(t["url"]),
                "playcount": int(t["playcount"]),
                "youtube": url,
                "youtube_direct": direct,
                # Checked on every run: videos get taken down or locked.
                "youtube_embed_id": youtube_embed_id(url) if direct else "",
            }
        )
    return tracks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sections", choices=["all", *SECTIONS], default="all")
    args = parser.parse_args()

    if not os.environ.get("LASTFM_API_KEY"):
        sys.exit("LASTFM_API_KEY is not set")

    try:
        with open(DATA_FILE) as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}

    wanted = set()
    for section, keys in SECTIONS.items():
        if args.sections in ("all", section) or any(k not in data for k in keys):
            wanted.update(keys)

    today = datetime.date.today().isoformat()
    fetchers = {
        "top_artists_overall": lambda: top_artists("overall"),
        "top_artists_3month": lambda: top_artists("3month"),
        "top_tracks_3month": lambda: top_tracks(
            "3month", data.get("top_tracks_3month", {}).get("items", [])
        ),
    }
    for key in fetchers:
        if key in wanted:
            data[key] = {"updated": today, "items": fetchers[key]()}
            print(f"{key}: {len(data[key]['items'])} items")

    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
