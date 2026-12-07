"""Tagging module: route, stop and issue category for each feedback item.

Routes and stations are resolved against data/routes.csv and data/stops.csv,
which trfd/gtfs.py builds from OC Transpo's published GTFS feed (every bus
route, O-Train Lines 1, 2 and 4, and every station), including colloquial
names ("the 88", "Tunney's", "Trillium Line"). Items with no route or
station that can be resolved are flagged for the manual tagging queue
instead of being guessed.
"""
import csv  # Reads data/routes.csv and data/stops.csv
import hashlib  # Hashes the reference files into a version string
import re  # Regular expressions for route numbers and aliases
from pathlib import Path  # Builds the path to the data folder

# The data/ folder at the repository root
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

ISSUE_KEYWORDS = {  # Keywords that point to each issue category
    # Words about late, missed or cancelled trips
    "delays": {"late", "delay", "delayed", "wait", "waited", "waiting", "cancelled",
               # More delay words, including waiting time in minutes
               "canceled", "ghost", "missed", "stuck", "schedule", "minutes"},
    # Words about dirty or clean vehicles and stations
    "cleanliness": {"dirty", "filthy", "clean", "smells", "smell", "garbage", "trash"},
    # Words about personal safety and security
    "safety": {"unsafe", "safe", "safety", "scary", "fight", "harassed", "security"},
    # Words about how the operator behaved
    "driver_conduct": {"driver", "operator", "rude", "polite", "friendly"},
    # Words about wheelchair access, elevators and ramps
    "accessibility": {"wheelchair", "elevator", "escalator", "ramp", "stroller",
                      # More accessibility words, including stairs
                      "accessible", "accessibility", "stairs"},
    # Words about prices, Presto cards, tickets and passes
    "fares": {"fare", "fares", "presto", "price", "expensive", "ticket", "pass"},
    # Words about the OC Transpo app and trip planner
    "app_quality": {"app", "crashes", "crash", "login", "planner", "tracking", "update"},
}  # End of the keyword table

# Categories that apply to the whole network, so no route or stop is expected.
SYSTEM_WIDE = {"app_quality", "fares"}  # These categories never need a route or a station

# A number after "route", "bus", "the" or "line", or before "bus", unless it is
# a time, a quantity or a duration ("the 20 minute wait", "the 7:15 bus").
# Units after a number mean the number is not a route
UNITS = (r"min|mins|minutes?|hrs?|hours?|secs?|seconds?|am|pm|a\.m|p\.m|times?|people|"
         # More units: people, time spans, distances and stops
         r"persons?|days?|weeks?|months?|years?|kms?|kilometres?|kilometers?|stops?|"
         # More units: vehicles, money and percentages
         r"buses|trains|cars|dollars?|bucks|cents?|percent")
# Lookaheads rejecting times (7:15), decimals, percentages and units
NOT_A_ROUTE = rf"(?![:.,]\d)(?!\s*%)(?!\s*(?:{UNITS})\b)"
ROUTE_NUMBER = re.compile(  # Route number pattern, compiled case-insensitive (re.I)
    # Form 1: "route 88", "bus 88", "the 88", "line 2" or "#88"
    rf"(?:\b(?:route|bus|the|line)\s+#?|#)(\d{{1,3}})\b{NOT_A_ROUTE}"
    # Form 2: "88 bus", when not part of a time or a decimal
    rf"|(?<![:.,\d])\b(\d{{1,3}})\s+bus\b", re.I)


def _read_csv(name):  # Read one CSV from the data folder into a list of dicts
    # newline="" is what the csv module expects
    with open(DATA_DIR / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))  # One dict per row, keyed by the header row


ROUTES = _read_csv("routes.csv")  # Every route: id, name, description and aliases
STOPS = _read_csv("stops.csv")  # Every station: name, aliases and the line serving it
# Changes when the route or station lists change, so stored tags can be refreshed.
REFERENCE_VERSION = hashlib.sha256(  # Hash of both reference files together
    # Bytes of the route file followed by the station file
    (DATA_DIR / "routes.csv").read_bytes() + (DATA_DIR / "stops.csv").read_bytes()
).hexdigest()[:12]  # The first 12 hex characters are enough to notice a change
ROUTE_IDS = {r["route_id"] for r in ROUTES}  # Set of valid route ids for fast membership tests
ROUTE_NAMES = {r["route_id"]: r["name"] for r in ROUTES}  # Route id to display name
# Route id to description, "" when missing
ROUTE_DESCRIPTIONS = {r["route_id"]: r.get("description") or "" for r in ROUTES}
STOP_NAMES = [s["stop_name"] for s in STOPS]  # Station names in file order (dashboard filter list)
CATEGORIES = tuple(ISSUE_KEYWORDS) + ("other",)  # Every issue category plus the "other" fallback


def _alias_pattern(aliases):  # Compile "a|b|c" aliases into one whole-word regex
    # Escape each alias so characters like ' and . match literally
    parts = [re.escape(a.strip()) for a in aliases.split("|") if a.strip()]
    # Match any alias as a whole word, ignoring case
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", re.I)


# (route id, alias regex) for every route that has aliases
ROUTE_ALIASES = [(r["route_id"], _alias_pattern(r["aliases"])) for r in ROUTES if r["aliases"]]
# (station name, alias regex) for every station that has aliases
STOP_ALIASES = [(s["stop_name"], _alias_pattern(s["aliases"])) for s in STOPS if s["aliases"]]
# Station name to the route serving it; None when left blank
STOP_ROUTE = {s["stop_name"]: s["route_id"] or None for s in STOPS}


def _plain_quotes(text):  # Make curly apostrophes plain so "Tunney's" always matches
    # Replace right and left curly single quotes with '
    return (text or "").replace("’", "'").replace("‘", "'")


def resolve_route(text):  # Return the route id named in the text, or None
    text = _plain_quotes(text)  # Straighten curly apostrophes first
    # Named routes first ("Trillium Line", "Confederation Line")
    for route_id, pattern in ROUTE_ALIASES:
        if pattern.search(text):  # One of this route's aliases appears in the text
            return route_id  # The first matching alias wins
    for match in ROUTE_NUMBER.finditer(text):  # Otherwise look for route numbers
        number = match.group(1) or match.group(2)  # The digits from whichever form matched
        if number in ROUTE_IDS:  # Only accept numbers that are real routes
            return number  # Found a valid route number
    return None  # No route found


def resolve_stop(text):  # Return the station named in the text, or None
    text = _plain_quotes(text)  # Straighten curly apostrophes first
    for stop_name, pattern in STOP_ALIASES:  # Try each station's aliases in file order
        if pattern.search(text):  # This station is mentioned
            return stop_name  # The first match wins
    return None  # No station found


def classify_issue(text):  # Pick the category whose keywords appear most in the text
    words = set(re.findall(r"[a-z]+", text.lower()))  # Distinct lower-case words in the text
    # How many keywords each category shares with the text
    counts = {cat: len(words & kws) for cat, kws in ISSUE_KEYWORDS.items()}
    best = max(counts, key=counts.get)  # Category with the most matches (the first one wins a tie)
    return best if counts[best] else "other"  # "other" when no keyword matched at all


# Tag one item with route, station, category and a review flag
def tag(text, hint=None, source=None):
    """hint: the location a collector searched for (for example the station a
    Reddit query or place review belongs to), used when the text names none."""
    # Station from the text, else from the collector's location hint
    stop = resolve_stop(text) or (resolve_stop(hint) if hint else None)
    # No route named: fall back to the line serving the station, if any.
    # Route from the text, else the line serving that station
    route = resolve_route(text) or STOP_ROUTE.get(stop)
    category = classify_issue(text)  # Issue category from the keywords
    if category == "other" and source == "app_store":  # An app store review with no other issue
        category = "app_quality"  # an app review with no other issue is about the app
    return {  # The tags stored with the item
        "route": route,  # Route id, or None
        "stop": stop,  # Station name, or None
        "category": category,  # Issue category
        # Manual queue when nothing locates the item and the issue is not network-wide (TR4)
        "needs_review": route is None and stop is None and category not in SYSTEM_WIDE,
    }  # End of the tag dict
