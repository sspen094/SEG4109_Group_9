"""Role-based access for the web layer (TR6).

executive: read-only dashboard
staff:     also overrides sentiment scores and tags
admin:     also manages users, data sources and alert thresholds
"""
from functools import wraps  # wraps keeps the view's name so Flask's routing still works

# Flask helpers: errors, per-request user, JSON, redirects, URLs
from flask import abort, g, jsonify, redirect, request, url_for

# Role order: a higher rank includes every right of the lower ones
RANK = {"executive": 1, "staff": 2, "admin": 3}


def can(user, role):  # True when the user holds at least the given role
    # Signed-out users never pass; an unknown role ranks 0
    return user is not None and RANK.get(user["role"], 0) >= RANK[role]


def require(role="executive"):  # Decorator factory: only this role or a higher one may use the view
    def decorator(view):  # Receives the view function to protect
        @wraps(view)  # Copy the view's name and docstring onto the wrapper
        def wrapped(*args, **kwargs):  # Runs instead of the view on every request
            user = g.get("user")  # The user loaded for this request, or None if signed out
            if user is None:  # Nobody is signed in
                # API callers get a JSON error instead of a redirect
                if request.path.startswith("/api/"):
                    # 401 Unauthorized with a short message
                    return jsonify(error="Sign in required."), 401
                # Browsers go to the login page, then come back to this page
                return redirect(url_for("login", next=request.full_path.rstrip("?")))
            if not can(user, role):  # Signed in, but the role is too low for this view
                abort(403)  # 403 Forbidden
            return view(*args, **kwargs)  # Allowed: run the real view with its arguments
        return wrapped  # decorator() returns the wrapper in place of the view
    return decorator  # require() returns the decorator
