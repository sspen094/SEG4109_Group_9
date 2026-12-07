"""Build data/routes.csv and data/stops.csv from OC Transpo's published GTFS
Schedule feed (TR4; WBS 1.7.1).

    python -m trfd.gtfs                          # download the current feed
    python -m trfd.gtfs path/to/GTFSExport.zip   # use a file already downloaded

Every route is kept: the bus routes and O-Train Lines 1, 2 and 4. Every
station is kept, with its coordinates for the map and, when exactly one train
line serves it, that line (so "stuck at Pimisi" counts against Line 1).
Individual bus stops, about 5,800 street corners such as "BANK / SOMERSET",
are left out: riders rarely name them, and matching them would tag posts to
the wrong place. Aliases already in the CSV files are kept, so hand-written
colloquial names survive when the files are rebuilt from a newer feed.
"""
import argparse  # Command-line argument parsing
import csv  # Reads the GTFS text files and writes the CSV outputs
import io  # Wraps files inside the zip as text streams
import shutil  # Copies the download stream into a file
import tempfile  # Temporary folder for the downloaded zip
import unicodedata  # Removes accents to build alias spellings
import urllib.request  # Downloads the feed over HTTPS
import zipfile  # Reads the GTFS zip without extracting it
from collections import defaultdict  # Dict that creates an empty set on first use
from pathlib import Path  # Builds file paths

# OC Transpo's public GTFS Schedule feed, split over two lines
FEED_URL = ("https://oct-gtfs-emasagcnfmcgeham.z01.azurefd.net/public-access/"
            "GTFSExport.zip")  # File name at the end of the URL
# The data/ folder at the repository root
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RAIL_TYPES = {"0", "1", "2"}  # GTFS route_type: light rail, subway, rail
ROUTE_FIELDS = ("route_id", "name", "aliases", "description", "mode")  # Column order of routes.csv
# Column order of stops.csv
STOP_FIELDS = ("stop_name", "route_id", "aliases", "lat", "lon", "lines")

LINE_ALIASES = {  # Names riders use for each O-Train line
    # Line 1, also called the Confederation Line or the LRT
    "1": ["Line 1", "O-Train Line 1", "Confederation Line", "LRT"],
    "2": ["Line 2", "O-Train Line 2", "Trillium Line", "Trillium"],  # Line 2, the Trillium Line
    "4": ["Line 4", "O-Train Line 4", "Airport Line", "Airport Link"],  # Line 4, the Airport Line
}  # End of the line aliases
# Station names that rarely mean anything else, so they match on their own.
# Others (Baseline, Airport, Queensway, Trim, ...) need "station" after them.
# Station names safe to match without the word "station"
DISTINCTIVE = {"Tunney's Pasture", "Pimisi", "Hurdman", "Cyrville", "Bayview",
               # More stations whose names are unambiguous
               "Corso Italia", "Lincoln Fields", "Billings Bridge", "Barrhaven Centre",
               "Place d'Orléans", "Mackenzie King"}  # The last two names, closing the set
# GTFS names whose display form is not simple capitalization
SPECIAL_NAMES = {"UOTTAWA": "uOttawa", "PLACE D'ORLEANS": "Place d'Orléans"}


def display_name(gtfs_name):  # Turn a GTFS station name into its display name
    """'TUNNEY'S PASTURE' -> "Tunney's Pasture"; 'PARLIAMENT ~ PARLEMENT' -> 'Parliament'."""
    english = gtfs_name.split("~")[0].strip()  # Keep the English part before the "~" separator
    if english.upper() in SPECIAL_NAMES:  # A name with a fixed spelling
        return SPECIAL_NAMES[english.upper()]  # Use the fixed spelling

    def cap(part):  # Capitalize one part of a word
        if part.startswith("d'") and len(part) > 2:  # French "d'" prefix, as in d'Orleans
            # Keep "d'" lower case and capitalize the letter after it
            return "d'" + part[2].upper() + part[3:]
        return part[:1].upper() + part[1:]  # Capitalize the first letter only

    # Capitalize every hyphenated part of every word
    return " ".join("-".join(cap(p) for p in word.split("-"))
                    # Words come from the lower-cased English name
                    for word in english.lower().split())


def _unique(items):  # Drop blanks and case-insensitive duplicates, keeping the order
    seen, out = set(), []  # Lower-case forms seen so far, and the items kept
    for item in (i.strip() for i in items):  # Each item without surrounding spaces
        if item and item.lower() not in seen:  # Not blank and not seen in any letter case
            seen.add(item.lower())  # Remember its lower-case form
            out.append(item)  # Keep the first spelling seen
    return out  # Unique items in their original order


def _variants(name):  # Spellings riders use for one station name
    """Spellings riders use: without accents or apostrophes, spaces for hyphens,
    and St / St. / Saint."""
    # Split accented letters into a letter plus an accent mark (NFKD)
    plain = "".join(c for c in unicodedata.normalize("NFKD", name)
                    # then drop the accent marks, leaving plain letters
                    if not unicodedata.combining(c))
    out = [name, plain]  # The original spelling and the accent-free one
    # Versions without apostrophes, such as "Tunneys Pasture"
    out += [v.replace("'", "") for v in out if "'" in v]
    out += [v.replace("-", " ") for v in out if "-" in v]  # Versions with spaces instead of hyphens
    for v in list(out):  # Loop over a copy, because out grows inside the loop
        if v[:3] in ("St-", "St "):  # Names starting with the abbreviation "St"
            # Add the "St.", "Saint-" and "Saint " forms
            out += [f"St. {v[3:]}", f"Saint-{v[3:]}", f"Saint {v[3:]}"]
    return _unique(out)  # Without duplicates


def station_aliases(name, french=None, rail=False, curated=()):  # Every alias for one station
    aliases = list(curated)  # Start with the hand-written aliases from the CSV
    for v in _variants(name):  # Each English spelling
        aliases.append(f"{v} station")  # For example "Pimisi station"
        if rail:  # A train station
            aliases.append(f"{v} O-Train")  # For example "Pimisi O-Train"
    for v in _variants(french) if french else []:  # Each French spelling, when the station has one
        # For example "Parlement station" and "station Parlement"
        aliases += [f"{v} station", f"station {v}"]
    if name in DISTINCTIVE:  # Unambiguous names
        aliases += _variants(name)  # Also match these names on their own, without "station"
    return _unique(aliases)  # Without duplicates


def _route_key(route_id):  # Sort key: numbered routes in number order, then lettered ones
    # (0, number) for digits, (1, 0, text) for names such as R1
    return (0, int(route_id), "") if route_id.isdigit() else (1, 0, route_id)


def _rows(z, name):  # Read one GTFS file inside the zip as dict rows
    # utf-8-sig drops the byte order mark that GTFS files often start with
    return csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))


def _curated(path, key):  # Aliases already written in an existing CSV file
    """Aliases already in a CSV file, keyed by route_id or lower-case stop name."""
    if not path.exists():  # First build: there is no file yet
        return {}  # So no curated aliases
    with open(path, encoding="utf-8", newline="") as f:  # Read the existing CSV
        # Key: the route id, or the lower-case station name
        return {(r[key].lower() if key == "stop_name" else r[key]):
                # Value: the non-blank aliases, split on "|"
                [a for a in (r.get("aliases") or "").split("|") if a.strip()]
                for r in csv.DictReader(f)}  # One entry per row


def route_rows(z, curated):  # Build the routes.csv rows from routes.txt
    rows = []  # Output rows
    for r in _rows(z, "routes.txt"):  # Each GTFS route
        # Route number, and whether it is a train
        short, rail = r["route_short_name"].strip(), r["route_type"] in RAIL_TYPES
        aliases = list(curated.get(short, []))  # Keep the hand-written aliases
        if rail:  # An O-Train line
            # Its known names, else generic "Line N" names
            aliases += LINE_ALIASES.get(short, [f"Line {short}", f"O-Train Line {short}"])
        elif not short.isdigit():  # A route named with letters
            aliases.append(short)  # lettered routes, such as the R1 replacement bus
        rows.append({"route_id": short,  # The route number is the id
                     "name": f"O-Train Line {short}" if rail else f"Route {short}",  # Display name
                     "aliases": "|".join(_unique(aliases)),  # Aliases joined with "|"
                     # Long name from GTFS, such as the end points
                     "description": r["route_long_name"].strip(),
                     "mode": "train" if rail else "bus"})  # Train or bus
    # Trains first, then routes in number order
    return sorted(rows, key=lambda r: (r["mode"] != "train", _route_key(r["route_id"])))


def station_rows(z, curated):  # Build the stops.csv rows from the GTFS stops and trips
    stops = list(_rows(z, "stops.txt"))  # Every stop, platform and station
    station_of = {}  # platform or station stop_id -> station stop_id
    for s in stops:  # Map each stop to its station
        if s["location_type"] == "1":  # It is a station itself
            station_of[s["stop_id"]] = s["stop_id"]  # A station maps to itself
        elif s["parent_station"]:  # A platform inside a station
            station_of[s["stop_id"]] = s["parent_station"]  # A platform maps to its parent station
    # Train routes: GTFS route id to line number
    rail_routes = {r["route_id"]: r["route_short_name"]
                   # Only routes whose type is light rail, subway or rail
                   for r in _rows(z, "routes.txt") if r["route_type"] in RAIL_TYPES}
    rail_trips = {t["trip_id"]: rail_routes[t["route_id"]]  # Train trips: trip id to line number
                  # Only trips that run on a train route
                  for t in _rows(z, "trips.txt") if t["route_id"] in rail_routes}

    # stop_times.txt is large (about 145 MB), so read it with a plain reader.
    lines = defaultdict(set)  # Station id to the set of lines that stop there
    # Plain CSV reader over stop_times.txt (lists, not dicts)
    reader = csv.reader(io.TextIOWrapper(z.open("stop_times.txt"), encoding="utf-8-sig"))
    header = next(reader)  # First row: the column names
    # Positions of the trip and stop columns
    trip_col, stop_col = header.index("trip_id"), header.index("stop_id")
    for row in reader:  # Each scheduled stop of each trip
        line = rail_trips.get(row[trip_col])  # The line number when the trip is a train, else None
        if line and row[stop_col] in station_of:  # A train stopping at a known station
            lines[station_of[row[stop_col]]].add(line)  # Record that this line serves the station

    rows = []  # Output rows
    for s in stops:  # Each stop again
        if s["location_type"] != "1":  # Not a station (a platform or a street stop)
            continue  # Skip it
        name = display_name(s["stop_name"])  # English display name
        french = s["stop_name"].partition("~")[2].strip()  # French part after "~", if any
        served = sorted(lines[s["stop_id"]], key=_route_key)  # Lines serving the station, in order
        rows.append({  # One stops.csv row
            "stop_name": name,  # Display name
            # The line, only when exactly one line serves it
            "route_id": served[0] if len(served) == 1 else "",
            "aliases": "|".join(station_aliases(  # Every alias, joined with "|"
                # Name, French name, and whether trains stop there
                name, display_name(french) if french else None, bool(served),
                curated.get(name.lower(), []))),  # The hand-written aliases for this station
            "lat": f"{float(s['stop_lat']):.5f}",  # Latitude with 5 decimals (about 1 m)
            "lon": f"{float(s['stop_lon']):.5f}",  # Longitude with 5 decimals
            "lines": " ".join(served),  # Every line serving it, separated by spaces
        })  # End of the row
    return sorted(rows, key=lambda r: r["stop_name"].lower())  # Stations in alphabetical order


def _write(path, fields, rows):  # Write rows to a CSV file
    with open(path, "w", encoding="utf-8", newline="") as f:  # Overwrite the file
        # "\n" line endings keep the files identical on every OS
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()  # Column names first
        writer.writerows(rows)  # Then every row


def build(zip_path, data_dir=DATA_DIR):  # Rebuild both CSV files from a GTFS zip
    data_dir = Path(data_dir)  # Accept a string or a Path
    with zipfile.ZipFile(zip_path) as z:  # Open the zip without extracting it
        # Route rows, keeping the existing aliases
        routes = route_rows(z, _curated(data_dir / "routes.csv", "route_id"))
        # Station rows, keeping the existing aliases
        stations = station_rows(z, _curated(data_dir / "stops.csv", "stop_name"))
    _write(data_dir / "routes.csv", ROUTE_FIELDS, routes)  # Save routes.csv
    _write(data_dir / "stops.csv", STOP_FIELDS, stations)  # Save stops.csv
    return routes, stations  # Returned for the summary message


def main(argv=None):  # Command-line entry point
    # Parser with a short description
    parser = argparse.ArgumentParser(description="Rebuild routes and stations from GTFS")
    # One optional argument; the public feed by default
    parser.add_argument("feed", nargs="?", default=FEED_URL,
                        # Text shown by --help
                        help="GTFS zip file or URL (default: OC Transpo's public feed)")
    feed = parser.parse_args(argv).feed  # The file path or URL that was given
    if feed.startswith(("http://", "https://")):  # A web address, so download it first
        # A folder that is deleted automatically afterwards
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gtfs.zip"  # Where the download is saved
            print(f"Downloading {feed} ...", flush=True)  # Progress message, shown at once
            # Request with a User-Agent that names this tool
            request = urllib.request.Request(feed, headers={"User-Agent": "trfd-gtfs-loader"})
            # Open the download (5 minute timeout) and the output file together
            with urllib.request.urlopen(request, timeout=300) as response, \
                    open(path, "wb") as out:  # Output file for the zip, opened in binary mode
                shutil.copyfileobj(response, out)  # Stream the zip to disk in chunks
            routes, stations = build(path)  # Build the CSV files from the download
    else:  # A local file path
        routes, stations = build(Path(feed))  # Build from that file
    trains = sum(r["mode"] == "train" for r in routes)  # Number of O-Train lines (True counts as 1)
    # Summary of what was written
    print(f"Wrote {len(routes)} routes ({trains} O-Train lines) and {len(stations)}"
          f" stations to {DATA_DIR}.")  # Second half of the summary message


if __name__ == "__main__":  # Run as a script: python -m trfd.gtfs
    main()  # Parse the arguments and rebuild the files
