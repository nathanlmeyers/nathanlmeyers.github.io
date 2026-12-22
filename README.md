# nathanlmeyers.github.io

Repo for my personal website hosted on github pages: [nathanlmeyers.github.io](https://nathanlmeyers.github.io/)

The Last.fm section renders `_data/lastfm.json` with the site's own styles.
The main column shows the number-one recent song, recent artist and all-time
artist. "More stats" moves that section to a side column and expands it to the
top five of each (songs link to YouTube); each list's "more" reveals six to ten.
"Less stats" closes the column again.
To refresh locally, run `python3 scripts/update_lastfm.py --sections all` with
`LASTFM_API_KEY` set. `YOUTUBE_API_KEY` is optional; without it, new songs link
to YouTube search results. Existing direct video links are retained.

The `Update Last.fm data` workflow refreshes recent lists every Monday and
all-time artists on January 1 and July 1, then requests a GitHub Pages rebuild.
It can also be run manually from Actions, selecting `all`, `recent`, or `overall`.
The API keys are configured as repository secrets. GitHub may disable schedules in public
repositories after 60 days without activity; re-enable the workflow in Actions
if that happens. The last successful snapshot stays visible in the meantime.

"More stats" also opens dashboard tiles in that side column.
`scripts/update_dashboard.py` (no API keys) refreshes them, and the
`Update dashboard data` workflow runs it daily:

- Median 1-bed asking rent: San Francisco from transparentrent.com, Oakland
  (downtown) from the oakland/rent site, each with an arrow when it moved
  against a month earlier. Written to `_data/dashboard.json`.
- Celtics and Steelers records from ESPN, also in `_data/dashboard.json`.
- Next train from 19th St Oakland to Civic Center, computed in the browser by
  `assets/js/more.js` from `assets/data/bart.json`, which is extracted from
  BART's published GTFS timetable. It follows the schedule, not live departures.

If a source fails, its last value stays on the page and the workflow run is
marked failed. `/#stats` opens the side column directly.
