"""Collection service: one feed per in-scope public source.

Live records come from the Node ingestion package (packages/ingestion), which
calls the official platform APIs and public feeds and appends to
data/reviews.jsonl. A source with no usable live records in that file is
demonstrated with synthetic sample data in data/sample_feedback.json
instead (scope exclusion 10), so the dashboard always runs.
"""
import json  # Parses the JSONL lines and the sample JSON file
import os  # Reads environment variables
# Date maths for timestamps and the 12-month cutoff
from datetime import datetime, timedelta, timezone
from pathlib import Path  # Builds file paths

from trfd.store import SOURCES  # The three in-scope source names

# The data/ folder at the repository root
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# Synthetic records used when a source has no live data
SAMPLE_FILE = DATA_DIR / "sample_feedback.json"
# JSONL file written by the Node ingestion package; TRFD_REVIEWS_FILE overrides it
REVIEWS_FILE = Path(os.environ.get("TRFD_REVIEWS_FILE", DATA_DIR / "reviews.jsonl"))
HISTORY_DAYS = int(os.environ.get("TRFD_HISTORY_DAYS", "365"))  # scope exclusion 6

# Display name of each source for the dashboard
LABELS = {"reddit": "Reddit", "app_store": "App Store", "google_maps": "Google Maps"}
# Source names written by packages/ingestion. Yelp is collected by that package
# but is not one of the three sources in the scope statement (section 4.2), so
# its records are not loaded until a change request adds it.
# Node package source name to this package's name (Yelp is left out)
NODE_SOURCES = {"reddit": "reddit", "app-store": "app_store", "google-maps": "google_maps"}


def _load_sample(source):  # Sample records for one source, marked as sample data
    with open(SAMPLE_FILE, encoding="utf-8") as f:  # Open the sample JSON file
        # Copy each record of this source and mark it origin="sample"
        return [dict(r, origin="sample") for r in json.load(f) if r["source"] == source]


def _timestamp(value):  # Convert an ISO 8601 time to the stored UTC format
    """ISO 8601 string from the ingestion package -> UTC 'YYYY-MM-DDTHH:MM:SS'."""
    # Parse it; "Z" is rewritten as "+00:00" so fromisoformat accepts it
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo:  # The time carries a UTC offset
        # Convert it to UTC, then drop the offset
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    # Text such as 2026-11-25T14:30:00 sorts in time order
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def _from_ingestion(rec):  # Convert one ingestion record to the pipeline's input shape
    """Raw record in the pipeline's input shape, or None if it can't be used."""
    # This package's source name, or None for Yelp and unknown sources
    source = NODE_SOURCES.get(rec.get("source"))
    # Google Places records are collection markers without review text, because
    # Google's terms forbid storing review content (see packages/ingestion).
    # Skip other sources and records that are not reviews
    if not source or rec.get("recordType", "review") != "review":
        return None  # Not usable
    # Trimmed title and body text, "" when missing
    title, body = (rec.get("title") or "").strip(), (rec.get("text") or "").strip()
    # A title without end punctuation, followed by a body
    if title and body and title[-1] not in ".!?":
        title += "."  # Add a full stop so the title reads as its own sentence
    text = " ".join(p for p in (title, body) if p)  # Title and body joined into one text
    # Publication time, else the time it was collected
    stamp = rec.get("publishedAt") or rec.get("collectedAt")
    if not text or not stamp:  # Nothing to analyse, or no date
        return None  # Not usable
    try:  # The timestamp may be malformed
        posted_at = _timestamp(stamp)  # Normalize it to UTC text
    except ValueError:  # Not a valid ISO 8601 time
        return None  # Skip the record
    # Pipeline input; author names are not copied (TR9)
    raw = {"source": source, "text": text, "posted_at": posted_at, "origin": "live"}
    # The record was collected for one specific station
    if rec.get("locationSpecific") and rec.get("locationName"):
        raw["location_hint"] = rec["locationName"]  # Pass the station name on to the tagging step
    return raw  # The usable record


def load_live(path=None, now=None):  # Read live records from the ingestion file, grouped by source
    """{source: [raw records]} from the ingestion JSONL file, last 12 months only."""
    live = {s: [] for s in SOURCES}  # Start with an empty list for every source
    path = Path(path or REVIEWS_FILE)  # The given file, else the default one
    if not path.exists():  # The ingestion package has not run yet
        return live  # So there is no live data
    # Oldest allowed time: now minus HISTORY_DAYS, in UTC
    cutoff = ((now or datetime.now(timezone.utc)).replace(tzinfo=None)
              # Same text format as posted_at, so strings compare as times
              - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    with open(path, encoding="utf-8") as f:  # Read the JSONL file
        for line in f:  # One JSON record per line
            try:  # A line may be cut off or corrupt
                # Convert non-empty lines; blank lines give None
                raw = _from_ingestion(json.loads(line)) if line.strip() else None
            except json.JSONDecodeError:  # Invalid JSON
                raw = None  # Ignore that line
            if raw and raw["posted_at"] >= cutoff:  # Usable and posted within the history window
                live[raw["source"]].append(raw)  # File it under its source
    return live  # {source: [records]}


def collect(enabled=None, path=None):  # Gather records from every enabled source
    """Raw records from every enabled source, plus each source's mode:
    'live' (from the ingestion file), 'sample' (fallback) or 'disabled'."""
    enabled = SOURCES if enabled is None else enabled  # By default every source is enabled
    live = load_live(path)  # Live records from the ingestion file
    records, status = [], {}  # All records together, and each source's status
    for source in SOURCES:  # Reddit, App Store and Google Maps in turn
        if source not in enabled:  # An administrator switched this source off
            # Report it as disabled with no records
            status[source] = {"mode": "disabled", "records": 0}
            continue  # Go to the next source
        # Live records when there are any, else the sample (exclusion 10)
        items = live[source] or _load_sample(source)
        # Record whether live or sample data was used
        status[source] = {"mode": "live" if live[source] else "sample",
                          "records": len(items)}  # and how many records that gave
        records += items  # Add them to the combined list
    return records, status  # All raw records plus the status of each source


def collect_all(enabled=None, path=None):  # Records only, without the status
    return collect(enabled, path)[0]  # First element of the (records, status) pair
