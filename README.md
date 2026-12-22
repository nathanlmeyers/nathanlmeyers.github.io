# nathanlmeyers.github.io

Repo for my personal website hosted on github pages: [nathanlmeyers.github.io](https://nathanlmeyers.github.io/)

The Listening section renders `_data/lastfm.json` with the site's own styles.
To refresh the five all-time top artists, run `python3 scripts/refresh_lastfm.py`.
It reads the public [Last.fm embed](https://lastfm-embed.vercel.app/) and preserves
the existing snapshot if the request or validation fails. No API key is needed.

The `Refresh Last.fm artists` workflow refreshes the snapshot on January 1 and
July 1, commits it to `master`, and requests a GitHub Pages rebuild. It can also
be run manually from Actions. GitHub may disable scheduled workflows in public
repositories after 60 days without activity; re-enable the workflow in Actions
if that happens. The last successful snapshot stays visible in the meantime.
