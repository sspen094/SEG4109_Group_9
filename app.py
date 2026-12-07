"""TRFD web layer: dashboard pages and JSON API (Flask)."""
import json  # Reads the source status saved as JSON
import os  # Environment variables
import secrets  # Random secret key and CSRF tokens
from datetime import date  # Parses period dates for the trend labels

# Flask objects and helpers used by the views
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)  # Signed session cookie and URL building

# The TRFD modules behind each page
from trfd import alerts, auth, collectors, pipeline, scheduler, store, tagging

app = Flask(__name__)  # The web application
app.config.update(  # Security settings
    # Signs the session cookie; random on each start unless TRFD_SECRET_KEY is set
    SECRET_KEY=os.environ.get("TRFD_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,  # Page scripts cannot read the cookie
    SESSION_COOKIE_SAMESITE="Lax",  # The cookie is not sent with cross-site POST requests
)  # End of the settings
FEEDBACK_PAGE_LIMIT = 200  # Rows shown at most on the feedback page
# Date filter choices as (days, label); "" means no limit
DATE_RANGES = (("", "All time"), ("30", "Last 30 days"), ("90", "Last 90 days"),
               ("365", "Last 12 months"))  # The longest range matches the 12-month history


# ---- Request plumbing -------------------------------------------------------

def db():  # Database connection for the current request
    if "db" not in g:  # Not opened yet in this request
        g.db = store.connect()  # Open it once and keep it on g
    return g.db  # Reuse it for the rest of the request


@app.teardown_appcontext  # Runs at the end of every request
def close_db(_exc):  # Close the request's database connection
    conn = g.pop("db", None)  # Take the connection off g, if one was opened
    if conn is not None:  # One was opened
        conn.close()  # Close it


def csrf_token():  # Per-session token placed in every form
    if "csrf" not in session:  # No token yet
        session["csrf"] = secrets.token_hex(16)  # 32 random hex characters
    return session["csrf"]  # The session's token


@app.before_request  # Runs before every request
def load_user_and_check_csrf():  # Load the signed-in user and check form tokens
    g.user = None  # Signed out unless the session says otherwise
    if session.get("uid") is not None:  # The session holds a user id
        g.user = store.get_user(db(), session["uid"])  # Load that user
        if g.user is None:  # The account was deleted meanwhile
            session.clear()  # Sign the session out
    # HTML forms carry a per-session token. The JSON API only accepts
    # application/json, which a cross-site form cannot send.
    # A form submission to a page (not the JSON API)
    if request.method == "POST" and not request.path.startswith("/api/"):
        token = session.get("csrf")  # The token this session was given
        if not token or request.form.get("csrf") != token:  # Missing or wrong token
            # Reject the request with 400 Bad Request
            abort(400, "This form has expired. Reload the page and try again.")


@app.context_processor  # Values available in every template
def template_globals():  # Build those values
    user = g.get("user")  # The signed-in user, or None
    # The user and whether they may edit
    context = {"user": user, "can_edit": auth.can(user, "staff"),
               # Whether they are an admin; the token function itself
               "is_admin": auth.can(user, "admin"), "csrf_token": csrf_token}
    if user:  # Only for signed-in users
        # Size of the manual queue, shown in the menu
        context["queue_count"] = store.count(db(), needs_review=True)
    return context  # Passed to every template


@app.template_filter("label")  # Used as {{ value|label }} in templates
def label_filter(value):  # Readable label for a code
    value = str(value or "")  # Text, "" for None
    # Source names, else "driver_conduct" becomes "Driver conduct"
    return collectors.LABELS.get(value) or value.replace("_", " ").capitalize()


@app.template_filter("route_name")  # Used as {{ route|route_name }}
def route_name_filter(route_id):  # Display name of a route
    # "" when there is no route
    return tagging.ROUTE_NAMES.get(route_id, f"Route {route_id}") if route_id else ""


@app.template_filter("period")  # Used as {{ iso|period(granularity) }}
def period_filter(iso, granularity="week"):  # Label for one trend period
    d = date.fromisoformat(iso)  # Start date of the period
    # "Nov 2026" for a month, "Week of Nov 23, 2026" for a week
    return f"{d:%b} {d.year}" if granularity == "month" else f"Week of {d:%b} {d.day}, {d.year}"


def _safe_next(target, default=None):  # Only allow redirects within this site
    # A local path, not //host or /\host (which leave the site)
    if target and target.startswith("/") and not target.startswith(("//", "/\\")):
        return target  # Safe to redirect to
    return default or url_for("overview")  # Otherwise the given default, or the overview


def _filters():  # Read the filter values from the query string
    f = {k: request.args.get(k, "").strip() for k in store.FILTERS}  # Each column filter, trimmed
    f["q"] = request.args.get("q", "").strip()  # Text search
    # Date range, only when it is a whole number
    f["days"] = request.args.get("days", "") if request.args.get("days", "").isdigit() else ""
    f["needs_review"] = request.args.get("needs_review") == "1"  # Manual queue only
    return f  # All the filters


def _options():  # Choices for the filter and edit drop-down lists
    return {  # One list per drop-down
        # (value, label) for each source
        "sources": [(s, collectors.LABELS[s]) for s in store.SOURCES],
        "sentiments": store.SENTIMENTS,  # The three labels
        # Each route as "Route 88: description"
        "routes": [(r["route_id"], f"{r['name']}: {r['description']}" if r.get("description")
                    # Or just the name when it has no description
                    else r["name"]) for r in tagging.ROUTES],
        "stops": tagging.STOP_NAMES,  # Every station name
        "categories": tagging.CATEGORIES,  # Every issue category
        "date_ranges": DATE_RANGES,  # Date filter choices
        "roles": store.ROLES,  # Roles for the add-user form
    }  # End of the options


def _source_status(conn):  # Each source's state, for the overview and Admin pages
    # Mode and record count saved by the last cycle
    status = json.loads(store.get_setting(conn, "source_status") or "{}")
    enabled = store.enabled_sources(conn)  # Sources switched on
    # One dict per source
    return [{"source": s, "label": collectors.LABELS[s], "enabled": s in enabled,
             # Its mode and count, with a default before the first cycle
             **status.get(s, {"mode": "not collected yet", "records": 0})}
            for s in store.SOURCES]  # In the fixed source order


@app.errorhandler(403)  # Handle 403 Forbidden
@app.errorhandler(404)  # Handle 404 Not Found with the same function
def page_error(error):  # Show an error in the right format
    if request.path.startswith("/api/"):  # An API request
        return jsonify(error=error.description), error.code  # JSON error with the same status code
    return render_template("error.html", error=error), error.code  # Browsers get the error page


# ---- Sign in ----------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])  # Login page (GET) and login form (POST)
def login():  # Sign a user in
    if request.method == "POST":  # The form was submitted
        # Check the username
        user = store.authenticate(db(), request.form.get("username", "").strip(),
                                  request.form.get("password", ""))  # Then the password
        if user:  # Correct
            session.clear()  # Start a fresh session (prevents session fixation)
            session["uid"] = user["id"]  # Remember who signed in
            # Back to the page they wanted, if it is local
            return redirect(_safe_next(request.args.get("next")))
        flash("Wrong username or password.", "error")  # Shown above the form
    return render_template(  # Show the login page
        # Show the demo password hint only while it is unchanged
        "login.html", demo=store.DEMO_PASSWORD == store.DEFAULT_DEMO_PASSWORD,
        demo_password=store.DEFAULT_DEMO_PASSWORD)  # The published demo password


@app.post("/logout")  # Logout is a POST, so a plain link cannot sign someone out
def logout():  # Sign out
    session.clear()  # Forget the user
    return redirect(url_for("login"))  # Back to the login page


# ---- Dashboard pages ----------------------------------------------------------

@app.get("/")  # The overview page
@auth.require("executive")  # Any signed-in role may view it
def overview():  # Charts, map, hotspots and alerts
    conn = db()  # Database for this request
    # Only the filters this page offers
    f = {k: v for k, v in _filters().items() if k in ("source", "route", "category", "days")}
    data = {  # Data handed to the page's chart and map scripts
        "trend": store.trend(conn, **f),  # Sentiment over time
        "byRoute": store.by_route(conn, **f),  # Routes with the most negative items
        # Counts per category, with readable labels
        "byCategory": [dict(c, label=label_filter(c["category"]))
                       for c in store.by_category(conn, **f)],  # One entry per category
        "stops": store.stop_hotspots(conn, **f),  # Points for the map
    }  # End of the chart data
    return render_template(  # Render the overview
        # Filters, drop-down options and chart data
        "overview.html", filters=f, options=_options(), data=data,
        # Tiles and the hotspot table
        summary=store.summary(conn, **f), hotspots=store.hotspots(conn, **f),
        alerts=alerts.check(conn), sources=_source_status(conn),  # Current alerts and source status
        last_updated=store.last_successful_run(conn),  # Time of the last successful cycle
        alert_threshold=store.get_setting(conn, "alert_threshold"),  # Shown next to the alerts
        alert_window=store.get_setting(conn, "alert_window_days"))  # Alert window in days


@app.get("/feedback")  # The feedback table page
@auth.require("executive")  # Any signed-in role
def feedback():  # Filterable feedback table
    conn = db()  # Database for this request
    f = _filters()  # Every filter from the query string
    return render_template(  # Render the table
        # Filters, drop-down options and the total number of matches
        "feedback.html", filters=f, options=_options(), total=store.count(conn, **f),
        rows=store.query(conn, limit=FEEDBACK_PAGE_LIMIT, **f),  # At most 200 rows, newest first
        # The limit, and this page's URL for the "back" links
        limit=FEEDBACK_PAGE_LIMIT, here=request.full_path.rstrip("?"))


# One item; POST saves the changes
@app.route("/feedback/<int:feedback_id>", methods=["GET", "POST"])
@auth.require("executive")  # Anyone signed in may view; saving is checked below
def feedback_item(feedback_id):  # Item detail and retagging screen
    conn = db()  # Database for this request
    item = store.get(conn, feedback_id)  # The item, or None
    if item is None:  # Unknown id
        abort(404, "No feedback item with that ID.")  # Not Found
    # Where to return afterwards (local paths only)
    back = _safe_next(request.values.get("next"), url_for("feedback"))
    if request.method == "POST":  # Saving changes
        if not auth.can(g.user, "staff"):  # Executives cannot edit
            abort(403, "Executives have read-only access.")  # Forbidden
        # The submitted values of the editable fields
        changes = {k: request.form.get(k, "") for k in store.EDITABLE}
        try:  # Validation may fail
            # Apply and log the changes
            store.override(conn, feedback_id, changes, g.user["username"])
        except ValueError as exc:  # A value is not allowed
            flash(str(exc), "error")  # Show why
            # Back to the form
            return redirect(url_for("feedback_item", feedback_id=feedback_id, next=back))
        # Confirmation message
        flash(f"Item {feedback_id} saved. Changes are logged for retraining.", "ok")
        return redirect(back)  # Back to the previous page
    # Show the item with its change history
    return render_template("item.html", item=item, history=store.history(conn, feedback_id),
                           options=_options(), back=back)  # Drop-down options and the back link


# ---- Administration -------------------------------------------------------------

@app.get("/admin")  # The Admin page
@auth.require("admin")  # Administrators only
def admin():  # Settings, sources, users and the run log
    conn = db()  # Database for this request
    return render_template(  # Render the Admin page
        # Source status and every user
        "admin.html", sources=_source_status(conn), users=store.list_users(conn),
        # The last 15 runs and the on-time streak
        runs=store.recent_runs(conn, 15), streak=store.nightly_streak(conn),
        # Function that marks each run on time or late
        on_time=store.finished_on_time, options=_options(),
        alert_threshold=store.get_setting(conn, "alert_threshold"),  # Current alert threshold
        alert_window=store.get_setting(conn, "alert_window_days"),  # Current alert window
        # Nightly run time, and whether the scheduler is running
        run_at=scheduler.RUN_AT, scheduler_on=os.environ.get("TRFD_SCHEDULER") == "1")


@app.post("/admin/settings")  # Save the alert and source settings
@auth.require("admin")  # Administrators only
def admin_settings():  # Check and save the settings form
    conn = db()  # Database for this request
    # The two numbers, as text
    threshold, window = request.form.get("alert_threshold", ""), request.form.get(
        "alert_window_days", "")  # The second form field's name and default
    # The source boxes that were ticked
    sources = [s for s in store.SOURCES if request.form.get(f"source_{s}")]
    if not (threshold.isdigit() and int(threshold) >= 1):  # The threshold must be 1 or more
        # Reject it with a message
        flash("The alert threshold must be a whole number of at least 1.", "error")
    elif not (window.isdigit() and int(window) <= 365):  # The window must be 0 to 365 days
        # Reject it with a message
        flash("The alert window must be 0 to 365 days (0 counts all feedback).", "error")
    elif not sources:  # Every source was unticked
        flash("Keep at least one data source enabled.", "error")  # At least one source is needed
    else:  # All values are valid
        store.set_setting(conn, "alert_threshold", int(threshold))  # Save the threshold
        store.set_setting(conn, "alert_window_days", int(window))  # Save the window
        store.set_setting(conn, "sources_enabled", ",".join(sources))  # Save the enabled sources
        # Confirmation
        flash("Settings saved. Source changes apply from the next collection cycle.", "ok")
    return redirect(url_for("admin"))  # Back to the Admin page (post, redirect, get)


@app.post("/admin/users")  # Add a user
@auth.require("admin")  # Administrators only
def admin_add_user():  # Create an account from the form
    try:  # The store rejects bad input
        # Username and password from the form
        store.create_user(db(), request.form.get("username"), request.form.get("password"),
                          request.form.get("role"))  # The chosen role
        flash(f"User {request.form.get('username', '').strip()} added.", "ok")  # Confirmation
    except ValueError as exc:  # Missing fields, unknown role or a name already taken
        flash(str(exc), "error")  # Show why
    return redirect(url_for("admin"))  # Back to the Admin page


@app.post("/admin/users/<int:user_id>/delete")  # Delete a user
@auth.require("admin")  # Administrators only
def admin_delete_user(user_id):  # Remove an account
    if user_id == g.user["id"]:  # An admin trying to delete their own account
        # Refused, so they cannot lock themselves out
        flash("You cannot delete your own account.", "error")
    else:  # Someone else's account
        store.delete_user(db(), user_id)  # Delete it
        flash("User deleted.", "ok")  # Confirmation
    return redirect(url_for("admin"))  # Back to the Admin page


@app.post("/admin/run")  # Run a collection cycle now
@auth.require("admin")  # Administrators only
def admin_run():  # Manual cycle from the Admin page
    started_at = store.now()  # Start time for the run log
    # Run the Node ingestion only when its box was ticked
    ingestion = scheduler.run_ingestion() if request.form.get("ingest") else "not run"
    try:  # The cycle may fail
        # Process and store, noting the ingestion result
        stored, raised = pipeline.run_cycle(kind="manual", note=f"ingestion {ingestion}",
                                            # Logged from the real start time
                                            started_at=started_at)
        # Report the counts
        flash(f"Collection cycle finished: {stored} new item(s), {len(raised)} alert(s)."
              # The ingestion status goes in the same message
              f" Node ingestion: {ingestion}.", "ok")
    except Exception as exc:  # logged in the runs table by the pipeline
        flash(f"Collection cycle failed: {exc}", "error")  # Show the error
    return redirect(url_for("admin"))  # Back to the Admin page


# ---- JSON API -------------------------------------------------------------------

@app.get("/api/feedback")  # JSON list of feedback
@auth.require("executive")  # Any signed-in role
def api_feedback():  # Same filters as the feedback page
    return jsonify(store.query(db(), **_filters()))  # Every matching item, without the page limit


@app.get("/api/hotspots")  # JSON hotspot data
@auth.require("executive")  # Any signed-in role
def api_hotspots():  # Hotspots, station points and alerts
    conn = db()  # Database for this request
    # Route and category hotspots, and the station points
    return jsonify(hotspots=store.hotspots(conn), stops=store.stop_hotspots(conn),
                   alerts=alerts.check(conn))  # Plus the current alerts


@app.post("/api/feedback/<int:feedback_id>/override")  # Override one item through the API
@auth.require("staff")  # Staff and administrators only (TR5, TR6)
def api_override(feedback_id):  # Apply a JSON override
    # Parse the body only when it is sent as JSON
    changes = request.get_json(silent=True) if request.is_json else None
    if not isinstance(changes, dict):  # Not a JSON object
        # 415 Unsupported Media Type, with an example
        return jsonify(error="Send a JSON object, for example {\"route\": \"97\"}."), 415
    try:  # Validation may fail
        # Apply and log the change
        row = store.override(db(), feedback_id, changes, g.user["username"])
    except ValueError as exc:  # A value is not allowed
        return jsonify(error=str(exc)), 400  # 400 Bad Request with the reason
    if row is None:  # Unknown id
        abort(404, "No feedback item with that ID.")  # Not Found (answered as JSON by page_error)
    return jsonify(row)  # The updated item


@app.get("/health")  # Health check for Docker and monitoring
def health():  # Needs no login
    return jsonify(status="ok")  # Always answers ok while the app runs


if __name__ == "__main__":  # Started with python app.py (also how Docker starts it)
    # One cycle at start-up so the dashboard has data
    stored, raised = pipeline.run_cycle(kind="startup")
    # Start-up summary
    print(f"Collection cycle: {stored} new records stored, {len(raised)} alert(s).")
    if os.environ.get("TRFD_SCHEDULER") == "1":  # Scheduler switched on (the Dockerfile sets it)
        scheduler.start_background()  # Run the nightly cycle in a background thread
    # Listen on every interface (needed in Docker), port 5000 by default
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
