"""Threshold-based alerting on negative feedback volume per route.

An administrator sets the threshold and the time window on the Admin page
(TR6); TRFD_ALERT_THRESHOLD only sets the starting threshold. The window is
counted back from the most recent collected item, because collection is a
daily batch. Alerts appear on the dashboard and in the pipeline log;
emailing the responsible manager is planned for deployment.
"""
from trfd import store  # The store module holds the settings and the feedback table


# Return the routes whose negative item count reaches the threshold
def check(conn, threshold=None, window_days=None):
    # Threshold: the caller's value, else the one saved on the Admin page
    limit = int(threshold or store.get_setting(conn, "alert_threshold"))
    # Window in days: the caller's value when given (0 is allowed),
    days = int(window_days if window_days is not None
               # otherwise the alert_window_days setting saved by an admin
               else store.get_setting(conn, "alert_window_days"))
    window, params = "", []  # Extra SQL condition and its bound values, empty by default
    if days > 0:  # Only limit by date when a positive window is set (0 = all time)
        # Keep items posted within N days of the newest collected item
        window = (" AND posted_at >= (SELECT strftime('%Y-%m-%dT%H:%M:%S',"
                  # MAX(posted_at) is the newest item; ? receives the day offset
                  " MAX(posted_at), ?) FROM feedback)")
        params.append(f"-{days} days")  # SQLite date modifier such as "-7 days", bound to the ?
    rows = conn.execute(  # Count negative items per route in one grouped query
        # One row per route with its number of negative items
        "SELECT route, COUNT(*) AS negative FROM feedback"
        # Only negative items tagged to a route, plus the optional window
        f" WHERE sentiment = 'negative' AND route IS NOT NULL{window}"
        # Keep routes at or over the threshold, worst route first
        " GROUP BY route HAVING COUNT(*) >= ? ORDER BY negative DESC, route",
        params + [limit])  # Bind the window offset (if any), then the threshold
    # Turn sqlite3.Row objects into plain dicts for JSON and templates
    return [dict(r) for r in rows]
