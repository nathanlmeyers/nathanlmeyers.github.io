# nathanlmeyers.github.io

Repo for my personal website hosted on github pages: [nathanlmeyers.github.io](https://nathanlmeyers.github.io/)

The Last.fm section renders `_data/lastfm.json` with the site's own styles.
The main column shows the number-one recent song, recent artist and all-time
artist. "More stuff" moves that section to a side column and expands it to the
top five of each (songs link to YouTube); each list's "more" reveals six to ten.
"Less stuff" closes the column again.
To refresh locally, run `python3 scripts/update_lastfm.py --sections all` with
`LASTFM_API_KEY` set. `YOUTUBE_API_KEY` is optional; without it, new songs link
to YouTube search results. Existing direct video links are retained.

The two artist lists are panels side by side, each under a pixel portrait of its
number one:
a 64x64 grid in five tones, coloured from the site's palette, so it follows the
light and dark themes. `scripts/update_portraits.py` draws them into
`_data/portraits.json` (`pip install -r scripts/requirements.txt` first; no keys).
It takes the artist's picture from Deezer or the image on their Wikidata entry,
whichever shows a face more clearly, and crops to the head. A portrait is drawn
once, when an artist first reaches number one, and links to the photo it came from.
To replace one, run it with `--artist NAME --image URL_OR_FILE`.

The `Update Last.fm data` workflow refreshes recent lists every Monday and
all-time artists on January 1 and July 1, draws a portrait for any new number one,
then requests a GitHub Pages rebuild.
It can also be run manually from Actions, selecting `all`, `recent`, or `overall`.
The API keys are configured as repository secrets. GitHub may disable schedules in public
repositories after 60 days without activity; re-enable the workflow in Actions
if that happens. The last successful snapshot stays visible in the meantime.

"More stuff" also opens dashboard tiles in that side column.
`scripts/update_dashboard.py` (no API keys) refreshes them, and the
`Update dashboard data` workflow runs it daily:

- Median 1-bed asking rent: San Francisco from transparentrent.com, Oakland
  (downtown) from the oakland/rent site, each with an arrow when it moved
  against a month earlier. Written to `_data/dashboard.json`.
- Celtics and Steelers records from ESPN, also in `_data/dashboard.json`, each
  beside a pixel drawing of the team's logo in the same five tones. The logos
  are in `_data/logos.json`; `python3 scripts/update_portraits.py --logos`
  redraws them from ESPN's, which is only needed if a team changes its logo.
- Next train from 19th St Oakland to Civic Center, computed in the browser by
  `assets/js/more.js` from `assets/data/bart.json`, which is extracted from
  BART's published GTFS timetable. It follows the schedule, not live departures.

If a source fails, its last value stays on the page and the workflow run is
marked failed. `/#stats` opens the side column directly.
