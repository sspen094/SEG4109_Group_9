"""Data access layer: SQLite persistence for feedback, staff overrides,
settings, user accounts and the collection run log."""
import hashlib  # Hashes text into fingerprints that detect duplicates
import os  # Environment variables
import re  # Strips punctuation before fingerprinting
import sqlite3  # Built-in SQLite database driver
from datetime import date, datetime, timedelta  # Dates for filters, trend charts and the run log

# Salted password hashing from Flask's toolkit
from werkzeug.security import check_password_hash, generate_password_hash

from trfd import tagging  # Route and station lists, used by validation and re-tagging

# Database file path; the TRFD_DB variable overrides it
DEFAULT_DB = os.environ.get("TRFD_DB", "trfd.db")

# SQL run on every connect; CREATE TABLE IF NOT EXISTS only acts when a table is missing.
# Line by line, the string below defines these tables and columns:
# feedback: one row per stored feedback item
#   id: unique row number, assigned automatically
#   source: the platform (reddit, app_store or google_maps)
#   posted_at: when it was posted, as UTC text YYYY-MM-DDTHH:MM:SS
#   text: the feedback text, with personal data already removed (TR9)
#   sentiment: negative, neutral or positive
#   confidence: how sure the engine was, 0 to 1 (1.0 after a staff override)
#   route: route id, or NULL when no route was found
#   stop: station name, or NULL when no station was found
#   category: issue category, such as delays or safety
#   needs_review: 1 while the item waits in the manual tagging queue (TR4)
#   fingerprint: hash of the text, used to skip duplicates
#   origin: 'live' for collected items, 'sample' for the demo dataset (the default)
# override_log: one row per staff change, kept for retraining (TR5)
#   id: unique row number, assigned automatically
#   feedback_id: the item that was changed (must exist in feedback)
#   field: which column was changed
#   old_value: the value before the change
#   new_value: the value after the change
#   changed_at: when, filled in by SQLite with the current UTC time
#   changed_by: username of the staff member who made the change
# settings: administrator settings stored as key and value pairs
#   key: setting name, unique
#   value: the setting, stored as text
# users: dashboard accounts (TR6)
#   id: unique row number, assigned automatically
#   username: login name, unique
#   password_hash: salted hash; the password itself is never stored
#   role: executive, staff or admin
# runs: the collection run log shown on the Admin page
#   id: unique row number, assigned automatically
#   kind: nightly or manual
#   started_at: when the run started
#   finished_at: when it ended (NULL while it is still running)
#   status: running, ok or failed
#   stored: number of new items saved
#   alerts: number of alerts raised
#   message: the run summary, or the error when it failed
SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,
    posted_at    TEXT NOT NULL,
    text         TEXT NOT NULL,
    sentiment    TEXT NOT NULL,
    confidence   REAL NOT NULL,
    route        TEXT,
    stop         TEXT,
    category     TEXT NOT NULL,
    needs_review INTEGER NOT NULL,
    fingerprint  TEXT,
    origin       TEXT NOT NULL DEFAULT 'sample'
);
CREATE TABLE IF NOT EXISTS override_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    feedback_id INTEGER NOT NULL REFERENCES feedback(id),
    field       TEXT NOT NULL,
    old_value   TEXT,
    new_value   TEXT,
    changed_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    changed_by  TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running',
    stored      INTEGER,
    alerts      INTEGER,
    message     TEXT
);
"""  # End of the table definitions
# Indexes, created after _migrate() so the fingerprint column always exists:
#   feedback_fingerprint: unique, so the same text is never stored twice
#   feedback_posted_at: speeds up date filters and sorting by date
#   feedback_route: speeds up filtering and grouping by route
INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS feedback_fingerprint ON feedback(fingerprint);
CREATE INDEX IF NOT EXISTS feedback_posted_at ON feedback(posted_at);
CREATE INDEX IF NOT EXISTS feedback_route ON feedback(route);
"""  # End of the index definitions
# Columns the dashboard filters on; a fixed list, so safe to put in SQL
FILTERS = ("source", "sentiment", "route", "stop", "category")
EDITABLE = ("sentiment", "route", "stop", "category")  # Columns staff may override (TR5)
SENTIMENTS = ("negative", "neutral", "positive")  # Sentiment labels, from worst to best
ROLES = ("executive", "staff", "admin")  # Roles, from least to most access (TR6)
SOURCES = ("reddit", "app_store", "google_maps")  # The three in-scope sources

DEFAULT_DEMO_PASSWORD = "trfd-demo"  # Published demo password, accepted for the demo only
# TRFD_DEMO_PASSWORD replaces it
DEMO_PASSWORD = os.environ.get("TRFD_DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
DEFAULT_SETTINGS = {  # Values used until an administrator saves new ones
    # Negative items per route that raise an alert
    "alert_threshold": os.environ.get("TRFD_ALERT_THRESHOLD", "3"),
    "alert_window_days": "30",  # Alerts count the last 30 days of feedback
    "sources_enabled": ",".join(SOURCES),  # Every source is on by default
}  # End of the defaults


def connect(db_path=None):  # Open the database and make sure it is ready to use
    # Wait up to 10 s if another process holds a lock
    conn = sqlite3.connect(db_path or DEFAULT_DB, timeout=10)
    conn.row_factory = sqlite3.Row  # Rows can be read by column name
    conn.executescript(SCHEMA)  # Create any missing tables
    _migrate(conn)  # Add columns that older databases lack
    conn.executescript(INDEXES)  # Then create any missing indexes
    _seed_users(conn)  # Demo accounts on a new database
    return conn  # Ready to use


def _columns(conn, table):  # Column names of one table
    # PRAGMA table_info gives one row per column; field 1 is its name
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn):  # Bring an older database up to the current schema
    """Upgrade databases created by the first prototype (Lab 8)."""
    # A database from before de-duplication was added
    if "fingerprint" not in _columns(conn, "feedback"):
        # The first prototype rebuilt this table from the sample data on every
        # cycle, so the old rows are regenerated by the next cycle.
        conn.execute("DELETE FROM feedback")  # Clear the old rows; the next cycle rebuilds them
        # Add the fingerprint column
        conn.execute("ALTER TABLE feedback ADD COLUMN fingerprint TEXT")
    # A database from before live collection was added
    if "origin" not in _columns(conn, "feedback"):
        # Add origin; existing rows count as sample data
        conn.execute("ALTER TABLE feedback ADD COLUMN origin TEXT NOT NULL DEFAULT 'sample'")
    # A database from before user accounts were added
    if "changed_by" not in _columns(conn, "override_log"):
        # Record who made each override
        conn.execute("ALTER TABLE override_log ADD COLUMN changed_by TEXT")
    conn.commit()  # Save the changes


def now():  # Current local time as text, for the run log
    return datetime.now().isoformat(timespec="seconds")  # For example 2026-11-25T02:00:00


def fingerprint(text):  # Hash that matches the same text despite case and punctuation
    # Keep only lower-case letters and digits, then hash with SHA-256
    return hashlib.sha256(re.sub(r"[^a-z0-9]", "", text.lower()).encode()).hexdigest()


# ---- Feedback ----------------------------------------------------------------

def save(conn, records):  # Store new records; returns how many were new
    """Insert new records. Items already stored (same text fingerprint) are
    skipped, so staff overrides survive later collection cycles."""
    before = conn.total_changes  # Number of changes made on this connection so far
    conn.executemany(  # Run the INSERT once per record
        # OR IGNORE skips a row whose fingerprint is already stored
        "INSERT OR IGNORE INTO feedback (source, posted_at, text, sentiment, confidence,"
        # The remaining columns, then the named placeholders
        " route, stop, category, needs_review, fingerprint, origin) VALUES (:source,"
        # Values are bound by name from each record dict
        " :posted_at, :text, :sentiment, :confidence, :route, :stop, :category,"
        " :needs_review, :fingerprint, :origin)",  # The last placeholders
        # Each record plus its fingerprint and origin ("sample" by default)
        [dict(r, fingerprint=fingerprint(r["text"]), origin=r.get("origin", "sample"))
         for r in records])  # One dict per record
    conn.commit()  # Save
    return conn.total_changes - before  # Rows actually inserted by this call


# Delete a source's sample items, except those in keep
def remove_sample(conn, source, keep=frozenset()):
    """Remove a source's sample-dataset items except those whose fingerprint is
    in keep: all of them once live data replaces the source, or the ones no
    longer in the sample file. Returns the number of items removed."""
    stale = [r["id"] for r in conn.execute(  # Ids of the sample items to remove
        # This source's sample items
        "SELECT id, fingerprint FROM feedback WHERE source = ? AND origin = 'sample'",
        (source,)) if r["fingerprint"] not in keep]  # Keep items whose fingerprint is in keep
    for item_id in stale:  # Each item to remove
        # Its override history first (it refers to the item)
        conn.execute("DELETE FROM override_log WHERE feedback_id = ?", (item_id,))
        conn.execute("DELETE FROM feedback WHERE id = ?", (item_id,))  # Then the item itself
    conn.commit()  # Save
    return len(stale)  # Number of items removed


def retag(conn):  # Re-tag stored items after the route or station lists change
    """Re-run tagging on items staff have not changed, so stored tags follow a
    new route and station list (a newer GTFS feed). The stored station is
    passed as a hint, because collector hints themselves are not stored."""
    # Items staff already changed; their tags are left alone
    touched = {r[0] for r in conn.execute("SELECT DISTINCT feedback_id FROM override_log")}
    changed = 0  # Items whose tags changed
    # Every stored item, fetched first because rows are updated in the loop
    for r in conn.execute("SELECT * FROM feedback").fetchall():
        if r["id"] in touched:  # Staff decided this item's tags
            continue  # Skip it
        # Tag the text again, with the stored station as the hint
        tags = tagging.tag(r["text"], f"{r['stop']} station" if r["stop"] else None,
                           r["source"])  # The source matters for app store reviews
        # The new tag values, in column order
        new = (tags["route"], tags["stop"], tags["category"], int(tags["needs_review"]))
        if new != (r["route"], r["stop"], r["category"], r["needs_review"]):  # Something changed
            # Write the new tags
            conn.execute("UPDATE feedback SET route = ?, stop = ?, category = ?,"
                         # Bind the four values, then the id
                         " needs_review = ? WHERE id = ?", (*new, r["id"]))
            changed += 1  # Count it
    conn.commit()  # Save
    return changed  # Number of items re-tagged


def _where(filters, *extra):  # Build the WHERE clause for the dashboard filters
    """WHERE clause for the dashboard filters plus fixed extra conditions."""
    clauses, params = list(extra), []  # Fixed conditions first, and the values to bind
    for key in FILTERS:  # Each simple equality filter
        if filters.get(key):  # This filter was set
            clauses.append(f"{key} = ?")  # Column name from the fixed list; the value is bound
            params.append(filters[key])  # The value, passed as a parameter
    if filters.get("needs_review"):  # Only the manual queue
        clauses.append("needs_review = 1")  # Items waiting for review
    if filters.get("q"):  # A text search
        clauses.append("text LIKE ?")  # Substring match on the text
        params.append(f"%{filters['q']}%")  # % wildcards on both sides of the search text
    # A positive whole number of days
    if str(filters.get("days") or "").isdigit() and int(filters["days"]) > 0:
        since = datetime.now() - timedelta(days=int(filters["days"]))  # Start of that period
        clauses.append("posted_at >= ?")  # Only items posted since then
        params.append(since.strftime("%Y-%m-%dT%H:%M:%S"))  # Same text format as posted_at
    # " WHERE a AND b", or "" when there are no conditions
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def query(conn, limit=None, **filters):  # Feedback rows matching the filters, newest first
    where, params = _where(filters)  # WHERE clause and its values
    # Newest first; the id breaks ties
    sql = f"SELECT * FROM feedback{where} ORDER BY posted_at DESC, id DESC"
    if limit:  # A row limit was given
        sql += f" LIMIT {int(limit)}"  # int() makes sure only a number goes into the SQL
    return [dict(r) for r in conn.execute(sql, params)]  # Rows as dicts


def count(conn, **filters):  # Number of items matching the filters
    where, params = _where(filters)  # WHERE clause and its values
    # The single COUNT(*) value
    return conn.execute(f"SELECT COUNT(*) FROM feedback{where}", params).fetchone()[0]


def get(conn, feedback_id):  # One item by id, or None
    # Look it up by primary key
    row = conn.execute("SELECT * FROM feedback WHERE id = ?", (feedback_id,)).fetchone()
    return dict(row) if row else None  # A dict, or None when it does not exist


def history(conn, feedback_id):  # Override history of one item, newest first
    rows = conn.execute(  # Every change made to this item
        # Newest change first
        "SELECT * FROM override_log WHERE feedback_id = ? ORDER BY id DESC", (feedback_id,))
    return [dict(r) for r in rows]  # As dicts


def hotspots(conn, **filters):  # Negative item counts per route and issue category
    """Negative feedback grouped by route and issue category, worst first."""
    # Only negative items that have a route
    where, params = _where(filters, "sentiment = 'negative'", "route IS NOT NULL")
    rows = conn.execute(  # Count them per route and category
        # Group columns and the count
        f"SELECT route, category, COUNT(*) AS negative FROM feedback{where}"
        " GROUP BY route, category ORDER BY negative DESC, route", params)  # Highest counts first
    return [dict(r) for r in rows]  # As dicts


def stop_hotspots(conn, **filters):  # Map data for every station
    """Every stop with coordinates, with its total and negative item counts."""
    where, params = _where(filters, "stop IS NOT NULL")  # Only items tagged to a station
    rows = conn.execute(  # Count them per station
        # Total items and negative ones (a true comparison adds 1)
        f"SELECT stop, COUNT(*) AS total, SUM(sentiment = 'negative') AS negative"
        f" FROM feedback{where} GROUP BY stop", params)  # One row per station
    counts = {r["stop"]: dict(r) for r in rows}  # Station name to its counts
    out = []  # Map points
    for s in tagging.STOPS:  # Every known station
        if not (s.get("lat") and s.get("lon")):  # No coordinates in the station list
            continue  # Skip it: it cannot be drawn on the map
        c = counts.get(s["stop_name"], {})  # Its counts, or none
        # Station name and its single line, if any
        out.append({"stop": s["stop_name"], "route": s["route_id"] or None,
                    "lines": (s.get("lines") or "").split(),  # Every line serving it
                    "lat": float(s["lat"]), "lon": float(s["lon"]),  # Coordinates as numbers
                    # Counts, 0 when it has no feedback
                    "total": c.get("total", 0), "negative": c.get("negative") or 0})
    return out  # One point per station


def summary(conn, **filters):  # Totals for the overview tiles
    where, params = _where(filters)  # WHERE clause and its values
    rows = conn.execute(  # Count per sentiment
        # One row per label
        f"SELECT sentiment, COUNT(*) AS n FROM feedback{where} GROUP BY sentiment", params)
    # Every label starts at 0, then the real counts are merged in
    counts = dict.fromkeys(SENTIMENTS, 0) | {r["sentiment"]: r["n"] for r in rows}
    counts["total"] = sum(counts[s] for s in SENTIMENTS)  # Sum of the three labels
    # Items in the manual queue, with the same filters
    counts["review_queue"] = count(conn, **dict(filters, needs_review=True))
    return counts  # Counts by label, the total and the queue size


def trend(conn, **filters):  # Sentiment counts over time for the trend chart
    """Sentiment counts per week, or per month when the data spans over 120 days.
    Empty periods are kept so the time axis has no gaps."""
    where, params = _where(filters)  # WHERE clause and its values
    first, last = conn.execute(  # Date range of the matching items
        # Oldest and newest posted_at
        f"SELECT MIN(posted_at), MAX(posted_at) FROM feedback{where}", params).fetchone()
    if not first:  # No matching items
        return {"granularity": "week", "periods": [],  # Return an empty chart
                "series": {s: [] for s in SENTIMENTS}}  # An empty list for each label
    # Keep only the date part of each
    first, last = date.fromisoformat(first[:10]), date.fromisoformat(last[:10])
    monthly = (last - first).days > 120  # Ranges over 120 days are grouped by month
    if monthly:  # Monthly periods
        # SQL that gives the first day of the item's month
        bucket = "strftime('%Y-%m-01', posted_at)"
        periods, d = [], first.replace(day=1)  # Start at the first month
        while d <= last:  # Until the last month
            periods.append(d.isoformat())  # Add this month
            # Jump into the next month, then back to its first day
            d = (d + timedelta(days=32)).replace(day=1)
    else:  # Weekly periods
        bucket = "date(posted_at, '-6 days', 'weekday 1')"  # Monday of the week
        # Start at the Monday of the first week
        periods, d = [], first - timedelta(days=first.weekday())
        while d <= last:  # Until the last week
            periods.append(d.isoformat())  # Add this week
            d += timedelta(days=7)  # Next Monday
    index = {p: i for i, p in enumerate(periods)}  # Period to its position on the time axis
    series = {s: [0] * len(periods) for s in SENTIMENTS}  # Zero counts for every period and label
    rows = conn.execute(  # Count per period and label
        # bucket is one of the two constant strings above
        f"SELECT {bucket} AS period, sentiment, COUNT(*) AS n FROM feedback{where}"
        " GROUP BY period, sentiment", params)  # One row per period and label
    for r in rows:  # Each count
        if r["period"] in index and r["sentiment"] in series:  # A known period and label
            series[r["sentiment"]][index[r["period"]]] = r["n"]  # Fill in the count
    # Chart data: the granularity and the time axis
    return {"granularity": "month" if monthly else "week", "periods": periods,
            "series": series}  # Counts for each label, one per period


def by_route(conn, limit=12, **filters):  # Routes with the most negative feedback
    where, params = _where(filters, "route IS NOT NULL")  # Only items that have a route
    rows = conn.execute(  # Counts per route
        # Negative items per route (a true comparison adds 1)
        f"SELECT route, SUM(sentiment = 'negative') AS negative,"
        # Neutral and positive items per route
        f" SUM(sentiment = 'neutral') AS neutral, SUM(sentiment = 'positive') AS positive,"
        f" COUNT(*) AS total FROM feedback{where} GROUP BY route"  # Total items per route
        # Worst first, at most limit routes (forced to an integer)
        f" ORDER BY negative DESC, total DESC LIMIT {int(limit)}", params)
    # Add each route's display name
    return [dict(r, name=tagging.ROUTE_NAMES.get(r["route"], f"Route {r['route']}"))
            for r in rows]  # One dict per row


def by_category(conn, **filters):  # Negative and total counts per issue category
    where, params = _where(filters)  # WHERE clause and its values
    rows = conn.execute(  # Count per category
        # Negative and total items
        f"SELECT category, SUM(sentiment = 'negative') AS negative, COUNT(*) AS total"
        # Most negative first
        f" FROM feedback{where} GROUP BY category ORDER BY negative DESC, total DESC",
        params)  # Values for the WHERE clause
    return [dict(r) for r in rows]  # As dicts


def validate(changes):  # Check a staff override before it is applied
    """Check a staff override. Returns the editable fields with blank route or
    stop turned into None; raises ValueError for a value outside the lists."""
    # Allowed values for each editable field
    allowed = {"sentiment": set(SENTIMENTS), "category": set(tagging.CATEGORIES),
               # Routes and stations come from the reference lists
               "route": tagging.ROUTE_IDS, "stop": set(tagging.STOP_NAMES)}
    clean = {}  # Checked values
    for field in EDITABLE:  # Each editable field
        if field not in changes:  # Not part of this override
            continue  # Skip it
        value = changes[field]  # The new value
        if value is not None and not isinstance(value, str):  # Only text or null is accepted
            raise ValueError(f"{field} must be text")  # Reject numbers, lists and so on
        value = (value or "").strip() or None  # Trim spaces; a blank value becomes None
        if value is None and field in ("route", "stop"):  # Route and stop may be cleared
            clean[field] = None  # Store NULL
        elif value not in allowed[field]:  # Not a known value
            raise ValueError(f"Unknown {field}: {value}")  # Reject it
        else:  # A valid value
            clean[field] = value  # Keep it
    return clean  # Only checked, editable fields


def override(conn, feedback_id, changes, user=None):  # Apply a staff change and log it
    """Apply a staff override and keep the old value for later retraining.
    Saving marks the item as reviewed, which takes it out of the manual queue."""
    row = get(conn, feedback_id)  # Current values of the item
    if row is None:  # No such item
        return None  # The caller answers 404
    # Each checked change (raises ValueError if one is invalid)
    for field, value in validate(changes).items():
        if value == row[field]:  # Unchanged
            continue  # Nothing to log
        conn.execute(  # Log the change first
            # Item, field, old and new value, and who changed it
            "INSERT INTO override_log (feedback_id, field, old_value, new_value, changed_by)"
            # Values bound as parameters
            " VALUES (?, ?, ?, ?, ?)", (feedback_id, field, row[field], value, user))
        # Apply it; field comes from the fixed EDITABLE list
        conn.execute(f"UPDATE feedback SET {field} = ? WHERE id = ?", (value, feedback_id))
        if field == "sentiment":  # a staff label is certain
            # Set the confidence to 1.0
            conn.execute("UPDATE feedback SET confidence = 1.0 WHERE id = ?", (feedback_id,))
    # Reviewed: take it out of the manual queue
    conn.execute("UPDATE feedback SET needs_review = 0 WHERE id = ?", (feedback_id,))
    conn.commit()  # Save everything together
    return get(conn, feedback_id)  # The updated item


# ---- Settings ----------------------------------------------------------------

def get_setting(conn, key):  # One setting, or its default
    # The saved value, if any
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else DEFAULT_SETTINGS.get(key)  # Fall back to the default


def set_setting(conn, key, value):  # Save one setting
    conn.execute(  # Insert, or update when the key already exists
        "INSERT INTO settings (key, value) VALUES (?, ?)"  # Insert a new row
        # On a duplicate key, overwrite the value; stored as text
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
    conn.commit()  # Save


def enabled_sources(conn):  # Sources an administrator has switched on
    value = get_setting(conn, "sources_enabled") or ""  # Comma-separated source names
    return [s for s in value.split(",") if s in SOURCES]  # Only known source names


# ---- Users (TR6) ---------------------------------------------------------------

def _seed_users(conn):  # Create the demo accounts on a new database
    """Create one demo account per role on a new database."""
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():  # Users already exist
        return  # Do nothing
    for role in ROLES:  # One account per role
        create_user(conn, role, DEMO_PASSWORD, role)  # The username is the role name


def create_user(conn, username, password, role):  # Add a dashboard account
    username = (username or "").strip()  # Trim spaces
    if not username or not password:  # Both fields are required
        raise ValueError("Username and password are required.")  # Shown on the Admin page
    if role not in ROLES:  # An unknown role
        raise ValueError(f"Unknown role: {role}")  # Reject it
    try:  # The name may already be taken
        conn.execute(  # Insert the account
            # Only the hash is stored, never the password
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), role))  # Salted hash of the password
    except sqlite3.IntegrityError:  # The UNIQUE username rule was broken
        # A friendly error, without the database traceback
        raise ValueError(f"User {username} already exists.") from None
    conn.commit()  # Save


def authenticate(conn, username, password):  # Check a login; returns the user or None
    # The account, if it exists
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    # The account exists and the password matches its hash
    if row and check_password_hash(row["password_hash"], password or ""):
        # The user, without the password hash
        return {"id": row["id"], "username": row["username"], "role": row["role"]}
    return None  # Wrong username or password


def get_user(conn, user_id):  # One user by id, or None
    row = conn.execute(  # Look the user up
        # The hash is never selected here
        "SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None  # A dict, or None


def list_users(conn):  # Every user, in name order
    return [dict(r) for r in conn.execute(  # As dicts
        "SELECT id, username, role FROM users ORDER BY username")]  # Without the password hashes


def delete_user(conn, user_id):  # Remove an account
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))  # Delete it by id
    conn.commit()  # Save


# ---- Collection run log (TR1, TR8, acceptance criterion 1) ----------------------

def start_run(conn, kind, started_at=None):  # Log the start of a collection run
    cur = conn.execute(  # Insert the run
        # Kind and start time; status defaults to running
        "INSERT INTO runs (kind, started_at) VALUES (?, ?)", (kind, started_at or now()))
    conn.commit()  # Save
    return cur.lastrowid  # Id of the new run


def finish_run(conn, run_id, status, stored=0, alerts=0, message=""):  # Log the end of a run
    conn.execute(  # Update the run
        # End time, status, counts and message
        "UPDATE runs SET finished_at = ?, status = ?, stored = ?, alerts = ?, message = ?"
        # Values in the order of the placeholders
        " WHERE id = ?", (now(), status, stored, alerts, message, run_id))
    conn.commit()  # Save


def recent_runs(conn, limit=10):  # The latest runs, for the Admin page
    return [dict(r) for r in conn.execute(  # As dicts
        "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]  # Newest first, at most limit


def last_successful_run(conn):  # When the last successful run finished
    row = conn.execute(  # Look it up
        # Successful runs that have finished
        "SELECT finished_at FROM runs WHERE status = 'ok' AND finished_at IS NOT NULL"
        " ORDER BY finished_at DESC, id DESC LIMIT 1").fetchone()  # The most recent one
    return row[0] if row else None  # Its end time, or None


def finished_on_time(run):  # True when a run met the 06:00 deadline (TR8)
    """TR8: a nightly cycle must finish before 06:00 on the night it started."""
    end = run.get("finished_at") or ""  # End time text, "" while still running
    # Succeeded and ended on the day it started
    return (run.get("status") == "ok" and end[:10] == run["started_at"][:10]
            and end[11:16] < "06:00")  # The HH:MM part is before 06:00


def nightly_streak(conn):  # Count consecutive good nights up to the latest
    """Consecutive nights, up to the latest, with a successful on-time nightly
    cycle (a retry on the same night counts)."""
    nights = {}  # Date to whether that night had an on-time success
    for r in conn.execute("SELECT * FROM runs WHERE kind = 'nightly'"):  # Every nightly run
        day = r["started_at"][:10]  # The night it started
        # One good run, or a good retry, is enough for the night
        nights[day] = nights.get(day, False) or finished_on_time(dict(r))
    streak, expected = 0, None  # Nights counted, and the date expected next
    for day in sorted(nights, reverse=True):  # From the latest night backwards
        d = date.fromisoformat(day)  # As a date
        # A gap in the dates or a failed night
        if (expected is not None and d != expected) or not nights[day]:
            break  # A gap or a failure ends the streak
        streak += 1  # One more good night
        expected = d - timedelta(days=1)  # The previous day should come next
    return streak  # Number of consecutive good nights
