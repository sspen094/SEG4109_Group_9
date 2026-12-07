"""Processing pipeline (pipes and filters).

collect -> normalize -> de-duplicate -> relevance filter -> PII scrub
        -> sentiment -> tagging -> store -> alerting

Run one pipeline cycle from the command line with:
    python -m trfd.pipeline
The nightly scheduler (trfd/scheduler.py) runs the Node ingestion package
first and then this cycle, finishing before 06:00 (TR8).
"""
import json  # Saves the source status as JSON text
import re  # Patterns for transit words and personal data

from trfd import alerts, collectors, sentiment, store, tagging  # The other pipeline stages

TRANSIT_TERMS = re.compile(  # Words that show a post is about transit (TR2)
    # Vehicles, stops, the O-Train, LRT and OC Transpo
    r"\b(bus|buses|route|stop|station|o-?train|lrt|train|transit|oc ?transpo|"
    # Fares, drivers, platforms and named lines; re.I ignores case
    r"presto|driver|platform|line \d|trillium|confederation|fares?)\b", re.I)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")  # An email address
# Reddit text may escape an underscore in a username (u/some\_rider).
PROFILE = re.compile(  # A Reddit profile link, with or without https://
    # Optional scheme and subdomain, reddit.com/u/ or /user/, then the name
    r"(?:https?://)?(?:\w{1,20}\.)?reddit\.com/u(?:ser)?/(?:\\?[A-Za-z0-9_-])+", re.I)
# u/name, /u/name or @name that is not part of a word or a URL
HANDLE = re.compile(r"(?<![\w/])(?:/?u/|@)(?:\\?[A-Za-z0-9_-]){2,}")
# A North American phone number, with optional +1 and brackets
PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")


def normalize(raw):  # Build the common record from one raw item
    """Unified feedback record. Only text, timestamp and source are kept;
    author names and profile fields are dropped here. A location hint from
    the collector is passed to the tagging step and is not stored."""
    record = {  # Only these fields are kept
        "source": raw["source"],  # Which platform the item came from
        # Text with runs of whitespace collapsed to one space
        "text": " ".join(raw["text"].split()),
        "posted_at": raw["posted_at"],  # When it was posted
    }  # End of the record
    if raw.get("location_hint"):  # The collector knew which station the item is about
        record["location_hint"] = raw["location_hint"]  # Kept only until the tagging step
    if raw.get("origin"):  # Whether it is live or sample data
        record["origin"] = raw["origin"]  # "live" or "sample" dataset
    return record  # The normalized record


fingerprint = store.fingerprint  # Same text fingerprint the store uses to spot duplicates


def deduplicate(records):  # Drop items whose text was already seen (TR1)
    seen, unique = set(), []  # Fingerprints seen so far, and the records kept
    for r in records:  # Each record in order
        fp = fingerprint(r["text"])  # Fingerprint of the text
        if fp not in seen:  # The first time this text appears
            seen.add(fp)  # Remember it
            unique.append(r)  # Keep the record
    return unique  # Records without duplicates


def is_transit_relevant(text):  # True when the text is about transit (TR2)
    # A transit word or a route number
    return bool(TRANSIT_TERMS.search(text) or tagging.resolve_route(text)
                or tagging.resolve_stop(text))  # or a station name


def scrub_pii(text):  # Remove personal data before storage (TR9)
    # Profile links first, so no half link is left behind
    text = PROFILE.sub("[user removed]", text)
    text = EMAIL.sub("[email removed]", text)  # Then email addresses
    text = HANDLE.sub("[user removed]", text)  # Then usernames such as u/name or @name
    return PHONE.sub("[phone removed]", text)  # Finally phone numbers


def process(raw_records):  # Run every processing step on the raw records
    # Normalize each record, then drop duplicates
    records = deduplicate([normalize(r) for r in raw_records])
    # App Store and Google Maps reviews are already about the agency's app or
    # stations; only Reddit posts from general subreddits need the filter.
    records = [r for r in records  # Keep App Store and Google Maps items,
               # and Reddit posts only when they are about transit
               if r["source"] != "reddit" or is_transit_relevant(r["text"])]
    out = []  # Processed records
    for r in records:  # Each kept record
        hint = r.pop("location_hint", None)  # Take the hint out so it is never stored
        r["text"] = scrub_pii(r["text"])  # Remove personal data from the text
        # Sentiment label and confidence score
        r["sentiment"], r["confidence"] = sentiment.score(r["text"])
        # Add route, stop, category and needs_review
        r.update(tagging.tag(r["text"], hint, r["source"]))
        out.append(r)  # Keep the processed record
    return out  # Records ready to store


def located_share(records):  # Percent of location-specific items tagged automatically
    """Share of location-specific items tagged to a route or stop without
    staff help (acceptance criterion 3 asks for at least 70%)."""
    # Items whose category needs a route or a station
    specific = [r for r in records if r["category"] not in tagging.SYSTEM_WIDE]
    if not specific:  # Nothing to measure
        return None  # No percentage
    # Percent of those items with a route or a station, rounded
    return round(100 * sum(1 for r in specific if r["route"] or r["stop"]) / len(specific))


# Run one full collection and processing cycle
def run_cycle(db_path=None, kind="manual", note="", started_at=None):
    """One pipeline cycle: collect, process, store new items, check alerts.
    Logged in the runs table; started_at is set when the Node ingestion step ran
    first. Returns (new records stored, alerts raised)."""
    conn = store.connect(db_path)  # Open the database
    run_id = store.start_run(conn, kind, started_at)  # Log the start of the run
    try:  # Any failure below is logged before it is raised again
        # Collect from the sources the administrator enabled
        raw, status = collectors.collect(store.enabled_sources(conn))
        records = process(raw)  # Normalize, filter, scrub, score and tag
        retagged = 0  # Items re-tagged in this run
        # The route or station lists changed since the last run
        if store.get_setting(conn, "reference_version") != tagging.REFERENCE_VERSION:
            retagged = store.retag(conn)  # Re-tag every stored item with the new lists
            # Remember the current version of the lists
            store.set_setting(conn, "reference_version", tagging.REFERENCE_VERSION)
        removed = 0  # Sample items removed in this run
        for source, info in status.items():  # Each source and its mode
            if info["mode"] == "live":  # live data replaces the sample items
                # Delete all of this source's sample items
                removed += store.remove_sample(conn, source)
            elif info["mode"] == "sample":  # keep in step with the sample file
                # Delete sample items that are no longer in the sample file,
                removed += store.remove_sample(conn, source, {
                    # Fingerprints of the records still in the sample file are kept
                    store.fingerprint(r["text"]) for r in records if r["source"] == source})
        stored = store.save(conn, records)  # Insert new items; returns how many were new
        # Save each source's mode for the Admin page
        store.set_setting(conn, "source_status", json.dumps(status))
        raised = alerts.check(conn)  # Routes over the alert threshold
        share = located_share(records)  # Auto-tagging percentage for this run
        message = "; ".join(p for p in (  # Build the run summary from its non-empty parts
            f"{len(records)} processed, {stored} new",  # Items processed and newly stored
            # Only when sample items were removed
            f"{removed} sample items removed or replaced" if removed else "",
            # Only when items were re-tagged
            f"{retagged} items re-tagged for new route and station lists" if retagged else "",
            # Only when there were location-specific items
            f"{share}% of location-specific items auto-tagged" if share is not None else "",
            note) if p)  # Optional note from the caller; empty parts are skipped
        # Log success with the counts and the summary
        store.finish_run(conn, run_id, "ok", stored, len(raised), message)
        return stored, raised  # New item count and the alerts raised
    except Exception as exc:  # Any failure
        # Log the failure with the error type and message
        store.finish_run(conn, run_id, "failed", message=f"{type(exc).__name__}: {exc}")
        raise  # Re-raise so the caller sees the failure
    finally:  # Runs whether the cycle succeeded or failed
        conn.close()  # Close the database connection


if __name__ == "__main__":  # Run as a script: python -m trfd.pipeline
    count, raised = run_cycle()  # One cycle with the default database
    print(f"Stored {count} new feedback records; {len(raised)} alert(s) raised.")  # Summary line
    for a in raised:  # Each alert raised
        # Show the route and its negative count
        print(f"  ALERT route {a['route']}: {a['negative']} negative items")
