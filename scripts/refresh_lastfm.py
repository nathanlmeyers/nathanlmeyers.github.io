"""Refresh the static top-five list from the public Last.fm embed (no API key)."""

import json
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlparse


SOURCE = (
    "https://lastfm-embed.vercel.app/api/top-artists"
    "?user=natedogg7768&lang=en&limit=5&period=overall"
    "&layout=vertical&usePlaceholderImage=false"
)
OUTPUT = Path(__file__).resolve().parents[1] / "_data" / "lastfm.json"


class ArtistParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.artists = []
        self.artist = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "li":
            self.artist = {}
        elif self.artist is not None:
            if "artist-name" in classes:
                self.field = "name"
            elif "artist-stats" in classes:
                self.field = "stats"
            elif tag == "a" and self.field == "name":
                self.artist["url"] = attrs.get("href", "")

    def handle_data(self, data):
        if self.artist is not None and self.field:
            self.artist[self.field] = self.artist.get(self.field, "") + data

    def handle_endtag(self, tag):
        if tag == "span":
            self.field = None
        elif tag == "li" and self.artist is not None:
            self.artists.append(self.artist)
            self.artist = None
            self.field = None


def parse_artists(html):
    parser = ArtistParser()
    parser.feed(html)
    if len(parser.artists) != 5:
        raise ValueError("Expected five artists; keeping the existing data")
    artists = []
    for artist in parser.artists:
        name = artist.get("name", "").strip()
        url = artist.get("url", "")
        parsed_url = urlparse(url)
        stats = re.fullmatch(r"([\d,]+) Scrobbles", artist.get("stats", "").strip())
        if (not name or not stats or parsed_url.scheme != "https"
                or parsed_url.netloc != "www.last.fm"
                or not parsed_url.path.startswith("/music/")):
            raise ValueError("Unexpected artist markup; keeping the existing data")
        artists.append({"name": name, "url": url,
                        "plays": f"{int(stats[1].replace(',', '')):,}"})
    return artists


def main():
    with urlopen(SOURCE, timeout=30) as response:
        artists = parse_artists(response.read().decode("utf-8"))
    data = {"updated": date.today().isoformat(), "artists": artists}
    # Write only after validating the entire response, then replace atomically.
    temporary = OUTPUT.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(OUTPUT)


if __name__ == "__main__":
    main()
