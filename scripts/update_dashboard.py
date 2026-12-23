#!/usr/bin/env python3
"""Refresh the numbers behind the "more stuff" panel.

Writes two files:
  _data/dashboard.json    rents, bikeways, bus speeds and team records, rendered by Jekyll
  assets/data/bart.json   scheduled 19th St Oakland -> Civic Center departures,
                          read by the page's script to show the next train

Each source is fetched independently. If one fails, its previous value is kept,
the others are still written, and the script exits non-zero so the run is flagged.
The script runs daily, but sources in MONTHLY are only fetched once a calendar month.
No API keys are needed.
"""

import csv
import datetime
import io
import json
import os
import re
import statistics
import sys
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
DASHBOARD_FILE = os.path.join(ROOT, "_data", "dashboard.json")
BART_FILE = os.path.join(ROOT, "assets", "data", "bart.json")
USER_AGENT = "site-dashboard-updater/1.0"

SF_RENT_API = "https://www.transparentrent.com/api/new/sf"
OAKLAND_RENT_DB = "https://nathanlmeyers.github.io/oakland-rent/data/db.json"
OAKLAND_BIKEWAYS = "https://data.oaklandca.gov/api/views/6e52-b8q8.json"
OAKLAND_BIKEWAYS_ROWS = "https://data.oaklandca.gov/resource/6e52-b8q8.json"
SF_BIKEWAYS_ROWS = "https://data.sfgov.org/resource/ygmz-vaxd.json"
NTD_MONTHLY_ROWS = "https://data.transportation.gov/resource/8bui-9xvu.json"
ESPN_TEAM_API = "https://site.api.espn.com/apis/site/v2/sports/{sport}/teams/{team}"
BART_GTFS = "https://www.bart.gov/dev/schedules/google_transit.zip"

TEAMS = {
    "celtics": ("basketball/nba", "bos"),
    "steelers": ("football/nfl", "pit"),
}
BART_FROM, BART_TO = "19TH", "CIVC"
# National Transit Database ids, in the order the chart draws them.
BUS_AGENCIES = {"90014": "ac transit", "90015": "muni"}
# Every fixed-route bus mode: motor, commuter (Transbay), rapid (Tempo) and trolley.
# Transbay was reported as motor bus until mid-2013, so leaving it out would fake a drop.
BUS_MODES = ("MB", "CB", "RB", "TB")

# OakDOT republishes its bikeway inventory about twice a year, SFMTA quarterly and
# the National Transit Database monthly, so a daily fetch is wasted.
MONTHLY = {"bikeways_oakland", "bikeways_sf", "bus_speeds"}
# The two cities share one stacked chart, so both series start in the same year:
# the year of the earliest protected lane in either inventory.
BIKEWAYS_SINCE = 2011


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


def bikeways(annual, as_of):
    """One bike lane tile: cumulative protected miles at the end of each year.

    `annual` maps the year a lane took its current form to its miles, counting each
    direction separately. Lanes since removed or rebuilt are missing from earlier
    years, so the past is an estimate. Undated lanes (year 0) count from the start.
    """
    if not annual or max(annual) > as_of.year:
        raise ValueError(f"unexpected bikeway years {sorted(annual)[-3:]}")
    series = []
    for year in range(BIKEWAYS_SINCE, as_of.year + 1):
        total = sum(miles for built, miles in annual.items() if built <= year)
        series.append({"year": year, "miles": f"{total:.1f}"})
    return {
        "as_of": as_of.strftime("%b %Y").lower(),
        "checked": datetime.date.today().isoformat(),
        "series": series,
    }


def oakland_bikeways():
    """OakDOT's bikeway inventory, Class 4 (separated) only."""
    description = json.loads(fetch(OAKLAND_BIKEWAYS))["description"]
    match = re.search(r"as of ([A-Za-z]+ [0-9]+, [0-9]{4})", description)
    if not match:
        raise ValueError("missing Oakland inventory date")
    as_of = datetime.datetime.strptime(match.group(1), "%B %d, %Y")
    rows = json.loads(fetch(
        OAKLAND_BIKEWAYS_ROWS
        + "?$select=yearofcurrentclass,existingclass,sum(centerlinemiles),sum(lanemiles_existing)"
        "&$group=yearofcurrentclass,existingclass&$where=existingclass%20like%20%274%25%27"
    ))
    annual = {}
    for row in rows:
        year = int(row.get("yearofcurrentclass") or 0)
        # Mixed classes have protection on only one side of the street.
        field = "sum_lanemiles_existing" if row["existingclass"] == "4" else "sum_centerlinemiles"
        annual[year] = annual.get(year, 0) + float(row[field])
    return bikeways(annual, as_of)


def sf_bikeways():
    """SFMTA's bike network, Class IV (separated) only. Each row is one direction of a block.

    A block is dated by its last upgrade, falling back to its first install: on an
    upgraded block the install year is when any bikeway first appeared there, often
    decades before it was protected.
    """
    rows = json.loads(fetch(
        SF_BIKEWAYS_ROWS
        + "?$select=install_yr,update_yr,sum(length)"
        "&$group=install_yr,update_yr&$where=facility_t=%27CLASS%20IV%27"
    ))
    annual = {}
    for row in rows:
        year = int(row.get("update_yr") or 0) or int(row.get("install_yr") or 0)
        annual[year] = annual.get(year, 0) + float(row["sum_length"])
    # Rows carry their own timestamps; the newest across the whole network dates the inventory.
    newest = json.loads(fetch(SF_BIKEWAYS_ROWS + "?$select=max(data_as_of)"))[0]["max_data_as_of"]
    return bikeways(annual, datetime.datetime.fromisoformat(newest))


def bus_speeds():
    """Average speed in service by calendar year: revenue miles over revenue hours.

    Revenue hours include layovers at the end of a line, so this runs slower than
    a bus in motion. The latest year is usually partial; "through" names its last month.
    """
    query = urllib.parse.urlencode({
        "$select": "ntd_id,date_extract_y(date) as year,sum(vrm),sum(vrh),max(date)",
        "$where": f"ntd_id in{tuple(BUS_AGENCIES)} and mode in{BUS_MODES} and vrm > 0 and vrh > 0",
        "$group": "ntd_id,year",
        "$order": "year",
    })
    speeds, latest = {}, {}
    for row in json.loads(fetch(NTD_MONTHLY_ROWS + "?" + query)):
        agency, year = row["ntd_id"], int(row["year"])
        speeds.setdefault(agency, {})[year] = round(float(row["sum_vrm"]) / float(row["sum_vrh"]), 2)
        latest[agency] = max(latest.get(agency, ""), row["max_date"])
    if set(speeds) != set(BUS_AGENCIES) or len(set(latest.values())) != 1:
        raise RuntimeError(f"agencies report through different months: {latest}")
    years = sorted(set.intersection(*(set(by_year) for by_year in speeds.values())))
    if years != list(range(years[0], years[-1] + 1)):
        raise RuntimeError(f"gap in reported years: {years}")

    through = datetime.datetime.fromisoformat(next(iter(latest.values())))
    values = [speeds[agency][year] for agency in BUS_AGENCIES for year in years]
    low, high = int(min(values)), int(max(values)) + 1
    return {
        "as_of": through.strftime("%b %Y").lower(),
        "checked": datetime.date.today().isoformat(),
        # Empty when the latest year is complete.
        "through": "" if through.month == 12 else through.strftime("%b").lower(),
        "years": years,
        "axis": {"min": low, "max": high, "ticks": [t for t in range(low, high + 1) if t % 2 == 0]},
        "agencies": [
            {"name": name, "mph": [speeds[agency][year] for year in years]}
            for agency, name in BUS_AGENCIES.items()
        ],
    }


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
        "bikeways_oakland": oakland_bikeways,
        "bikeways_sf": sf_bikeways,
        "bus_speeds": bus_speeds,
        "rent_sf": sf_rent,
        "rent_oakland": oakland_rent,
        **{name: (lambda args=args: team_record(*args)) for name, args in TEAMS.items()},
    }
    this_month = datetime.date.today().isoformat()[:7]
    for key, fetcher in sources.items():
        previous = dashboard.get(key, {})
        # "checked" only moves on a successful fetch, so a failed one is retried the next day.
        if key in MONTHLY and previous.get("checked", "")[:7] == this_month:
            print(f"{key}: already checked this month")
            continue
        value = attempt(key, fetcher)
        if value is not None:
            # A team's "as_of" only moves when its record does, so quiet days make no commit.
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
