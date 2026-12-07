# 1. Base Image: official lightweight Python runtime
# Start from Python 3.12 on a small Debian image
FROM python:3.12-slim

# Node.js for the ingestion package. packages/ingestion has no npm
# dependencies, so the node binary alone is enough.
# Copy only the node program out of the official Node.js 22 image
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node

# 2. Working Directory: set the internal container directory
# Run every later step inside /app
WORKDIR /app

# 3. Dependencies: copy the dependency manifest first to leverage layer caching
# Copy the dependency list on its own, so this layer is reused until it changes
COPY requirements.txt .
# Install Flask; --no-cache-dir keeps the image smaller
RUN pip install --no-cache-dir -r requirements.txt

# 4. Application Code & Startup Command
# Copy the rest of the app (.dockerignore leaves out tests, docs and local data)
COPY . .
# The database and collected feedback live in /app/state; mount a volume there
# to keep them across container restarts. The scheduler runs the nightly
# collection cycle at 02:00 Ottawa time (TR8).
# Create the folder for the database and the collected reviews
RUN mkdir -p /app/state
# Environment variables for the running container, one per line below:
#   TZ: Ottawa's time zone, so 02:00 and 06:00 mean local time
#   TRFD_SCHEDULER=1: start the nightly scheduler inside the web app
#   TRFD_DB: keep the SQLite database in the state folder
#   TRFD_REVIEWS_FILE: keep the collected reviews in the state folder
ENV TZ=America/Toronto \
    TRFD_SCHEDULER=1 \
    TRFD_DB=/app/state/trfd.db \
    TRFD_REVIEWS_FILE=/app/state/reviews.jsonl
# The app listens on port 5000 inside the container
EXPOSE 5000
# Start the app; app.py runs one cycle first, then serves the dashboard
CMD ["python", "app.py"]
