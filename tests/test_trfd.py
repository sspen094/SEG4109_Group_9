"""Unit and integration tests for the TRFD prototype. Run with: python -m pytest"""
import json  # Writes and reads JSON test files
import sys  # Lets the tests import the project modules
import time  # Measures page load time (TR7)
import zipfile  # Builds a small fake GTFS feed
from datetime import datetime, timedelta, timezone  # Dates for the test records
from pathlib import Path  # Builds file paths

# Put the repository root first on the import path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Imported after the sys.path change, so flake8's E402 rule is silenced here
import pytest  # noqa: E402

# The modules under test, also imported after the sys.path change
from trfd import (alerts, collectors, gtfs, pipeline, scheduler, sentiment,  # noqa: E402
                  store, tagging)  # The last two modules under test


@pytest.fixture(autouse=True)  # Runs automatically around every test
# Point the live data file at a path that does not exist
def sample_data_only(tmp_path, monkeypatch):
    """Keep tests on the sample dataset even if data/reviews.jsonl exists locally."""
    # monkeypatch undoes this after each test
    monkeypatch.setattr(collectors, "REVIEWS_FILE", tmp_path / "no-live-data.jsonl")


# ---- Pipeline filters ------------------------------------------------------

def test_pii_scrubber_removes_handles_emails_and_phones():  # TR9: personal data is removed
    # A username, a phone number and an email address
    text = "u/someone says call 613-555-0142 or email a.b@example.com"
    clean = pipeline.scrub_pii(text)  # Scrub it
    # None of the personal data remains
    assert "someone" not in clean and "555" not in clean and "example.com" not in clean
    # Each one was replaced by a placeholder
    assert "[user removed]" in clean and "[phone removed]" in clean and "[email removed]" in clean


@pytest.mark.parametrize("text", [  # Run the next test once for each text below
    # Profile links with and without https://
    "See reddit.com/user/transit_fan", "See https://www.reddit.com/u/transit_fan/comments",
    # An upper-case link and a u/ mention
    "See HTTPS://old.reddit.com/User/transit_fan?sort=new", "Ask u/transit_fan",
    # /u/ and @ mentions, and an underscore escaped by Reddit
    "Ask /u/transit_fan", "Ask @transit_fan", r"Ask u/transit\_fan",
])  # End of the test texts
# Every form of username is removed
def test_pii_scrubber_removes_usernames_in_links_and_mentions(text):
    clean = pipeline.scrub_pii(text)  # Scrub the text
    # The name is gone and a placeholder is left
    assert "transit" not in clean and "fan" not in clean and "[user removed]" in clean


def test_pii_scrubber_keeps_links_that_name_no_user():  # Links without a username stay intact
    # A post link with no username in it
    link = "https://www.reddit.com/r/ottawa/comments/abc/late_bus"
    assert pipeline.scrub_pii(link) == link  # The link is unchanged


def test_normalize_drops_author():  # TR9: the author field is not kept
    # A raw record with an author and extra spaces
    raw = {"source": "reddit", "author": "x", "posted_at": "2026-11-01", "text": " a   b "}
    # Author dropped and spaces collapsed
    assert pipeline.normalize(raw) == {"source": "reddit", "posted_at": "2026-11-01", "text": "a b"}


def test_cross_source_duplicates_are_removed():  # TR1: duplicates are removed
    # The same text in different case and punctuation
    records = [{"text": "Hurdman is filthy."}, {"text": "hurdman is FILTHY!"}]
    assert len(pipeline.deduplicate(records)) == 1  # Only one is kept


def test_off_topic_posts_are_filtered():  # TR2: the relevance filter
    # A brunch question is off topic
    assert not pipeline.is_transit_relevant("Anyone know good brunch spots near the Glebe?")
    assert pipeline.is_transit_relevant("The 97 bus was late")  # A bus complaint is on topic


# ---- Sentiment engine ------------------------------------------------------

@pytest.mark.parametrize("text, expected", [  # Each text and the label it should get
    ("Blair station is clean and the staff were helpful.", "positive"),  # Praise
    ("Driver on the 88 was rude.", "negative"),  # Complaint
    ("The platform is not clean.", "negative"),  # Negated praise
    ("Thanks LRT for being late again.", "negative"),  # sarcasm
    ("The 88 is never late.", "positive"),  # Negated complaint
    ("App is fine I guess.", "neutral"),  # No sentiment words at all
])  # End of the cases
def test_sentiment_labels(text, expected):  # Each text gets the expected label
    label, confidence = sentiment.score(text)  # Score the text
    assert label == expected  # The right label
    assert 0 < confidence <= 0.95  # Confidence within its allowed range


# ---- Tagging module --------------------------------------------------------

@pytest.mark.parametrize("text, route", [  # Each text and the route it should resolve to
    ("The 88 was a ghost bus", "88"),  # "the 88"
    ("Route 61 was packed", "61"),  # "Route 61"
    ("Thanks LRT", "1"),  # The LRT alias for Line 1
    ("Trillium Line is quick", "2"),  # The Trillium alias for Line 2
    ("Line 4 to the airport was empty", "4"),  # "Line 4"
    ("The R1 shuttle skipped Hurdman", "R1"),  # A lettered replacement bus
    ("waited 30 minutes", None),  # A duration, not a route
    ("the 20 minute wait again", None),  # "the 20" followed by a unit
    ("caught the 7:15 bus", None),  # A time, not a route
    ("The 97 was retired in 2025", None),  # not in the current GTFS feed
])  # End of the cases
def test_route_resolution(text, route):  # TR4: route resolution
    assert tagging.resolve_route(text) == route  # Matches the expected route


def test_reference_data_covers_the_whole_network():  # The route and station lists are complete
    # All three train lines and over 150 routes
    assert {"1", "2", "4"} <= tagging.ROUTE_IDS and len(tagging.ROUTES) > 150
    assert tagging.ROUTE_NAMES["4"] == "O-Train Line 4"  # Display name of a train line
    # Over 50 stations, each with aliases and coordinates
    assert len(tagging.STOPS) > 50 and all(s["aliases"] and s["lat"] for s in tagging.STOPS)
    # A Line 1 station gives Line 1
    assert tagging.tag("The escalator at Pimisi is broken")["route"] == "1"
    # A Line 4 station gives Line 4
    assert tagging.tag("Uplands station platform was icy")["route"] == "4"
    bayview = tagging.tag("Bayview station was packed")  # served by Lines 1 and 2
    # Two lines serve it, so there is no single route
    assert bayview["stop"] == "Bayview" and bayview["route"] is None
    assert not bayview["needs_review"]  # The station is enough; no manual review needed
    # A curly apostrophe still matches
    assert tagging.resolve_stop("Stuck at Tunney’s again") == "Tunney's Pasture"


def test_gtfs_loader_builds_routes_and_stations(tmp_path):  # TR4: build the lists from a GTFS feed
    def table(header, *rows):  # Helper: CSV text from a header and rows
        return "\n".join((header,) + rows) + "\n"  # One line each, ending with a newline

    feed = tmp_path / "feed.zip"  # Path of the fake feed
    with zipfile.ZipFile(feed, "w") as z:  # Create the zip file
        z.writestr("routes.txt", table(  # Four routes
            "route_id,route_short_name,route_long_name,route_type",  # GTFS column names
            # Lines 1 and 2 (type 0 is light rail)
            "1-373,1,Blair <> Tunney's Pasture,0", "2-354,2,Bayview <> Limebank,0",
            # A lettered bus and a numbered bus (type 3 is bus)
            "R1,R1,Tunney's Pasture <> Blair,3", "88,88,Hurdman <> Bayshore,3"))
        z.writestr("stops.txt", table(  # Stations, platforms and one street stop
            "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station",  # GTFS column names
            # A station (location type 1) and its platform
            "S1,TUNNEY'S PASTURE,45.4036,-75.7368,1,", "S1A,TUNNEY'S PASTURE 1A,45.4,-75.7,0,S1",
            # Bayview and one of its platforms
            "S2,BAYVIEW,45.4089,-75.7223,1,", "S2A,BAYVIEW 1,45.4,-75.7,0,S2",
            # Bayview's second platform and a bilingual station
            "S2B,BAYVIEW 2,45.4,-75.7,0,S2", "S3,PARLIAMENT ~ PARLEMENT,45.4213,-75.699,1,",
            "B1,BANK / SOMERSET,45.41,-75.69,0,"))  # A street-corner bus stop
        z.writestr("trips.txt", table("route_id,service_id,trip_id",  # One trip per route
                                      # T1 on Line 1, T2 on Line 2, T3 on the 88
                                      "1-373,WK,T1", "2-354,WK,T2", "88,WK,T3"))
        z.writestr("stop_times.txt", table(  # Where each trip stops
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence",  # GTFS column names
            # Line 1 at Tunney's Pasture and Bayview
            "T1,08:00:00,08:00:00,S1A,1", "T1,08:05:00,08:05:00,S2A,2",
            # Line 1 at Parliament; Line 2 at Bayview
            "T1,08:09:00,08:09:00,S3,3", "T2,08:00:00,08:00:00,S2B,1",
            "T3,08:00:00,08:00:00,B1,1"))  # The bus stops at the street corner
    (tmp_path / "stops.csv").write_text(  # An existing station list
        # Header and one station with hand-written aliases
        "stop_name,route_id,aliases,lat,lon\nTunney's Pasture,1,Tunney's|Tunneys,0,0\n",
        encoding="utf-8")  # Written as UTF-8
    # Build the lists into the temporary folder
    routes, stations = gtfs.build(feed, data_dir=tmp_path)
    # Trains first, then numbered routes, then lettered ones
    assert [r["route_id"] for r in routes] == ["1", "2", "88", "R1"]
    # Line 1's display name and a known alias
    assert routes[0]["name"] == "O-Train Line 1" and "Confederation Line" in routes[0]["aliases"]
    # No alias for the 88; R1 gets its own name as an alias
    assert routes[2]["aliases"] == "" and routes[3]["aliases"] == "R1"
    by_name = {s["stop_name"]: s for s in stations}  # Stations by display name
    assert set(by_name) == {"Tunney's Pasture", "Bayview", "Parliament"}  # no street corners
    assert by_name["Tunney's Pasture"]["route_id"] == "1"  # Only Line 1 serves it
    assert "Tunney's" in by_name["Tunney's Pasture"]["aliases"].split("|")  # kept from CSV
    # Two lines, so no single route
    assert by_name["Bayview"]["route_id"] == "" and by_name["Bayview"]["lines"] == "1 2"
    # French alias added from the bilingual name
    assert "station Parlement" in by_name["Parliament"]["aliases"].split("|")
    # routes.csv was written with its header
    assert (tmp_path / "routes.csv").read_text(encoding="utf-8").startswith("route_id,name")


def test_colloquial_stop_name():  # TR4: colloquial station names
    # "Tunney's" means Tunney's Pasture
    assert tagging.resolve_stop("Stuck at Tunney's again") == "Tunney's Pasture"


def test_vague_feedback_goes_to_manual_queue():  # TR4: vague items are queued, not guessed
    tags = tagging.tag("The bus at the downtown station was dirty.")  # No route or station is named
    # Queued, but the issue category is still found
    assert tags["needs_review"] and tags["category"] == "cleanliness"


def test_app_feedback_does_not_need_a_location():  # App issues apply to the whole network
    # An app complaint needs no location
    assert not tagging.tag("App crashes every time I open the trip planner.")["needs_review"]
    # An app store review with no issue keywords
    review = tagging.tag("How the heck? Not easy to use", source="app_store")
    # It still counts as an app issue
    assert review["category"] == "app_quality" and not review["needs_review"]


# ---- Integration: full cycle, store, alerts, API ---------------------------

@pytest.fixture  # Fixture: a database after one full cycle
def db(tmp_path):  # Path to a fresh test database
    path = str(tmp_path / "test.db")  # In the test's temporary folder
    pipeline.run_cycle(path)  # Fill it from the sample data
    return path  # Tests receive the path


@pytest.fixture  # Fixture: an open connection to that database
def conn(db):  # Uses the db fixture
    connection = store.connect(db)  # Open it
    yield connection  # Hand it to the test
    connection.close()  # Close it after the test


def test_full_cycle_stores_clean_records(conn):  # The whole pipeline on the sample data
    rows = store.query(conn)  # Every stored item
    assert len(rows) == len(collectors.collect_all()) - 2  # 1 duplicate, 1 off-topic
    # No email address or phone number was stored
    assert not any("@example.com" in r["text"] or "555-0142" in r["text"] for r in rows)
    assert alerts.check(conn)[0]["route"] == "1"  # Line 1 raises the top alert


# The header time ignores failed and unfinished runs
def test_last_successful_run_ignores_failed_and_running_runs(conn):
    successful_run = store.last_successful_run(conn)  # End time of the fixture's cycle
    assert successful_run  # It exists

    failed_id = store.start_run(conn, "manual")  # Start a run
    store.finish_run(conn, failed_id, "failed")  # Mark it failed
    store.start_run(conn, "manual")  # Start another that never finishes

    assert store.last_successful_run(conn) == successful_run  # Still the earlier success


def test_override_is_logged(conn):  # TR5: overrides are logged
    item = store.query(conn, needs_review=True)[0]  # An item in the manual queue
    updated = store.override(conn, item["id"], {"route": "7"})  # Assign it to route 7
    assert updated["route"] == "7" and updated["needs_review"] == 0  # Saved, and out of the queue
    log = conn.execute("SELECT * FROM override_log").fetchall()  # Every logged change
    assert len(log) == 1 and log[0]["new_value"] == "7"  # Exactly one change, with the new value


def login(client, username, password=store.DEMO_PASSWORD):  # Helper: sign in through the login form
    with client.session_transaction() as s:  # Edit the test client's session
        s["csrf"] = "test-token"  # Use a known CSRF token
    # Post the login form
    return client.post("/login", data={"username": username, "password": password,
                                       "csrf": "test-token"})  # The matching token


def form_post(client, url, data):  # Helper: post a form with a valid CSRF token
    with client.session_transaction() as s:  # Edit the session
        s["csrf"] = "test-token"  # Use a known CSRF token
    return client.post(url, data=dict(data, csrf="test-token"))  # Form data plus the token


@pytest.fixture  # Fixture: a Flask test client
def client(db, monkeypatch):  # Uses the test database
    monkeypatch.setattr(store, "DEFAULT_DB", db)  # Point the app at it
    from app import app  # Imported here, after the database path is set
    return app.test_client()  # Sends requests without starting a server


def test_api_endpoints(client):  # Pages and the JSON API work
    assert client.get("/health").get_json() == {"status": "ok"}  # The health check needs no login
    login(client, "staff")  # Sign in as staff
    overview = client.get("/")  # Load the overview
    assert overview.status_code == 200  # It loads
    assert b"Key takeaways" in overview.data  # Key takeaways section
    assert b"Last successful collection" in overview.data  # Time of the last good cycle
    assert b"Most negative route and issue" in overview.data  # Top hotspot
    negatives = client.get("/api/feedback?sentiment=negative").get_json()  # Filtered JSON list
    # Only negative items are returned
    assert negatives and all(r["sentiment"] == "negative" for r in negatives)
    assert client.get("/api/hotspots").get_json()["alerts"]  # Alerts are included
    # An unknown id gives 404
    assert client.post("/api/feedback/9999/override", json={"route": "1"}).status_code == 404


# ---- Bridge from the Node ingestion package ---------------------------------

def _jsonl(path, records):  # Helper: write records as a JSONL file
    # One JSON object per line
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path  # The file written


# Live records replace the sample data for their source
def test_ingestion_records_replace_the_sample_for_their_source(tmp_path):
    # Three days ago, in the Node package's time format
    recent = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    path = _jsonl(tmp_path / "reviews.jsonl", [  # A small ingestion file
        # A recent App Store review
        {"id": "app-store:1", "recordType": "review", "source": "app-store",
         # It has a title and a body
         "title": "Crashes", "text": "The app crashes on launch", "publishedAt": recent},
        # A Reddit post
        {"id": "reddit:t3_a", "recordType": "review", "source": "reddit", "title": "Platform",
         # Collected for one station
         "text": "Packed again", "publishedAt": recent, "locationSpecific": True,
         "locationName": "Parliament Station"},  # The station it was searched for
        # A Google Maps marker without review text
        {"id": "google-maps:x", "recordType": "collection-reference", "source": "google-maps"},
        # A Yelp review (Yelp is out of scope)
        {"id": "yelp:1", "recordType": "review", "source": "yelp", "text": "Out of scope",
         "publishedAt": recent},  # Posted recently
        # Another App Store review
        {"id": "app-store:old", "recordType": "review", "source": "app-store",
         # Posted in 2020, past the 12-month limit
         "text": "Older than twelve months", "publishedAt": "2020-01-01T00:00:00Z"},
    ])  # End of the file contents
    records, status = collectors.collect(path=path)  # Collect using that file
    app_items = [r for r in records if r["source"] == "app_store"]  # App Store items only
    # Only the recent review, title joined to the body
    assert app_items == [{"source": "app_store", "text": "Crashes. The app crashes on launch",
                          # UTC time without milliseconds, marked as live
                          "posted_at": recent[:19], "origin": "live"}]
    assert status["app_store"] == {"mode": "live", "records": 1}  # The source switched to live data
    assert status["google_maps"]["mode"] == "sample"  # no stored review text
    assert not any(r["text"] == "Out of scope" for r in records)  # Yelp is out of scope
    reddit = [r for r in records if r["source"] == "reddit"]  # Reddit items
    assert reddit[0]["location_hint"] == "Parliament Station"  # The station hint is passed on


# The hint locates text that names no station
def test_location_hint_resolves_the_stop_when_the_text_names_none():
    # No station in the text
    tags = tagging.tag("Platform was packed again", hint="Parliament Station")
    assert tags["stop"] == "Parliament"  # Found through the hint
    # Run the processing steps on one record
    record = pipeline.process([{"source": "reddit", "posted_at": "2026-11-20T10:00:00",
                                # Text without a station name
                                "text": "The train platform was packed again",
                                # The hint; [0] takes the only result
                                "location_hint": "Parliament Station"}])[0]
    # Tagged, and the hint itself is not kept
    assert record["stop"] == "Parliament" and "location_hint" not in record


# Going live removes that source's sample items
def test_sample_items_are_replaced_once_a_source_goes_live(db, conn, monkeypatch, tmp_path):
    sample = store.query(conn, source="app_store")  # App Store items after the first cycle
    assert sample and {r["origin"] for r in sample} == {"sample"}  # All of them are sample data
    # Yesterday, in the Node package's time format
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    # Use a live file
    monkeypatch.setattr(collectors, "REVIEWS_FILE", _jsonl(tmp_path / "live.jsonl", [
        # One App Store review in it
        {"id": "app-store:9", "recordType": "review", "source": "app-store",
         "text": "Trip planner keeps freezing", "publishedAt": recent}]))  # Its text and time
    pipeline.run_cycle(db)  # Run another cycle
    rows = store.query(conn, source="app_store")  # App Store items now
    # Only the live review remains
    assert [(r["origin"], r["text"]) for r in rows] == [("live", "Trip planner keeps freezing")]
    assert store.query(conn, source="reddit")  # sources still on sample data are untouched


# Sample items track the sample file
def test_sample_items_follow_the_sample_file(db, conn, monkeypatch, tmp_path):
    sample = json.loads(collectors.SAMPLE_FILE.read_text(encoding="utf-8"))  # The real sample file
    # Replace its Google Maps records
    changed = [r for r in sample if r["source"] != "google_maps"] + [{
        "source": "google_maps", "posted_at": "2026-11-20T10:00:00",  # One new Google Maps record
        "text": "Pimisi station elevator is out of order again."}]  # Its text
    path = tmp_path / "sample.json"  # Where the changed file is written
    path.write_text(json.dumps(changed), encoding="utf-8")  # Write it
    monkeypatch.setattr(collectors, "SAMPLE_FILE", path)  # Use it as the sample file
    pipeline.run_cycle(db)  # Run another cycle
    google = store.query(conn, source="google_maps")  # Google Maps items now
    assert [(r["text"], r["stop"], r["route"]) for r in google] == [  # Only the new record is left
        # Tagged to Pimisi on Line 1
        ("Pimisi station elevator is out of order again.", "Pimisi", "1")]


def test_stored_tags_follow_a_new_route_list(db, conn):  # Re-tagging after the route list changes
    stale = store.query(conn, stop="Hurdman")[0]  # An item at Hurdman
    # Give it an old route number
    conn.execute("UPDATE feedback SET route = '97' WHERE id = ?", (stale["id"],))
    conn.commit()  # Save
    corrected = store.query(conn, needs_review=True)[0]  # An item staff will correct
    store.override(conn, corrected["id"], {"route": "7"}, "staff")  # Staff set route 7
    # Pretend the reference lists changed
    store.set_setting(conn, "reference_version", "an-older-feed")
    pipeline.run_cycle(db)  # Run another cycle
    assert store.get(conn, stale["id"])["route"] == "1"  # re-tagged from its text
    assert store.get(conn, corrected["id"])["route"] == "7"  # staff changes are kept
    # The run log mentions the re-tagging
    assert "re-tagged" in store.recent_runs(conn, 1)[0]["message"]


def test_disabled_sources_are_not_collected():  # Disabled sources are skipped
    records, status = collectors.collect(enabled=["reddit"])  # Only Reddit is enabled
    assert {r["source"] for r in records} == {"reddit"}  # Only Reddit records come back
    assert status["app_store"]["mode"] == "disabled"  # The others are reported as disabled


# ---- Incremental storage, overrides, settings ---------------------------------

# Later cycles keep staff changes
def test_cycles_are_incremental_and_keep_staff_overrides(db, conn):
    before = store.count(conn)  # Items after the first cycle
    item = store.query(conn, needs_review=True)[0]  # An item in the queue
    store.override(conn, item["id"], {"sentiment": "positive"}, "staff")  # Staff relabel it
    stored, _ = pipeline.run_cycle(db)  # Run the same data again
    assert stored == 0 and store.count(conn) == before  # Nothing new stored and nothing duplicated
    kept = store.get(conn, item["id"])  # Read the item back
    assert kept["sentiment"] == "positive" and kept["confidence"] == 1.0  # The override survived


def test_invalid_override_is_rejected(conn):  # Unknown values are refused
    with pytest.raises(ValueError):  # Must raise ValueError
        store.override(conn, 1, {"route": "999"})  # Route 999 does not exist
    with pytest.raises(ValueError):  # Must raise ValueError
        store.override(conn, 1, {"sentiment": "angry"})  # Not one of the three labels


def test_alert_threshold_and_window_come_from_settings(conn):  # Alerts follow the Admin settings
    store.set_setting(conn, "alert_threshold", 100)  # A threshold nothing reaches
    assert alerts.check(conn) == []  # So no alerts
    store.set_setting(conn, "alert_threshold", 2)  # A low threshold
    assert alerts.check(conn, window_days=0)  # Alerts over all time
    assert alerts.check(conn, window_days=1) == []  # too few items in the latest day


def test_weekly_trend_buckets_start_on_monday(conn):  # Weekly trend periods
    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)  # Today at noon
    rows = conn.execute("SELECT id FROM feedback ORDER BY id").fetchall()  # Every item
    for index, row in enumerate(rows):  # Spread the items
        # A day within the last 28 days
        posted_at = (now - timedelta(days=index % 28)).strftime("%Y-%m-%dT%H:%M:%S")
        # Move the item to that day
        conn.execute("UPDATE feedback SET posted_at = ? WHERE id = ?", (posted_at, row["id"]))
    conn.commit()  # Save
    t = store.trend(conn)  # Build the trend
    assert t["granularity"] == "week"  # Under 120 days, so weekly
    # Every period starts on a Monday
    assert all(datetime.fromisoformat(p).weekday() == 0 for p in t["periods"])
    # Every item is counted exactly once
    assert sum(sum(v) for v in t["series"].values()) == store.count(conn)


def test_stop_hotspots_have_coordinates(conn):  # Map points have coordinates
    stops = store.stop_hotspots(conn)  # Every station point
    hurdman = next(s for s in stops if s["stop"] == "Hurdman")  # Hurdman's point
    # It has complaints and an Ottawa latitude
    assert hurdman["negative"] >= 1 and 45 < hurdman["lat"] < 46


def test_run_log_and_nightly_streak(conn):  # TR8: counting the on-time streak
    assert store.recent_runs(conn)[0]["status"] == "ok"  # The fixture's run succeeded
    # Four nightly runs; the Nov 21 run ended late
    for day, end in (("2026-11-20", "02:10:00"), ("2026-11-21", "07:00:00"),
                     # The last two ended on time
                     ("2026-11-22", "02:10:00"), ("2026-11-23", "02:12:00")):
        conn.execute("INSERT INTO runs (kind, started_at, finished_at, status)"  # Insert each run
                     # A successful nightly run that started at 02:00
                     " VALUES ('nightly', ?, ?, 'ok')", (f"{day}T02:00:00", f"{day}T{end}"))
    conn.commit()  # Save
    assert store.nightly_streak(conn) == 2  # Nov 21 finished after 06:00 (TR8)


# Scheduler timing, and the case with no Node.js
def test_scheduler_next_run_and_missing_node(monkeypatch):
    # Before 02:00 the next run is today
    assert scheduler.next_run(datetime(2026, 11, 25, 1, 0)) == datetime(2026, 11, 25, 2, 0)
    # After 02:00 it is tomorrow
    assert scheduler.next_run(datetime(2026, 11, 25, 3, 0)) == datetime(2026, 11, 26, 2, 0)
    # Pretend Node.js is not installed
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)
    # Ingestion is skipped instead of crashing
    assert scheduler.run_ingestion().startswith("skipped")


# The run start time covers the ingestion step
def test_run_log_includes_the_collection_step(db, conn, monkeypatch):
    clock = iter(["2026-11-30T02:00:00", "2026-11-30T02:04:00"])  # Fake start and end times
    monkeypatch.setattr(store, "now", lambda: next(clock))  # store.now() returns them in turn
    # Fake ingestion result
    monkeypatch.setattr(scheduler, "run_ingestion", lambda: "ok (0 fetched, 0 new)")
    scheduler.nightly_cycle(db)  # Run one nightly cycle
    run = store.recent_runs(conn, 1)[0]  # The run it logged
    # Logged from before the ingestion step
    assert (run["kind"], run["started_at"]) == ("nightly", "2026-11-30T02:00:00")
    # Finished on time
    assert run["finished_at"] == "2026-11-30T02:04:00" and store.finished_on_time(run)


# ---- Role-based access (TR6) and forms -------------------------------------------

def test_sign_in_is_required(client):  # TR6: pages need a login
    assert client.get("/").status_code == 302  # Pages redirect to the login page
    assert client.get("/api/feedback").status_code == 401  # The API answers 401
    assert login(client, "staff", "wrong-password").status_code == 200  # form shown again
    assert client.get("/").status_code == 302  # Still signed out


def test_executives_are_read_only(client):  # TR6: executives cannot edit
    login(client, "executive")  # Sign in as an executive
    assert client.get("/feedback/1").status_code == 200  # May view an item
    # API override refused
    assert client.post("/api/feedback/1/override", json={"route": "1"}).status_code == 403
    # Form override refused
    assert form_post(client, "/feedback/1", {"route": "1"}).status_code == 403
    assert client.get("/admin").status_code == 403  # No Admin page


def test_staff_can_retag_through_the_form(client, conn):  # TR5: staff retag through the form
    login(client, "staff")  # Sign in as staff
    item = store.query(conn, needs_review=True)[0]  # An item in the queue
    response = form_post(client, f"/feedback/{item['id']}", {  # Submit the edit form
        # Route 7, no stop, the other fields unchanged
        "sentiment": item["sentiment"], "route": "7", "stop": "", "category": item["category"],
        "next": "/feedback?needs_review=1"})  # Return to the queue afterwards
    # Redirected back to the queue
    assert response.status_code == 302 and response.headers["Location"].endswith("needs_review=1")
    updated = store.get(conn, item["id"])  # Read the item back
    assert updated["route"] == "7" and updated["needs_review"] == 0  # Saved, and out of the queue
    # The log records who made the change
    assert store.history(conn, item["id"])[0]["changed_by"] == "staff"
    assert client.get("/admin").status_code == 403  # Staff have no Admin page


# TR11: keyboard access to scrolling tables
def test_scrolling_tables_can_be_reached_with_the_keyboard(client):
    """TR11: a scrolling table with no links or buttons needs its own tab stop."""
    login(client, "admin")  # Sign in as admin to see both tables
    # The run log table can take focus
    assert b'tabindex="0" role="region" aria-label="Collection run log"' in (
        client.get("/admin").data)  # Page with the run log
    # The override history table too
    assert b'tabindex="0" role="region" aria-label="Override history"' in (
        client.get("/feedback/1").data)  # Page with the override history


def test_forms_need_the_csrf_token(client):  # Forms without the token are refused
    login(client, "admin")  # Sign in as admin
    # No token: 400 Bad Request
    assert client.post("/admin/settings", data={"alert_threshold": "5"}).status_code == 400


def test_admin_manages_settings_and_users(client, conn):  # The Admin settings and user forms
    login(client, "admin")  # Sign in as admin
    assert client.get("/admin").status_code == 200  # The Admin page loads
    # Save new settings
    form_post(client, "/admin/settings", {"alert_threshold": "9", "alert_window_days": "0",
                                          "source_reddit": "1"})  # Only Reddit stays enabled
    assert store.get_setting(conn, "alert_threshold") == "9"  # Threshold saved
    assert store.enabled_sources(conn) == ["reddit"]  # Sources saved
    # Add a staff user
    form_post(client, "/admin/users", {"username": "liam", "password": "pw", "role": "staff"})
    assert store.authenticate(conn, "liam", "pw")["role"] == "staff"  # The new user can sign in


# TR7: load time with a year of data
def test_pages_load_fast_with_a_year_of_feedback(client, conn):
    """TR7: pages load in under 3 s with 12 months of feedback."""
    start = datetime.now() - timedelta(days=365)  # One year ago
    store.save(conn, [{  # Store 8,000 extra items
        # Distinct texts, so none count as duplicates
        "source": "reddit", "text": f"The 88 bus was late again, report {i}",
        # One item per hour across the year
        "posted_at": (start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%S"),
        # All negative, on route 88
        "sentiment": "negative", "confidence": 0.7, "route": "88", "stop": None,
        # 8,000 records in total
        "category": "delays", "needs_review": False} for i in range(8000)])
    login(client, "executive")  # Sign in
    # The main pages, with and without a filter
    for path in ("/", "/feedback", "/feedback?route=88"):
        began = time.perf_counter()  # Start the timer
        assert client.get(path).status_code == 200  # The page loads
        assert time.perf_counter() - began < 3  # In under 3 seconds
