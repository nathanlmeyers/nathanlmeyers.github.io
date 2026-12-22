# nathanlmeyers.github.io

Repo for my personal website hosted on github pages: [nathanlmeyers.github.io](https://nathanlmeyers.github.io/)

The Last.fm section renders `_data/lastfm.json` with the site's own styles.
It shows all-time artists, recent artists, and recent songs with YouTube links.
To refresh locally, run `python3 scripts/update_lastfm.py --sections all` with
`LASTFM_API_KEY` set. `YOUTUBE_API_KEY` is optional; without it, new songs link
to YouTube search results. Existing direct video links are retained.

The `Update Last.fm data` workflow refreshes recent lists every Monday and
all-time artists on January 1 and July 1, then requests a GitHub Pages rebuild.
It can also be run manually from Actions, selecting `all`, `recent`, or `overall`.
The API keys are configured as repository secrets. GitHub may disable schedules in public
repositories after 60 days without activity; re-enable the workflow in Actions
if that happens. The last successful snapshot stays visible in the meantime.
