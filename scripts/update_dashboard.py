#!/usr/bin/env python3
"""Refresh the numbers behind the "more stats" panel.

Writes two files:
  _data/dashboard.json    median 1-bed rents and team records, rendered by Jekyll
  assets/data/bart.json   scheduled 19th St Oakland -> Civic Center departures,
                          read by the page's script to show the next train

Each source is fetched independently. If one fails, its previous value is kept,
the others are still written, and the script exits non-zero so the run is flagged.
No API keys are needed.
"""

import csv
import datetime
import io
import json
import os
import statistics
import sys
import urllib.request
import zipfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
DASHBOARD_FILE = os.path.join(ROOT, "_data", "dashboard.json")
BART_FILE = os.path.join(ROOT, "assets", "data", "bart.json")
USER_AGENT = "site-dashboard-updater/1.0"

SF_RENT_API = "https://www.transparentrent.com/api/new/sf"
OAKLAND_RENT_DB = "https://nathanlmeyers.github.io/oakland-rent/data/db.json"
ESPN_TEAM_API = "https://site.api.espn.com/apis/site/v2/sports/{sport}/teams/{team}"
BART_GTFS = "https://www.bart.gov/dev/schedules/google_transit.zip"

TEAMS = {
    "celtics": ("basketball/nba", "bos"),
    "steelers": ("football/nfl", "pit"),
}
BART_FROM, BART_TO = "19TH", "CIVC"


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def dollars(amount):
    return f"${round(amount):,}"


def days_between(earlier, later):
    return (datetime.date.fromisoformat(later) - datetime.date.fromisoformat(earlier)).days


def rent(median, as_of, previous, previous_as_of):
    """One rent tile: the latest median, and its direction against a month earlier."""
    tile = {"median": round(median), "display": dollars(median), "as_of": as_of, "trend": ""}
    if previous is not None:
        tile["previous"] = round(previous)
        tile["previous_as_of"] = previous_as_of
        if tile["median"] != tile["previous"]:
            tile["trend"] = "up" if tile["median"] > tile["previous"] else "down"
    return tile


def sf_rent():
    """Median asking rent of 1-bed units on transparentrent.com.

    Taken from each unit's daily price series (empty on days it was not listed),
    which is how the site's own headline median is computed.
    """
    data = json.loads(fetch(SF_RENT_API))
    dates = data["dates"]
    one_beds = [u["series"] for u in data["units"].values() if u.get("beds") == 1]

    def median_on(index):
        prices = [series[index] for series in one_beds if series[index]]
        if len(prices) < 20:
            raise RuntimeError(f"only {len(prices)} 1-bed units listed on {dates[index]}")
        return statistics.median(prices)

    latest = len(dates) - 1
    month_ago = [i for i, d in enumerate(dates) if days_between(d, dates[latest]) >= 30]
    if not month_ago:
        return rent(median_on(latest), dates[latest], None, None)
    return rent(median_on(latest), dates[latest], median_on(month_ago[-1]), dates[month_ago[-1]])


def oakland_rent():
    """Latest 1-bed median from the oakland/rent site (downtown core, weekly).

    Compared with the snapshot nearest to 30 days earlier; snapshots less than
    three weeks old are too recent to count as the previous month.
    """
    series = json.loads(fetch(OAKLAND_RENT_DB))["series"]
    as_of = max(series)
    older = [d for d in series if days_between(d, as_of) >= 21]
    if not older:
        return rent(series[as_of]["1"], as_of, None, None)
    previous = min(older, key=lambda d: abs(days_between(d, as_of) - 30))
    return rent(series[as_of]["1"], as_of, series[previous]["1"], previous)


def team_record(sport, team):
    data = json.loads(fetch(ESPN_TEAM_API.format(sport=sport, team=team)))["team"]
    record = data["record"]["items"][0]["summary"]
    if not record or not record[0].isdigit():
        raise RuntimeError(f"unexpected record {record!r}")
    return {
        "name": data["displayName"],
        "record": record,
        "standing": data.get("standingSummary") or "",
        "as_of": datetime.date.today().isoformat(),
    }


def minutes(gtfs_time):
    hours, mins, _ = gtfs_time.split(":")
    return int(hours) * 60 + int(mins)


def bart_schedule():
    """Direct trips from BART_FROM to BART_TO, grouped by GTFS service."""
    feed = zipfile.ZipFile(io.BytesIO(fetch(BART_GTFS)))

    def rows(name):
        with feed.open(name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

    platforms = {
        row["stop_id"]: row["parent_station"]
        for row in rows("stops.txt")
        if row["parent_station"] in (BART_FROM, BART_TO)
    }
    lines = {r["route_id"]: r["route_short_name"].split("-")[0].lower() for r in rows("routes.txt")}
    trips = {r["trip_id"]: r for r in rows("trips.txt")}

    stops = {}  # trip_id -> {station: (stop_sequence, departure, arrival)}
    for row in rows("stop_times.txt"):
        station = platforms.get(row["stop_id"])
        if station:
            stops.setdefault(row["trip_id"], {})[station] = (
                int(row["stop_sequence"]),
                minutes(row["departure_time"]),
                minutes(row["arrival_time"]),
            )

    by_service = {}
    for trip_id, at in stops.items():
        if BART_FROM in at and BART_TO in at and at[BART_FROM][0] < at[BART_TO][0]:
            trip = trips[trip_id]
            by_service.setdefault(trip["service_id"], []).append(
                [at[BART_FROM][1], at[BART_TO][2], lines.get(trip["route_id"], "")]
            )
    if not by_service:
        raise RuntimeError("no direct trips found in the feed")

    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    services = {}
    for row in rows("calendar.txt"):
        if row["service_id"] in by_service:
            services[row["service_id"]] = {
                "days": [int(row[d]) for d in days],
                "start": row["start_date"],
                "end": row["end_date"],
                "trips": sorted(by_service[row["service_id"]]),
            }

    exceptions = {}
    for row in rows("calendar_dates.txt"):
        if row["service_id"] in services:
            kind = "add" if row["exception_type"] == "1" else "remove"
            exceptions.setdefault(row["date"], {}).setdefault(kind, []).append(row["service_id"])

    return {
        "from": "19th St Oakland",
        "to": "Civic Center",
        "feed_version": next(rows("feed_info.txt"))["feed_version"],
        "services": services,
        "exceptions": dict(sorted(exceptions.items())),
    }


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def write_json(path, data, **kwargs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, **kwargs)
        f.write("\n")


def main():
    dashboard = read_json(DASHBOARD_FILE)
    failed = []

    def attempt(label, fetcher):
        try:
            value = fetcher()
            print(f"{label}: ok")
            return value
        except Exception as error:  # keep going: one dead source should not blank the rest
            print(f"{label}: FAILED ({type(error).__name__}: {error})", file=sys.stderr)
            failed.append(label)
            return None

    sources = {
        "rent_sf": sf_rent,
        "rent_oakland": oakland_rent,
        **{name: (lambda args=args: team_record(*args)) for name, args in TEAMS.items()},
    }
    for key, fetcher in sources.items():
        value = attempt(key, fetcher)
        if value is not None:
            # A team's "as_of" only moves when its record does, so quiet days make no commit.
            previous = dashboard.get(key, {})
            if "record" in value and previous.get("record") == value["record"]:
                value["as_of"] = previous.get("as_of", value["as_of"])
            dashboard[key] = value
    write_json(DASHBOARD_FILE, dashboard, indent=2)

    bart = attempt("bart", bart_schedule)
    if bart is not None:
        write_json(BART_FILE, bart, separators=(",", ":"))

    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
