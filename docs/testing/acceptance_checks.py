#!/usr/bin/env python3
"""Runtime checks behind DYNAMIC_ANALYSIS.md (WBS 1.9.3, 1.9.4).

    .venv/Scripts/python docs/testing/acceptance_checks.py
    .venv/Scripts/python docs/testing/acceptance_checks.py --labels labels.csv

Builds a temporary database and a synthetic 12-month ingestion file, then
measures page load times over HTTP, cycle time, peak memory, tagging share,
access by role, hostile filter input and personal-data removal. It makes no
network calls and does not touch trfd.db or data/reviews.jsonl. With --labels
(columns text,label) it also measures sentiment agreement (TR3).
"""
import argparse  # Command-line options
import csv  # Reads the labelled validation set
import json  # Writes the synthetic ingestion file and reads the sample file
import logging  # Quiets the web server's request log
import os  # Environment variables
import random  # Synthetic data from a fixed seed
import re  # Finds the CSRF token in the login form
import statistics  # Median page time
import sys  # Import path and Python version
import tempfile  # Temporary working folder
import threading  # Runs the web server in the background
import time  # Timing
import tracemalloc  # Peak memory measurement
import urllib.request  # HTTP requests to the local server
from collections import Counter  # Counting labels and status codes
from datetime import datetime, timedelta, timezone  # Timestamps for the synthetic records
from http.cookiejar import CookieJar  # Keeps the login session cookie between requests
from pathlib import Path  # File paths
from urllib.parse import quote, urlencode  # URL-encode the probes and the form data

ROOT = Path(__file__).resolve().parents[2]  # Repository root, two folders up from this file
sys.path.insert(0, str(ROOT))  # So app and trfd can be imported
WORK = Path(tempfile.mkdtemp(prefix="trfd-checks-"))  # A fresh temporary folder for this run
os.environ["TRFD_DB"] = str(WORK / "checks.db")  # Use a throwaway database, never trfd.db
os.environ["TRFD_REVIEWS_FILE"] = str(WORK / "reviews.jsonl")  # Use a throwaway ingestion file too
os.environ.pop("TRFD_SCHEDULER", None)  # Never start the nightly scheduler here

# Imported only after the environment is set above, hence the noqa for E402
from werkzeug.serving import make_server  # noqa: E402

# The Flask app, which reads the variables set above
from app import app  # noqa: E402
# The TRFD modules the checks call directly
from trfd import collectors, pipeline, sentiment, store, tagging  # noqa: E402

logging.getLogger("werkzeug").setLevel(logging.ERROR)  # Hide the server's per-request log lines
ITEMS = 8760  # one item per hour for 12 months
ROLES = (None, "executive", "staff", "admin")  # Signed out, then each role
# Pages timed for TR7
PAGES = ("/", "/?days=365", "/feedback", "/feedback?route=1&sentiment=negative",
         # More pages, including the JSON API
         "/feedback?q=late", "/feedback/1", "/api/hotspots", "/api/feedback")

PII = [  # text, part that must not be stored, what it is
    ("Call me at 613-555-0142", "555-0142", "phone, dashes"),  # Phone number with dashes
    # Phone number with brackets and spaces
    ("Call me at (613) 555 0142", "555 0142", "phone, brackets and spaces"),
    ("Call me at 613.555.0142", "555.0142", "phone, dots"),  # Phone number with dots
    ("Write to jane.doe@example.com", "jane.doe", "email"),  # Email address
    ("Ask @transit_fan about the 88", "transit_fan", "@ handle"),  # @ handle
    ("Ask u/transit_fan about the 88", "transit_fan", "Reddit handle, u/name"),  # Reddit u/ handle
    # Reddit /u/ handle
    ("Ask /u/transit_fan about the 88", "transit_fan", "Reddit handle, /u/name"),
    # Profile link, /user/ form
    ("See reddit.com/user/transit_fan", "transit_fan", "profile link, /user/name"),
    # Profile link, /u/ form
    ("See https://www.reddit.com/u/transit_fan", "transit_fan", "profile link, /u/name"),
    # A person's name (the scrubber does not detect names)
    ("My driver Jean Tremblay on the 88 was rude", "Jean Tremblay", "person's name"),
]  # End of the cases
# SQL injection probes: always-true test, stacked DROP, comment, LIKE wildcard
HOSTILE = ("' OR '1'='1", "1; DROP TABLE feedback;--", "\"; --", "%' OR 1=1 --",
           # A UNION that tries to read the password hashes
           "x' UNION SELECT password_hash,1,1,1,1,1,1,1,1,1,1,1 FROM users--")


def heading(text):  # Print a Markdown section heading
    print(f"\n## {text}")  # A blank line, then "## title"


def synthetic_year():  # Write a year of fake records to the ingestion file
    """12 months of live-format records, in the shape the Node package writes."""
    rng = random.Random(4105)  # Fixed seed, so every run creates the same data
    # Phrases that mix complaints and praise
    words = ["late again", "packed", "dirty", "clean", "on time", "broken elevator",
             "rude driver", "friendly driver", "cancelled", "smooth ride"]  # More phrases
    now = datetime.now(timezone.utc)  # Current UTC time
    with open(WORK / "reviews.jsonl", "w", encoding="utf-8") as f:  # Write the ingestion file
        for i in range(ITEMS):  # One record per hour, going back a year
            # A random place: a route, a station, or no place at all
            place = rng.choice([f"The {rng.choice(tagging.ROUTES)['route_id']} bus",
                                # The station and no-place options
                                f"{rng.choice(tagging.STOP_NAMES)} station", "The bus"])
            f.write(json.dumps({  # One JSON line
                "id": f"check:{i}", "recordType": "review",  # Unique id; a review record
                # Random source, no title
                "source": rng.choice(["reddit", "app-store"]), "title": "",
                # Unique text, so nothing counts as a duplicate
                "text": f"{place} was {rng.choice(words)}, report {i}",
                # Posted i hours ago
                "publishedAt": (now - timedelta(hours=i)).isoformat()}) + "\n")


def check_cycle():  # TR8: cycle time, repeated cycles and memory
    heading(f"TR8: pipeline cycle on {ITEMS:,} live-format records (12 months)")  # Section heading
    synthetic_year()  # Create the year of data
    began = time.perf_counter()  # Start the timer
    stored, _ = pipeline.run_cycle()  # The first cycle stores everything
    # Report the count and the time
    print(f"first cycle: {stored:,} records stored in {time.perf_counter() - began:.2f} s")
    times = []  # Times of the repeated cycles
    for _ in range(5):  # Five more cycles
        began = time.perf_counter()  # Start the timer
        again, _ = pipeline.run_cycle()  # Same data again
        times.append(time.perf_counter() - began)  # Record the time
        assert again == 0, "a repeated cycle stored duplicates"  # Nothing new may be stored
    # Fastest and slowest repeat
    print(f"5 repeated cycles: 0 new records each, {min(times):.2f} to {max(times):.2f} s")
    tracemalloc.start()  # Start tracking memory
    pipeline.run_cycle()  # One more cycle
    peak = tracemalloc.get_traced_memory()[1]  # Peak bytes allocated
    tracemalloc.stop()  # Stop tracking
    print(f"peak Python memory in one cycle: {peak / 1e6:.0f} MB")  # Report it in MB
    conn = store.connect()  # Open the database
    # SQLite's own consistency check
    print("integrity_check:", conn.execute("PRAGMA integrity_check").fetchone()[0],
          # And the foreign key check, which should find no rows
          "| foreign_key_check rows:", len(conn.execute("PRAGMA foreign_key_check").fetchall()))
    conn.close()  # Close it


def check_pages(runs=20):  # TR7: page load times over real HTTP
    # Section heading
    heading(f"TR7: page load over HTTP with {ITEMS:,} records, {runs} requests per page")
    server = make_server("127.0.0.1", 0, app, threaded=True)  # A local server on any free port
    # Serve requests in the background
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"  # The server's address
    # A client that keeps cookies
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    form = browser.open(base + "/login").read().decode()  # Load the login form
    token = re.search(r'name="csrf" value="([^"]+)"', form).group(1)  # Read its CSRF token
    browser.open(base + "/login", urlencode({  # Sign in as an executive
        # The form fields, URL-encoded
        "username": "executive", "password": store.DEMO_PASSWORD, "csrf": token}).encode())
    # Markdown table header
    print("| Page | Median (ms) | Slowest (ms) | Size (KB) |\n| :--- | ---: | ---: | ---: |")
    for page in PAGES:  # Each page
        times, size = [], 0  # Times in ms, and the page size
        for _ in range(runs):  # Load it 20 times
            began = time.perf_counter()  # Start the timer
            size = len(browser.open(base + page).read())  # Load the whole page
            times.append(1000 * (time.perf_counter() - began))  # Time in milliseconds
        # One table row: median and slowest time
        print(f"| `{page}` | {statistics.median(times):.0f} | {max(times):.0f}"
              f" | {size / 1024:,.0f} |")  # Page size in KB
    server.shutdown()  # Stop the server


def check_tagging():  # Acceptance criterion 3: automatic tagging share
    # Section heading
    heading("Acceptance criterion 3: share of items tagged to a route or stop automatically")
    raw = json.loads(collectors.SAMPLE_FILE.read_text(encoding="utf-8"))  # The sample dataset
    records = pipeline.process(raw)  # Run the processing steps
    # Items whose category needs a location
    specific = [r for r in records if r["category"] not in tagging.SYSTEM_WIDE]
    # Of those, items with a route or a station
    located = sum(bool(r["route"] or r["stop"]) for r in specific)
    # The same count over all items
    everything = sum(bool(r["route"] or r["stop"]) for r in records)
    # Counts before and after the filters
    print(f"sample dataset: {len(raw)} raw, {len(records)} after the filters")
    # The percentage criterion 3 checks (target 70%)
    print(f"location-specific items: {located} of {len(specific)}"
          # The percentage, then the count over all items
          f" ({located / len(specific):.0%}) tagged; all items: {everything} of {len(records)}"
          f" ({everything / len(records):.0%})")  # Share over all items
    # How many items got each label
    print("sentiment labels:", dict(Counter(r["sentiment"] for r in records)))


def signed_in(role):  # A test client signed in as the given role
    client = app.test_client()  # Flask test client
    with client.session_transaction() as s:  # Edit its session
        s["csrf"] = "t"  # Known CSRF token
    if role:  # None means stay signed out
        # Sign in with the demo password
        client.post("/login", data={"username": role, "password": store.DEMO_PASSWORD,
                                    "csrf": "t"})  # The token
        with client.session_transaction() as s:  # Login starts a new session, which drops the token
            s["csrf"] = "t"  # Set the token again
    return client  # Ready to use


def check_roles():  # TR6: which role gets which response
    heading("TR6: response code by role")  # Section heading
    clients = [signed_in(role) for role in ROLES]  # One client per role
    requests = [("GET", path, None) for path in (  # Read requests
        # Health check, pages and the JSON API
        "/health", "/", "/feedback", "/feedback/1", "/admin", "/api/feedback",
        "/api/hotspots")]  # The last read request
    # Write requests: the retag form
    requests += [("POST", "/feedback/1", {"csrf": "t", "sentiment": "neutral", "route": "1",
                                          # The rest of the form fields
                                          "stop": "", "category": "delays"}),
                 ("POST", "/api/feedback/1/override", "json"),  # The JSON override
                 ("POST", "/admin/settings", {"csrf": "t"}),  # The settings form
                 ("POST", "/admin/users", {"csrf": "t"}),  # The add-user form
                 ("POST", "/admin/users/999/delete", {"csrf": "t"})]  # Deleting a user
    print("| Request | Signed out | executive | staff | admin |\n"  # Markdown table header
          "| :--- | :--- | :--- | :--- | :--- |")  # Column alignment row
    for method, path, data in requests:  # Each request
        row = []  # Results for this request
        for client in clients:  # Each role
            # JSON body or form data
            body = {"json": {"category": "delays"}} if data == "json" else {"data": data}
            response = client.open(path, method=method, **body)  # Send the request
            # Was it redirected to sign in?
            to_login = "/login" in response.headers.get("Location", "")
            # Record the result
            row.append("302 to sign in" if to_login else str(response.status_code))
        print(f"| {method} `{path}` | " + " | ".join(row) + " |")  # One table row


def check_hostile_input():  # SQL injection probes in every filter
    heading("Security: hostile filter values (SQL injection probes)")  # Section heading
    client = signed_in("staff")  # Staff can use every filter and the override API
    conn = store.connect()  # Open the database
    before = (store.count(conn), len(store.list_users(conn)))  # Row and user counts before
    probes = leaks = 0  # Counters
    for key in store.FILTERS + ("q", "days", "needs_review"):  # Every filter parameter
        for value in HOSTILE:  # Every probe
            for page in ("/", "/feedback", "/api/feedback"):  # Every page with filters
                response = client.get(f"{page}?{key}={quote(value)}")  # Send it, URL-encoded
                probes += 1  # Count it
                # An error, or a password hash in the page
                leaks += response.status_code != 200 or b"scrypt:" in response.data
    # Override API probes: record the status codes
    rejected = [client.post("/api/feedback/1/override", json={key: value}).status_code
                # Every editable field with every probe
                for key in store.EDITABLE for value in HOSTILE]
    after = (store.count(conn), len(store.list_users(conn)))  # Row and user counts after
    conn.close()  # Close the database
    # Report the results
    print(f"{probes} GET probes: {leaks} errors or leaks. {len(rejected)} override probes:"
          # Status code counts, and whether anything changed
          f" {dict(Counter(rejected))}. Rows and users unchanged: {before == after}")
    # Search for an injection string
    found = client.get("/api/feedback?q=" + quote("%' OR 1=1 --")).get_json()
    # It matches nothing, so it was treated as plain text
    print(f"injection in the text search returns {len(found)} items (treated as plain text)")


def check_pii():  # TR9: what the scrubber removes
    heading("TR9: personal data in the post text")  # Section heading
    print("| Text contains | Removed before storage |\n| :--- | :--- |")  # Markdown table header
    for text, secret, kind in PII:  # Each case
        # "yes" when the secret part is gone
        print(f"| {kind} | {'yes' if secret not in pipeline.scrub_pii(text) else '**no**'} |")


def check_sentiment(path):  # TR3: agreement with the team's labels
    heading("TR3: sentiment agreement with the labelled validation set")  # Section heading
    # The labelled CSV (a byte order mark is allowed)
    with open(path, encoding="utf-8-sig", newline="") as f:
        # Rows that have both text and a label
        rows = [r for r in csv.DictReader(f) if r.get("text") and r.get("label")]
    # Count each (team label, engine label) pair
    pairs = Counter((r["label"].strip().lower(), sentiment.score(r["text"])[0]) for r in rows)
    # Items where both labels agree
    agree = sum(n for (label, scored), n in pairs.items() if label == scored)
    # Agreement rate, against the 80% target
    print(f"{agree} of {len(rows)} items agree ({agree / len(rows):.1%}); target 80%")
    # Confusion table header
    print("| Team label | " + " | ".join(f"scored {s}" for s in store.SENTIMENTS) + " |\n"
          "| :--- | ---: | ---: | ---: |")  # Column alignment row
    for label in store.SENTIMENTS:  # One row per team label
        # How the engine scored those items
        print(f"| {label} | " + " | ".join(str(pairs[label, s]) for s in store.SENTIMENTS) + " |")


def main():  # Run every check in order
    # Command-line parser
    parser = argparse.ArgumentParser(description="TRFD runtime acceptance checks")
    # Optional labelled CSV
    parser.add_argument("--labels", help="CSV with columns text,label (TR3)")
    args = parser.parse_args()  # Read the options
    # Python version and run time
    print(f"Python {sys.version.split()[0]}, {datetime.now():%Y-%m-%d %H:%M}")
    check_cycle()  # TR8
    check_pages()  # TR7
    check_tagging()  # Acceptance criterion 3
    check_roles()  # TR6
    check_hostile_input()  # SQL injection probes
    check_pii()  # TR9
    if args.labels:  # A labelled file was given
        check_sentiment(args.labels)  # TR3


if __name__ == "__main__":  # Run as a script
    main()  # Start the checks
