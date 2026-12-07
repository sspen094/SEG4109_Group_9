#!/usr/bin/env python3
"""
build_trfd_wbs.py - SEG4105 Group 9 term project, Phase 2
Builds the Work Breakdown Structure of the Transit Rider Feedback Dashboard
(TRFD) in OpenProject through its REST API v3.

What it creates in OpenProject
  * Project "TRFD - Transit Rider Feedback Dashboard"  (WBS level 1, code 1)
  * Level-2 deliverables as Epics            (codes 1.1 - 1.10)
  * Level-3 work packages as Tasks           (codes 1.x.y), each with a duration,
    work in hours, Assignee (R) and Accountable (A) taken from the Phase 1 RACI
  * The six Phase 1 scope-statement milestones M1 - M6 on their dates
  * Finish-to-start "follows" relations (the project network logic)
  * Two saved views: "TRFD WBS" (table) and "TRFD Schedule" (Gantt)
  * TRFD_WBS.csv next to this script: the WBS dictionary for the report

Every API request is printed as it runs (method, path, HTTP status).

Usage (Windows PowerShell)
  $env:OP_API_KEY = "<token from My account > Access tokens>"
  python build_trfd_wbs.py             # build the WBS
  python build_trfd_wbs.py --dry-run   # no API calls: print WBS + schedule, write the CSV
  python build_trfd_wbs.py --reset     # delete the project's work packages and rebuild

Options
  --url URL     OpenProject address (default http://localhost:8080)
  --no-team     do not create accounts for the four team members
  --quiet       do not print each API request

Only the Python standard library is used (Python 3.9+).
"""

import argparse  # Command-line options
import base64  # Encodes the token for Basic authentication
import csv  # Writes the WBS dictionary CSV
import datetime as dt  # Calendar dates
import json  # Request and response bodies
import os  # Environment variables and file paths
import secrets  # Random passwords for the team accounts
import sys  # Not used in this file (flake8 reports it as F401)
import time  # Waiting for the project copy job
import urllib.error  # HTTP and network errors
import urllib.parse  # URL encoding
import urllib.request  # HTTP requests to the OpenProject API

# ---------------------------------------------------------------------------
# 1. Project data (from the Phase 1 report). Edit here, then re-run with --reset.
# ---------------------------------------------------------------------------

PROJECT_NAME = "TRFD - Transit Rider Feedback Dashboard"  # Name of the OpenProject project
PROJECT_IDENT = "trfd"  # Its identifier in URLs (/projects/trfd)
PROJECT_START = dt.date(2026, 9, 14)   # Monday; 12-week project ending Dec 5, 2026
PROJECT_DESC = (  # Project description shown in OpenProject
    # Course and objective
    "SEG4105 Group 9 term project. Design and prototype a rider feedback analytics system "
    # The three public sources
    "that collects publicly posted transit feedback (Reddit, app store reviews, Google Maps "
    # What the system reports, and to whom
    "station reviews), scores it for sentiment, and reports route-level problem hotspots to "
    # Client, length and effort
    "OC Transpo customer experience staff (simulated client). 12 weeks, about 288 person-hours, "
    "no monetary budget.\n\n"  # No money is spent
    # How the WBS levels map to OpenProject
    "This project is WBS level 1 (code 1). Epics are the level-2 deliverables (1.1 - 1.10); "
    # Work packages and milestones
    "tasks are the level-3 work packages (1.x.y). M1 - M6 are the Phase 1 scope-statement "
    # How the project was built
    "milestones. Built with build_trfd_wbs.py through the OpenProject API v3."
)  # End of the description

# key: (first name, last name, login)
TEAM = {  # Team key to first name, last name and OpenProject login
    "aryan": ("Aryan", "Pandit", "apandit"),  # Aryan Pandit
    "sam": ("Sam", "Spencer", "sspencer"),  # Sam Spencer
    "liam": ("Liam", "Madgett", "lmadgett"),  # Liam Madgett
    "ali": ("Ali", "Mirzakhalili", "amirzakhalili"),  # Ali Mirzakhalili
}  # End of the team
EMAIL_DOMAIN = "example.com"   # placeholder addresses for the local accounts

# Level 2 deliverables (Epics) and their level 3 work packages (Tasks).
# Task tuple: (code, name, working days, work hours, R = assignee, A = accountable,
#              predecessors, done in Phase 1?, WBS dictionary text)
# Durations are working days (Mon-Fri). Work packages stay at or under 10 working days.
WBS = [  # The ten level-2 deliverables with their work packages
    # Deliverable 1.1 (level 2, an Epic); accountable Aryan
    ("1.1", "Project definition (Phase 1)", "aryan",
     # What deliverable 1.1 covers; its work packages follow
     "Phase 1 deliverables, submitted October 8, 2026 (scope statement section 4, items 1-6).", [
         # WBS 1.1.1: 4 days, 6 h; R Sam, A Aryan; no predecessors; done in Phase 1
         ("1.1.1", "Project proposal (Figure 2.5A form)", 4, 6, "sam", "aryan", [], True,
          # WBS dictionary text for 1.1.1
          "Sponsor, project classification, business problem, deliverables, success measures and "
          "resource estimate on the Figure 2.5A form."),  # Rest of the WBS dictionary text
         # WBS 1.1.2: 4 days, 6 h; R Ali, A Aryan; after 1.1.1; done in Phase 1
         ("1.1.2", "Brief risk assessment (Figure 2.5B form)", 4, 6, "ali", "aryan", ["1.1.1"], True,
          "Four major risks rated for probability and impact."),  # WBS dictionary text for 1.1.2
         # WBS 1.1.3: 6 days, 10 h; R Aryan, A Aryan; after 1.1.1; done in Phase 1
         ("1.1.3", "Project scope statement", 6, 10, "aryan", "aryan", ["1.1.1"], True,
          # WBS dictionary text for 1.1.3
          "Objective, product scope, justification, deliverables, milestones, technical requirements, "
          # Rest of the WBS dictionary text
          "limits and exclusions, acceptance criteria and priority trade-offs."),
         # WBS 1.1.4: 3 days, 6 h; R Liam, A Aryan; after 1.1.3; done in Phase 1
         ("1.1.4", "Context-level data flow diagram", 3, 6, "liam", "aryan", ["1.1.3"], True,
          # WBS dictionary text for 1.1.4
          "TRFD as a single process with Reddit, App Store, Google Maps, the OC Transpo GTFS feed, "
          # Rest of the WBS dictionary text
          "customer experience staff and transit users as external entities."),
         # WBS 1.1.5: 2 days, 3 h; R Aryan, A Aryan; after 1.1.3; done in Phase 1
         ("1.1.5", "RACI matrix", 2, 3, "aryan", "aryan", ["1.1.3"], True,
          # WBS dictionary text for 1.1.5
          "Responsibility matrix for 14 project activities across the four team members."),
         # WBS 1.1.6: 4 days, 8 h; R Liam, A Sam
         ("1.1.6", "Phase 1 presentation video (5 min)", 4, 8, "liam", "sam",
          ["1.1.2", "1.1.4", "1.1.5"], True,  # After 1.1.2, 1.1.4 and 1.1.5; done in Phase 1
          # WBS dictionary text for 1.1.6
          "Prerecorded five-minute presentation of the Phase 1 report."),
     ]),  # End of deliverable 1.1
    # Deliverable 1.2 (level 2, an Epic); accountable Aryan
    ("1.2", "Project planning and control (Phase 2)", "aryan",
     # What deliverable 1.2 covers; its work packages follow
     "Phase 2 project management deliverables.", [
         # WBS 1.2.1: 2 days, 3 h; R Ali, A Aryan; after M1; Phase 2 work
         ("1.2.1", "Development methodology selection", 2, 3, "ali", "aryan", ["M1"], False,
          # WBS dictionary text for 1.2.1
          "Choose and justify the development methodology; it fixes the WBS model and the iteration plan."),
         # WBS 1.2.2: 3 days, 5 h; R Sam, A Aryan; after M1; Phase 2 work
         ("1.2.2", "Project charter", 3, 5, "sam", "aryan", ["M1"], False,
          # WBS dictionary text for 1.2.2
          "Authorizes the project: objective, sponsor, project manager authority, stakeholders, "
          "milestones, high-level budget and sign-off."),  # Rest of the WBS dictionary text
         # WBS 1.2.3: 5 days, 8 h; R Aryan, A Aryan
         ("1.2.3", "Work breakdown structure (OpenProject, API script)", 5, 8, "aryan", "aryan",
          ["1.2.1"], False,  # After 1.2.1; Phase 2 work
          # WBS dictionary text for 1.2.3
          "This structure: deliverable-oriented WBS coded 1.x.y with work packages of at most "
          # Rest of the WBS dictionary text
          "10 working days, built in OpenProject through the API v3."),
         # WBS 1.2.4: 3 days, 6 h; R Liam, A Aryan; after 1.2.3; Phase 2 work
         ("1.2.4", "Project network diagram and schedule", 3, 6, "liam", "aryan", ["1.2.3"], False,
          # WBS dictionary text for 1.2.4
          "Activity-on-node network from the WBS relations, with critical path and slack."),
         # WBS 1.2.5: 3 days, 4 h; R Ali, A Aryan; after 1.2.2; Phase 2 work
         ("1.2.5", "Project communication plan", 3, 4, "ali", "aryan", ["1.2.2"], False,
          # WBS dictionary text for 1.2.5
          "Stakeholders, information needs, owners, channels and frequency."),
         # WBS 1.2.6: its values continue on the next line
         ("1.2.6", "Budget estimate report (baseline, contingency and management reserves)",
          # 3 days, 6 h; R Sam, A Aryan; after 1.2.4; Phase 2 work
          3, 6, "sam", "aryan", ["1.2.4"], False,
          # WBS dictionary text for 1.2.6
          "Time-phased budget baseline from WBS work hours, plus contingency and management reserves."),
         # WBS 1.2.7: its values continue on the next line
         ("1.2.7", "Risk analysis portfolio (RBS, risk register and response matrix, severity matrix)",
          # 6 days, 9 h; R Sam, A Aryan; after 1.2.3; Phase 2 work
          6, 9, "sam", "aryan", ["1.2.3"], False,
          # WBS dictionary text for 1.2.7
          "Expands the four Phase 1 risks into a risk breakdown structure, a risk register with "
          "response matrix, and a risk severity matrix."),  # Rest of the WBS dictionary text
         # WBS 1.2.8: 3 days, 6 h; R Aryan, A Aryan
         ("1.2.8", "Risk analysis simulation (Monte Carlo / PERT)", 3, 6, "aryan", "aryan",
          ["1.2.4", "1.2.7"], False,  # After 1.2.4 and 1.2.7; Phase 2 work
          # WBS dictionary text for 1.2.8
          "Three-point estimates on the network; probability of finishing by December 5, 2026."),
     ]),  # End of deliverable 1.2
    # Deliverable 1.3 (level 2, an Epic); accountable Sam
    ("1.3", "Requirements and analysis", "sam",
     # What deliverable 1.3 covers; its work packages follow
     "Requirements baseline for milestone M2.", [
         # WBS 1.3.1: 6 days, 9 h; R Ali, A Sam; after M1; Phase 2 work
         ("1.3.1", "Requirements specification and user stories", 6, 9, "ali", "sam", ["M1"], False,
          # WBS dictionary text for 1.3.1
          "Functional and non-functional requirements and user stories for executives, customer "
          # Rest of the WBS dictionary text
          "experience staff and administrators. Traces to technical requirements TR1-TR12."),
         # WBS 1.3.2: 2 days, 4 h; R Liam, A Sam; after 1.3.1; Phase 2 work
         ("1.3.2", "Level-0 data flow diagram", 2, 4, "liam", "sam", ["1.3.1"], False,
          # WBS dictionary text for 1.3.2
          "Decomposes the context DFD into collection, sentiment scoring, tagging, alerting and "
          "reporting processes and their data stores."),  # Rest of the WBS dictionary text
         # WBS 1.3.3: 5 days, 4 h; R Aryan, A Sam; after M1; Phase 2 work
         ("1.3.3", "Source API access and GTFS feed set-up", 5, 4, "aryan", "sam", ["M1"], False,
          # WBS dictionary text for 1.3.3
          "Request Reddit API approval, set up App Store and Google Maps access, load the OC Transpo "
          # Rest of the WBS dictionary text
          "GTFS feed; prepare the anonymized sample dataset for any source that is denied "
          "(TR10, risk 4, exclusion 10)."),  # Rest of the WBS dictionary text
     ]),  # End of deliverable 1.3
    ("1.4", "System design", "ali",  # Deliverable 1.4 (level 2, an Epic); accountable Ali
     "Design baseline for milestone M3.", [  # What deliverable 1.4 covers; its work packages follow
         # WBS 1.4.1: 4 days, 6 h; R Ali, A Ali; after M2; Phase 2 work
         ("1.4.1", "System architecture", 4, 6, "ali", "ali", ["M2"], False,
          # WBS dictionary text for 1.4.1
          "Component and deployment architecture on free-tier cloud services only (TR12)."),
         # WBS 1.4.2: 4 days, 6 h; R Sam, A Sam; after 1.4.1; Phase 2 work
         ("1.4.2", "ERD and data dictionary (schema-on-write / ETL)", 4, 6, "sam", "sam", ["1.4.1"], False,
          # WBS dictionary text for 1.4.2
          "Feedback, source, route, stop, tag, override, alert and user entities with field definitions."),
         # WBS 1.4.3: 2 days, 3 h; R Aryan, A Ali; after 1.4.1; Phase 2 work
         ("1.4.3", "Data pipeline diagram", 2, 3, "aryan", "ali", ["1.4.1"], False,
          # WBS dictionary text for 1.4.3
          "Nightly flow: collect, relevance filter, de-duplicate, strip PII, score, tag, store, alert."),
         # WBS 1.4.4: 5 days, 6 h; R Liam, A Liam; after M2; Phase 2 work
         ("1.4.4", "Dashboard UI wireframes", 5, 6, "liam", "liam", ["M2"], False,
          # WBS dictionary text for 1.4.4
          "Hotspot map, trend charts, feedback table, retagging screen and alert settings."),
         # WBS 1.4.5: 3 days, 4 h; R Ali, A Ali; after 1.4.1; Phase 2 work
         ("1.4.5", "API specification", 3, 4, "ali", "ali", ["1.4.1"], False,
          # WBS dictionary text for 1.4.5
          "Endpoints between the pipeline, the database and the dashboard."),
     ]),  # End of deliverable 1.4
    ("1.5", "Collection service", "ali",  # Deliverable 1.5 (level 2, an Epic); accountable Ali
     # What deliverable 1.5 covers; its work packages follow
     "Scope deliverable 7: nightly collection from all three sources into unified records.", [
         # WBS 1.5.1: 3 days, 6 h; R Sam, A Ali; after M3 and 1.3.3; Phase 2 work
         ("1.5.1", "Reddit connector", 3, 6, "sam", "ali", ["M3", "1.3.3"], False,
          # WBS dictionary text for 1.5.1
          "Official Reddit API within published rate limits (TR10)."),
         # WBS 1.5.2: 3 days, 5 h; R Aryan, A Ali; after M3 and 1.3.3; Phase 2 work
         ("1.5.2", "App Store reviews connector", 3, 5, "aryan", "ali", ["M3", "1.3.3"], False,
          # WBS dictionary text for 1.5.2
          "Public app store reviews of the OC Transpo app (TR10)."),
         # WBS 1.5.3: 3 days, 5 h; R Ali, A Ali; after M3 and 1.3.3; Phase 2 work
         ("1.5.3", "Google Maps station reviews connector", 3, 5, "ali", "ali", ["M3", "1.3.3"], False,
          # WBS dictionary text for 1.5.3
          "Places API reviews for O-Train and transitway stations; at most five reviews per place (TR10)."),
         # WBS 1.5.4: 2 days, 5 h; R Sam, A Sam
         ("1.5.4", "Record normalization and cross-source de-duplication", 2, 5, "sam", "sam",
          ["1.5.1", "1.5.2", "1.5.3"], False,  # After 1.5.1, 1.5.2 and 1.5.3; Phase 2 work
          # WBS dictionary text for 1.5.4
          "Common record of text, timestamp and source; removes items found in more than one source (TR1)."),
         # WBS 1.5.5: 2 days, 4 h; R Aryan, A Ali; after 1.5.4; Phase 2 work
         ("1.5.5", "Transit relevance filter", 2, 4, "aryan", "ali", ["1.5.4"], False,
          # WBS dictionary text for 1.5.5
          "Discards off-topic posts from general-purpose forums before analysis (TR2)."),
         # WBS 1.5.6: 2 days, 5 h; R Ali, A Ali; after 1.5.4; Phase 2 work
         ("1.5.6", "PII scrubber", 2, 5, "ali", "ali", ["1.5.4"], False,
          # WBS dictionary text for 1.5.6
          "Removes usernames, handles, names and contact details before storage (TR9, risk 3)."),
         # WBS 1.5.7: 1 days, 4 h; R Ali, A Aryan
         ("1.5.7", "Nightly scheduler and free-tier deployment", 1, 4, "ali", "aryan",
          ["1.5.5", "1.5.6"], False,  # After 1.5.5 and 1.5.6; Phase 2 work
          # WBS dictionary text for 1.5.7
          "Daily batch that finishes before 06:00 local time on free-tier services (TR8, TR12)."),
     ]),  # End of deliverable 1.5
    ("1.6", "Sentiment engine", "ali",  # Deliverable 1.6 (level 2, an Epic); accountable Ali
     # What deliverable 1.6 covers; its work packages follow
     "Scope deliverable 8: sentiment scoring with confidence scores.", [
         # WBS 1.6.1: 10 days, 10 h; R Liam, A Ali; after 1.3.3; Phase 2 work
         ("1.6.1", "Validation set labelling (500 items)", 10, 10, "liam", "ali", ["1.3.3"], False,
          # WBS dictionary text for 1.6.1
          "Team-labelled set of 500 items used to measure sentiment agreement (TR3)."),
         # WBS 1.6.2: 3 days, 6 h; R Ali, A Ali; after M3; Phase 2 work
         ("1.6.2", "Baseline sentiment classifier", 3, 6, "ali", "ali", ["M3"], False,
          # WBS dictionary text for 1.6.2
          "Negative / neutral / positive classification of each record."),
         # WBS 1.6.3: 3 days, 5 h; R Aryan, A Ali; after 1.6.2; Phase 2 work
         ("1.6.3", "Sarcasm and slang handling", 3, 5, "aryan", "ali", ["1.6.2"], False,
          # WBS dictionary text for 1.6.3
          "Rules and examples for sarcastic and colloquial transit posts (risk 1)."),
         # WBS 1.6.4: 2 days, 3 h; R Sam, A Ali; after 1.6.2; Phase 2 work
         ("1.6.4", "Confidence scoring", 2, 3, "sam", "ali", ["1.6.2"], False,
          "Confidence score attached to every classification."),  # WBS dictionary text for 1.6.4
         # WBS 1.6.5: 2 days, 6 h; R Ali, A Ali
         ("1.6.5", "Validation run and tuning (80% agreement)", 2, 6, "ali", "ali",
          ["1.6.1", "1.6.3", "1.6.4"], False,  # After 1.6.1, 1.6.3 and 1.6.4; Phase 2 work
          # WBS dictionary text for 1.6.5
          "At least 80% agreement with the validation set (TR3, acceptance criterion 2)."),
     ]),  # End of deliverable 1.6
    ("1.7", "Tagging module", "sam",  # Deliverable 1.7 (level 2, an Epic); accountable Sam
     # What deliverable 1.7 covers; its work packages follow
     "Scope deliverable 9: route, stop and issue tagging.", [
         # WBS 1.7.1: 3 days, 5 h; R Liam, A Sam; after M3 and 1.3.3; Phase 2 work
         ("1.7.1", "GTFS loader and colloquial alias dictionary", 3, 5, "liam", "sam", ["M3", "1.3.3"], False,
          # WBS dictionary text for 1.7.1
          "Routes and stops from the published GTFS feed plus forms such as \"the 97\" or \"Tunney's\" (TR4)."),
         # WBS 1.7.2: 4 days, 6 h; R Sam, A Ali; after 1.7.1; Phase 2 work
         ("1.7.2", "Route and stop resolver", 4, 6, "sam", "ali", ["1.7.1"], False,
          # WBS dictionary text for 1.7.2
          "Resolves free text to a route and stop; at least 70% resolved automatically "
          "(TR4, risk 2, acceptance criterion 3)."),  # Rest of the WBS dictionary text
         # WBS 1.7.3: 3 days, 5 h; R Aryan, A Ali; after M3; Phase 2 work
         ("1.7.3", "Issue category classifier", 3, 5, "aryan", "ali", ["M3"], False,
          # WBS dictionary text for 1.7.3
          "Delays, cleanliness, safety, driver conduct, accessibility and fares."),
         # WBS 1.7.4: 2 days, 3 h; R Liam, A Sam; after 1.7.2; Phase 2 work
         ("1.7.4", "Manual tagging queue", 2, 3, "liam", "sam", ["1.7.2"], False,
          # WBS dictionary text for 1.7.4
          "Items that cannot be resolved with confidence are queued instead of guessed (TR4)."),
     ]),  # End of deliverable 1.7
    ("1.8", "Dashboard", "liam",  # Deliverable 1.8 (level 2, an Epic); accountable Liam
     # What deliverable 1.8 covers; its work packages follow
     "Scope deliverables 10 and 11: web dashboard and alerting.", [
         # WBS 1.8.1: 5 days, 7 h; R Sam, A Ali; after M3; Phase 2 work
         ("1.8.1", "Dashboard back end and role-based access", 5, 7, "sam", "ali", ["M3"], False,
          # WBS dictionary text for 1.8.1
          "Read-only executives; staff can view and override; administrators manage users, "
          "sources and thresholds (TR6)."),  # Rest of the WBS dictionary text
         # WBS 1.8.2: 4 days, 6 h; R Liam, A Liam; after 1.8.1; Phase 2 work
         ("1.8.2", "Geographic hotspot map", 4, 6, "liam", "liam", ["1.8.1"], False,
          "Map of negative feedback by route and stop."),  # WBS dictionary text for 1.8.2
         # WBS 1.8.3: 3 days, 4 h; R Aryan, A Liam; after 1.8.1; Phase 2 work
         ("1.8.3", "Sentiment trend charts", 3, 4, "aryan", "liam", ["1.8.1"], False,
          "Trends by route and issue category."),  # WBS dictionary text for 1.8.3
         # WBS 1.8.4: 3 days, 4 h; R Liam, A Liam; after 1.8.1; Phase 2 work
         ("1.8.4", "Filterable feedback table", 3, 4, "liam", "liam", ["1.8.1"], False,
          # WBS dictionary text for 1.8.4
          "Filter by source, date, route, stop, category and sentiment."),
         # WBS 1.8.5: 2 days, 4 h; R Aryan, A Liam; after 1.8.4 and 1.7.4; Phase 2 work
         ("1.8.5", "Retagging and override screen", 2, 4, "aryan", "liam", ["1.8.4", "1.7.4"], False,
          # WBS dictionary text for 1.8.5
          "Staff override sentiment and tags; overrides kept for retraining (TR5)."),
         # WBS 1.8.6: 2 days, 4 h; R Ali, A Ali; after 1.8.1 and M4; Phase 2 work
         ("1.8.6", "Threshold-based alerting", 2, 4, "ali", "ali", ["1.8.1", "M4"], False,
          # WBS dictionary text for 1.8.6
          "Configurable alerts on negative-feedback volume (scope deliverable 11)."),
         # WBS 1.8.7: 2 days, 3 h; R Aryan, A Liam
         ("1.8.7", "WCAG 2.1 AA accessibility review", 2, 3, "aryan", "liam",
          # After 1.8.2, 1.8.3, 1.8.4 and 1.8.5; Phase 2 work
          ["1.8.2", "1.8.3", "1.8.4", "1.8.5"], False,
          "Accessibility conformance check and fixes (TR11)."),  # WBS dictionary text for 1.8.7
         # WBS 1.8.8: 3 days, 4 h; R Sam, A Sam
         ("1.8.8", "End-to-end component integration", 3, 4, "sam", "sam",
          # After M4, 1.7.3, 1.8.5 and 1.8.6; Phase 2 work
          ["M4", "1.7.3", "1.8.5", "1.8.6"], False,
          # WBS dictionary text for 1.8.8
          "Pipeline, tagging, database and dashboard working together on collected data."),
     ]),  # End of deliverable 1.8
    # Deliverable 1.9 (level 2, an Epic); accountable Aryan
    ("1.9", "Testing and quality assurance", "aryan",
     # What deliverable 1.9 covers; its work packages follow
     "Testing reports: static and dynamic code analysis, performance and acceptance tests.", [
         # WBS 1.9.1: 3 days, 3 h; R Aryan, A Aryan; after M2; Phase 2 work
         ("1.9.1", "Test strategy and plan", 3, 3, "aryan", "aryan", ["M2"], False,
          # WBS dictionary text for 1.9.1
          "Test levels, tools, entry and exit criteria, traceability to requirements."),
         # WBS 1.9.2: 2 days, 4 h; R Liam, A Liam; after M4; Phase 2 work
         ("1.9.2", "Static code analysis report", 2, 4, "liam", "liam", ["M4"], False,
          # WBS dictionary text for 1.9.2
          "Linting and static analysis of the pipeline and dashboard code."),
         # WBS 1.9.3: 3 days, 6 h; R Sam
         ("1.9.3", "Dynamic code analysis report (unit and integration tests, coverage)", 3, 6, "sam",
          "liam", ["1.9.1", "1.8.8"], False,  # A Liam; after 1.9.1 and 1.8.8; Phase 2 work
          "Unit and integration test results with coverage."),  # WBS dictionary text for 1.9.3
         # WBS 1.9.4: 2 days, 3 h; R Aryan
         ("1.9.4", "Performance tests (3 s page load, nightly cycle before 06:00)", 2, 3, "aryan",
          "aryan", ["1.8.8"], False,  # A Aryan; after 1.8.8; Phase 2 work
          # WBS dictionary text for 1.9.4
          "Dashboard pages with 12 months of data and the nightly cycle duration (TR7, TR8)."),
         # WBS 1.9.5: 5 days, 2 h; R Aryan, A Aryan
         ("1.9.5", "Five consecutive unattended daily collection cycles", 5, 2, "aryan", "aryan",
          ["M4"], False,  # After M4; Phase 2 work
          # WBS dictionary text for 1.9.5
          "Collection runs five days in a row without manual intervention (acceptance criterion 1)."),
         # WBS 1.9.6: 3 days, 4 h; R Liam, A Aryan
         ("1.9.6", "Defect fixing and regression testing", 3, 4, "liam", "aryan",
          ["1.9.2", "1.9.3", "1.9.4"], False,  # After 1.9.2, 1.9.3 and 1.9.4; Phase 2 work
          # WBS dictionary text for 1.9.6
          "Fix defects found by the test reports and re-run the affected tests."),
     ]),  # End of deliverable 1.9
    ("1.10", "Project closure", "ali",  # Deliverable 1.10 (level 2, an Epic); accountable Ali
     # What deliverable 1.10 covers; its work packages follow
     "Scope deliverables 12 and 13: documentation, final report and demonstration.", [
         # WBS 1.10.1: 3 days, 10 h; R Ali, A Ali
         ("1.10.1", "Final report and technical documentation", 3, 10, "ali", "ali",
          # After 1.2.5, 1.2.6, 1.2.8, 1.9.3 and 1.9.4; Phase 2 work
          ["1.2.5", "1.2.6", "1.2.8", "1.9.3", "1.9.4"], False,
          # WBS dictionary text for 1.10.1
          "Architecture diagram, data model, API specification and the Phase 2 report."),
         # WBS 1.10.2: 4 days, 6 h; R Liam, A Sam; after 1.8.8; Phase 2 work
         ("1.10.2", "Demonstration preparation", 4, 6, "liam", "sam", ["1.8.8"], False,
          "Demo script and data for the live demonstration."),  # WBS dictionary text for 1.10.2
         # WBS 1.10.3: 1 days, 3 h; R Sam, A Aryan; after M5; Phase 2 work
         ("1.10.3", "Lessons learned report", 1, 3, "sam", "aryan", ["M5"], False,
          "What worked, what did not, and recommendations."),  # WBS dictionary text for 1.10.3
     ]),  # End of deliverable 1.10
]  # End of the WBS

# Phase 1 scope statement milestones: (code, name, date, accountable, predecessors,
#                                      done?, create after this level-2 element)
MILESTONES = [  # The six milestones
    # M1: fixed date Oct 8, 2026; A Aryan
    ("M1", "Phase 1 report and video submitted", dt.date(2026, 10, 8), "aryan",
     ["1.1.6"], True, "1.1"),  # After 1.1.6; created as closed; listed after deliverable 1.1
    # M2: fixed date Oct 22, 2026; A Sam
    ("M2", "Requirements specification and WBS complete", dt.date(2026, 10, 22), "sam",
     # After 1.2.3 and 1.3.2; created as open; listed after deliverable 1.3
     ["1.2.3", "1.3.2"], False, "1.3"),
    # M3: fixed date Nov 5, 2026; A Ali
    ("M3", "Architecture, data model and interface wireframes approved", dt.date(2026, 11, 5), "ali",
     # After 1.4.2, 1.4.3, 1.4.4 and 1.4.5; created as open; listed after deliverable 1.4
     ["1.4.2", "1.4.3", "1.4.4", "1.4.5"], False, "1.4"),
    # M4: fixed date Nov 19, 2026; A Sam
    ("M4", "Collection and sentiment pipeline running on sample data", dt.date(2026, 11, 19), "sam",
     # After 1.5.7 and 1.6.5; created as open; listed after deliverable 1.6
     ["1.5.7", "1.6.5"], False, "1.6"),
    # M5: fixed date Dec 3, 2026; A Liam
    ("M5", "Dashboard prototype functional end to end", dt.date(2026, 12, 3), "liam",
     # After 1.8.7, 1.8.8 and 1.9.5; created as open; listed after deliverable 1.8
     ["1.8.7", "1.8.8", "1.9.5"], False, "1.8"),
    # M6: fixed date Dec 5, 2026; A Sam
    ("M6", "Final report and demonstration", dt.date(2026, 12, 5), "sam",
     # After 1.9.6, 1.10.1, 1.10.2 and 1.10.3; created as open; listed after deliverable 1.10
     ["1.9.6", "1.10.1", "1.10.2", "1.10.3"], False, "1.10"),
]  # End of the milestones

# ---------------------------------------------------------------------------
# 2. Schedule: forward pass on OpenProject's working-day calendar
#    (Monday-Friday by default; replaced by the instance's own settings when connected)
# ---------------------------------------------------------------------------

WORKING_WEEKDAYS = {0, 1, 2, 3, 4}  # Monday (0) to Friday (4) are working days
NON_WORKING_DATES = set()  # Holidays; filled in from OpenProject when connected


def is_workday(d):  # True for a working day
    # A working weekday that is not a holiday
    return d.weekday() in WORKING_WEEKDAYS and d not in NON_WORKING_DATES


def next_workday(d):  # The next working day after d
    d += dt.timedelta(days=1)  # Start with the next calendar day
    while not is_workday(d):  # Skip weekends and holidays
        d += dt.timedelta(days=1)  # One more day
    return d  # The working day found


def on_or_after_workday(d):  # d itself if it is a working day, else the next one
    while not is_workday(d):  # Skip weekends and holidays
        d += dt.timedelta(days=1)  # One more day
    return d  # The working day found


def finish_after(start, days):  # Last day of a task of the given length that starts on start
    d = start  # Day 1 is the start day
    for _ in range(days - 1):  # Each further day
        d = next_workday(d)  # Move to the next working day
    return d  # The finish day


def build_items():  # Flatten the WBS and milestones into one checked list
    """Flatten WBS + milestones into an ordered list of dicts (creation order = WBS order)."""
    items = []  # Output list
    by_epic_milestones = {}  # Deliverable code to the milestones listed after it
    for m in MILESTONES:  # Each milestone
        # Group it by the deliverable it follows in the list
        by_epic_milestones.setdefault(m[6], []).append(m)
    for code, name, acc, desc, tasks in WBS:  # Each deliverable
        # The deliverable itself (level 2)
        items.append(dict(kind="epic", code=code, name=name, A=acc, R=None, preds=[],
                          # Done when all its work packages are done
                          done=all(t[7] for t in tasks), desc=desc, level=2, days=None, hours=None,
                          parent=None))  # Top level
        for (tcode, tname, days, hours, r, a, preds, done, tdesc) in tasks:  # Each work package
            if days > 10:  # Too long for one work package
                # The WBS rule is at most 10 working days
                raise SystemExit(f"{tcode}: work packages must be 10 working days or less")
            # The work package (level 3)
            items.append(dict(kind="task", code=tcode, name=tname, days=days, hours=hours, R=r, A=a,
                              # Its predecessors, status, text and parent
                              preds=list(preds), done=done, desc=tdesc, level=3, parent=code))
        # Milestones listed after this deliverable
        for (mcode, mname, mdate, a, preds, done, _after) in by_epic_milestones.get(code, []):
            # The milestone (level 2)
            items.append(dict(kind="milestone", code=mcode, name=mname, date=mdate, A=a, R=None,
                              # Its predecessors, status and text
                              preds=list(preds), done=done, desc="Phase 1 scope statement milestone.",
                              level=2, days=0, hours=0, parent=None))  # No duration and no work
    codes = [i["code"] for i in items]  # Every code
    if len(codes) != len(set(codes)):  # A code appears twice
        raise SystemExit("Duplicate WBS codes")  # Stop
    known = set(codes)  # Codes that exist
    for i in items:  # Check every item
        for p in i["preds"]:  # Each predecessor
            if p not in known:  # It must be a known code
                raise SystemExit(f"{i['code']}: unknown predecessor {p}")  # Stop on a typo
        for who in (i["R"], i["A"]):  # Responsible and accountable
            if who and who not in TEAM:  # They must be team members
                raise SystemExit(f"{i['code']}: unknown team member {who}")  # Stop on a typo
    return items  # Checked items in WBS order


def topo_order(items):  # Codes ordered so predecessors come first
    by = {i["code"]: i for i in items}  # Code to item
    seen, order, stack = set(), [], set()  # Placed codes, the result, and the current path

    def visit(c):  # Depth-first visit of one code
        if c in seen:  # Already placed
            return  # Nothing to do
        if c in stack:  # Met again on the current path
            raise SystemExit(f"Dependency loop at {c}")  # That is a dependency loop
        stack.add(c)  # Now on the path
        for p in by[c]["preds"]:  # Visit the predecessors first
            visit(p)  # Recurse
        stack.discard(c)  # Off the path
        seen.add(c)  # Placed
        order.append(c)  # After all its predecessors

    for i in items:  # Every item
        if i["kind"] != "epic":  # Deliverables take their dates from their children
            visit(i["code"])  # Place it
    return order  # Dependency order


def schedule(items):  # Forward pass: start and finish dates for every item
    by = {i["code"]: i for i in items}  # Code to item
    for c in topo_order(items):  # Predecessors first
        i = by[c]  # The item
        # Latest finish among its predecessors
        latest = max((by[p]["finish"] for p in i["preds"]), default=None)
        if i["kind"] == "milestone":  # A milestone keeps its fixed date
            # Its predecessors must finish before it
            if latest is not None and not latest < i["date"]:
                # Explain the conflict
                raise SystemExit(f"{c} on {i['date']} is not after its predecessors (finish {latest}). "
                                 "Shorten the work or move the milestone.")  # How to fix it
            i["start"] = i["finish"] = i["date"]  # It starts and ends on its date
        else:  # A work package
            # The working day after its predecessors, or the project start
            i["start"] = next_workday(latest) if latest else on_or_after_workday(PROJECT_START)
            i["finish"] = finish_after(i["start"], i["days"])  # Finish after its duration
    for e in items:  # Then the deliverables
        if e["kind"] == "epic":  # Each deliverable
            kids = [k for k in items if k["parent"] == e["code"]]  # Its work packages
            e["start"] = min(k["start"] for k in kids)  # Earliest child start
            e["finish"] = max(k["finish"] for k in kids)  # Latest child finish
            e["hours"] = sum(k["hours"] for k in kids)  # Total work
            e["days"] = None  # No duration of its own
    return items  # Scheduled items


def person(key):  # Full name of a team member
    if not key:  # No one
        return ""  # Empty text
    f, l, _ = TEAM[key]  # First and last name
    return f"{f} {l}"  # For example "Aryan Pandit"


def dictionary_text(i):  # Markdown WBS dictionary entry for one item
    # Bold title, then the description
    lines = [f"**WBS {i['code']} - {i['name']}**", "", i["desc"], ""]
    if i["kind"] == "task":  # A work package
        # Duration and work
        lines.append(f"* Duration: {i['days']} working days; work: {i['hours']} h")
        # Its R and A
        lines.append(f"* Responsible (R): {person(i['R'])}; Accountable (A): {person(i['A'])}")
    elif i["kind"] == "epic":  # A deliverable
        lines.append(f"* Level-2 deliverable; total work {i['hours']} h")  # Total work
        lines.append(f"* Accountable (A): {person(i['A'])}")  # Its A
    else:  # A milestone
        # Its date, such as "October 8, 2026"
        lines.append(f"* Date: {i['date']:%B} {i['date'].day}, {i['date'].year}")
        lines.append(f"* Accountable (A): {person(i['A'])}")  # Its A
    if i["preds"]:  # It has predecessors
        lines.append(f"* Predecessors (finish-to-start): {', '.join(i['preds'])}")  # List them
    if i["done"]:  # Completed work
        lines.append("* Status: completed in Phase 1")  # Say so
    return "\n".join(lines)  # One Markdown text


def write_csv(items, path):  # Write the WBS dictionary CSV
    # utf-8-sig so Excel shows special characters correctly
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)  # CSV writer
        # Header row
        w.writerow(["WBS code", "Level", "Name", "Type", "Start", "Finish", "Duration (working days)",
                    # More headers
                    "Work (h)", "Responsible (R)", "Accountable (A)", "Predecessors", "Status", "Description"])
        # A row for the whole project (level 1)
        w.writerow(["1", 1, PROJECT_NAME, "Project", items_start(items), items_finish(items), "",
                    # Total work, and the project manager as accountable
                    sum(i["hours"] for i in items if i["kind"] == "task"), "", person("aryan"), "", "", ""])
        for i in items:  # One row per item
            # Code, and the level (blank for milestones)
            w.writerow([i["code"], i["level"] if i["kind"] != "milestone" else "",
                        # Name and type
                        i["name"], {"epic": "Deliverable (Epic)", "task": "Work package (Task)",
                                    # The type is looked up from the kind
                                    "milestone": "Milestone"}[i["kind"]],
                        i["start"].isoformat(), i["finish"].isoformat(),  # Start and finish dates
                        # Duration: days, 0 for milestones, blank for deliverables
                        i["days"] if i["kind"] == "task" else (0 if i["kind"] == "milestone" else ""),
                        # Work hours, blank for milestones
                        i["hours"] if i["kind"] != "milestone" else "",
                        # R, A and the predecessors
                        person(i["R"]), person(i["A"]), ", ".join(i["preds"]),
                        "Done" if i["done"] else "Planned",  # Status
                        i["desc"]])  # Description


def items_start(items):  # Earliest start of all items
    return min(i["start"] for i in items).isoformat()  # As YYYY-MM-DD


def items_finish(items):  # Latest finish of all items
    return max(i["finish"] for i in items).isoformat()  # As YYYY-MM-DD


def print_outline(items):  # Print the WBS with its dates to the console
    # Level 1: the project
    print(f"\n1     {PROJECT_NAME}   {items_start(items)} -> {items_finish(items)}")
    for i in items:  # Each item
        if i["kind"] == "epic":  # A deliverable
            # Code, name, dates and work
            print(f"  {i['code']:<6} {i['name'][:58]:<58} {i['start']} -> {i['finish']}  {i['hours']:>3} h")
        elif i["kind"] == "task":  # A work package
            r = TEAM[i["R"]][0]  # First name of the responsible member
            # Code, name and dates
            print(f"    {i['code']:<7} {i['name'][:54]:<54} {i['start']} -> {i['finish']} "
                  # Duration, work and who is responsible
                  f"{i['days']:>2}d {i['hours']:>3} h  {r}")
        else:  # A milestone
            # Marked with * and shown with its date
            print(f"  {i['code']:<6} * {i['name'][:56]:<56} {i['date']}")
    totals = {}  # Hours per team member
    for i in items:  # Each item
        if i["kind"] == "task":  # Work packages only
            # Add its hours to its responsible member
            totals[i["R"]] = totals.get(i["R"], 0) + i["hours"]
    # Hours per person
    print("\nWork by team member: " + ", ".join(f"{person(k)} {v} h" for k, v in totals.items())
          + f"  (total {sum(totals.values())} h)")  # The total hours


# ---------------------------------------------------------------------------
# 3. OpenProject API v3 client
# ---------------------------------------------------------------------------


class ApiError(Exception):  # Error raised for an HTTP error response
    def __init__(self, status, method, path, body):  # Keep the request details
        # Status, method, path and parsed body
        self.status, self.method, self.path, self.body = status, method, path, body
        # Message: request, status and detail
        super().__init__(f"{method} {path} -> HTTP {status}: {self.detail()}")

    def detail(self):  # The most readable error message available
        b = self.body if isinstance(self.body, dict) else {}  # Parsed JSON body, if any
        # Messages of the embedded errors
        msgs = [e.get("message", "") for e in b.get("_embedded", {}).get("errors", [])]
        # Embedded messages, else the main message, else the raw body
        return "; ".join(m for m in msgs if m) or b.get("message") or str(self.body)[:300]


class Unauthorized(ApiError):  # HTTP 401: the token was rejected
    pass  # Nothing to add


class _NoRedirect(urllib.request.HTTPRedirectHandler):  # Do not follow redirects automatically
    def redirect_request(self, *args, **kwargs):  # Called when a redirect arrives
        return None   # let 302/303 come back to us (project copy returns a job status link)


class OpenProject:  # Small client for the OpenProject API v3
    def __init__(self, url, token, verbose=True):  # Set up the client
        self.url = url.rstrip("/")  # Base address without a trailing slash
        self.token = token  # API token
        self.verbose = verbose  # Print every request?
        self.auth = None  # Authorization header, set by login()
        # HTTP opener that hands redirects back
        self.opener = urllib.request.build_opener(_NoRedirect)
        self.calls = 0  # Requests sent

    # Send one request and return the parsed JSON
    def request(self, method, path, body=None, note=""):
        # JSON body as bytes, or None
        data = json.dumps(body).encode("utf-8") if body is not None else None
        self.calls += 1  # Count it
        req = urllib.request.Request(self.url + path, data=data, method=method)  # Build the request
        req.add_header("Accept", "application/hal+json")  # OpenProject answers in HAL JSON
        if data is not None:  # There is a body
            req.add_header("Content-Type", "application/json")  # Say it is JSON
        if self.auth:  # Signed in
            req.add_header("Authorization", self.auth)  # Send the credentials
        try:  # The request may fail
            with self.opener.open(req, timeout=120) as r:  # Send it, waiting at most 2 minutes
                # Success: status, body and headers
                status, raw, headers = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:  # An HTTP error status
            # Read its status, body and headers too
            status, raw, headers = e.code, e.read(), e.headers
        except urllib.error.URLError as e:  # The server could not be reached
            # Explain how to start it
            raise SystemExit(f"\nCould not reach {self.url} ({e.reason}).\n"
                             # Start Docker and the OpenProject container
                             "Start Docker Desktop and the OpenProject container, wait until "
                             # Then run the script again
                             f"{self.url} loads in the browser, then run this again.")
        try:  # The body may not be JSON
            # Parse it; an empty body gives {}
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:  # Not JSON
            parsed = raw.decode("utf-8", "replace")  # Keep it as text
        if self.verbose:  # Print the request
            shown = urllib.parse.unquote(path)  # Readable path
            # Id of a newly created object
            new_id = parsed.get("id") if isinstance(parsed, dict) and method == "POST" and status < 300 else None
            # New id and note, if any
            extra = (f"  #{new_id}" if new_id else "") + (f"  {note}" if note else "")
            print(f"    {method:<6} {shown[:100]}  -> {status}{extra}")  # Method, path and status
        if status in (301, 302, 303, 307):  # A redirect
            return {"_location": headers.get("Location", "")}  # Return where it points
        if status == 401:  # Not authorized
            raise Unauthorized(status, method, path, parsed)  # Raise the specific error
        if status >= 400:  # Any other error
            raise ApiError(status, method, path, parsed)  # Raise the general error
        return parsed if isinstance(parsed, dict) else {}  # The JSON object

    def get(self, path):  # GET request
        return self.request("GET", path)  # Send it

    def post(self, path, body, note=""):  # POST request with a JSON body
        return self.request("POST", path, body, note)  # Send it

    def patch(self, path, body, note=""):  # PATCH request with a JSON body
        return self.request("PATCH", path, body, note)  # Send it

    def delete(self, path):  # DELETE request
        return self.request("DELETE", path)  # Send it

    def login(self):  # Find the authorization scheme that works with the token
        """API tokens work as Basic apikey:<token>; newer opapi- tokens may need Bearer."""
        # Basic authentication with the user name "apikey"
        schemes = [("Basic " + base64.b64encode(f"apikey:{self.token}".encode()).decode()),
                   f"Bearer {self.token}"]  # Bearer token alternative
        if self.token.startswith("opapi-"):  # Newer token format
            schemes.reverse()  # Try Bearer first
        for auth in schemes:  # Each scheme
            self.auth = auth  # Use it
            try:  # It may be rejected
                me = self.get("/api/v3/users/me")  # Ask who we are
            except Unauthorized:  # Rejected
                continue  # Try the next scheme
            if me.get("_type") == "User":  # Signed in as a real user
                return me  # Done
        # Both schemes failed
        raise SystemExit("\nOpenProject rejected the API token (HTTP 401). Create a new one under "
                         # How to create a new token
                         "your avatar > My account > Access tokens > + API token, and set OP_API_KEY again.")


def q(filters):  # Encode a filter list for a URL query string
    return urllib.parse.quote(json.dumps(filters))  # JSON, then percent-encoded


def elements(doc):  # Items of a HAL collection
    return doc.get("_embedded", {}).get("elements", [])  # An empty list when there are none


def href(doc):  # API link of a HAL object
    return doc["_links"]["self"]["href"]  # Its self link


def find_by_name(collection, *names):  # First object whose name matches one of the names
    by = {e.get("name", "").lower(): e for e in collection}  # Lower-case name to object
    for n in names:  # In order of preference
        if n.lower() in by:  # Found
            return by[n.lower()]  # Return it
    return None  # None of the names exist


# ---------------------------------------------------------------------------
# 4. Build steps
# ---------------------------------------------------------------------------

# Parts of the template project that are not copied
COPY_FLAGS = ["Members", "Versions", "Categories", "WorkPackages", "WorkPackageAttachments",
              # More parts of a project
              "WorkPackageShares", "Wiki", "WikiPageAttachments", "Forums", "Queries", "Boards",
              # The last parts
              "Overview", "Overviews", "Phases", "Storages", "StorageProjectFolders", "FileLinks"]
# Types that can hold children, in order of preference
PARENT_TYPES = ("Epic", "Summary task", "Phase", "Feature", "Task")


def step(title):  # Print a progress heading
    print(f"\n== {title}")  # A blank line, then "== title"


def project_types(op, project):  # Types enabled in a project: name to link
    # One request lists them
    return {t["name"]: href(t) for t in elements(op.get(f"/api/v3/projects/{project['id']}/types"))}


def find_template(op):  # Find a project to copy the type settings from
    """A project that already has Epic, Task and Milestone enabled (e.g. the Demo project)."""
    projects = elements(op.get("/api/v3/projects?pageSize=200"))  # Every project, up to 200
    projects.sort(key=lambda p: p.get("identifier") != "demo-project")  # The Demo project first
    for p in projects[:25]:  # Check at most 25
        if p.get("identifier") == PROJECT_IDENT:  # Not the TRFD project itself
            continue  # Skip it
        try:  # Its types may not be readable
            names = set(project_types(op, p))  # Its enabled type names
        except ApiError:  # Not allowed
            continue  # Skip it
        if {"Epic", "Task", "Milestone"} <= names:  # It has all three types
            return p  # Use it
    return None  # No template found


def wait_for_job(op, location, seconds=120):  # Wait for a background job to finish
    path = urllib.parse.urlparse(location).path or location  # Path of the job status link
    deadline = time.time() + seconds  # Give up after 2 minutes
    while time.time() < deadline:  # Until then
        job = op.get(path)  # Read the job status
        status = job.get("status")  # Its state
        if status == "success":  # Finished
            return True  # Done
        if status in ("failure", "error", "cancelled"):  # Failed
            print(f"    copy job {status}: {job.get('message', '')}")  # Report why
            return False  # Give up
        time.sleep(2)  # Check again in 2 seconds
    print("    copy job did not finish in time")  # Timed out
    return False  # Give up


def load_calendar(op):  # Read the instance's working days and holidays
    """Use the instance's working week and non-working days so the plan matches OpenProject."""
    global WORKING_WEEKDAYS, NON_WORKING_DATES  # Replace the module-level calendar
    try:  # The calendar endpoints may fail
        # The seven weekdays and whether each is worked
        week = elements(op.get("/api/v3/days/week"))
        # API days are 1 to 7; Python's are 0 to 6
        working = {d["day"] - 1 for d in week if d.get("working")}
        if working:  # Got an answer
            WORKING_WEEKDAYS = working  # Use it
        # From a month before the start
        span = [(PROJECT_START - dt.timedelta(days=31)).isoformat(),
                (PROJECT_START + dt.timedelta(days=200)).isoformat()]  # To 200 days after it
        days = elements(op.get("/api/v3/days/non_working?filters=" +  # Holidays in that span
                               # Between the two dates
                               q([{"date": {"operator": "<>d", "values": span}}])))
        # As date objects
        NON_WORKING_DATES = {dt.date.fromisoformat(d["date"]) for d in days if d.get("date")}
    except (ApiError, KeyError, ValueError) as e:  # Could not read it
        # Fall back to Monday to Friday
        print(f"  Could not read the working-day calendar ({e}); assuming Monday-Friday")
        return [], False  # No holidays; calendar unchanged
    names = "Mon Tue Wed Thu Fri Sat Sun".split()  # Day names for the message
    holidays = sorted(NON_WORKING_DATES)  # Holidays in date order
    # List the working days
    print("  Working days: " + ", ".join(names[i] for i in sorted(WORKING_WEEKDAYS))
          # Add any holidays
          + ("; non-working dates: " + ", ".join(str(h) for h in holidays) if holidays else ""))
    # Changed if it is not plain Monday to Friday
    return holidays, WORKING_WEEKDAYS != {0, 1, 2, 3, 4} or bool(holidays)


def ensure_project(op):  # Find the TRFD project, or create it
    step("Project")  # Progress heading
    try:  # It may not exist yet
        p = op.get(f"/api/v3/projects/{PROJECT_IDENT}")  # Look it up
        print(f"  Using existing project '{p['name']}' (id {p['id']})")  # Report it
        return p, False  # Existing project, not created
    except ApiError as e:  # Lookup failed
        if e.status != 404:  # Anything other than "not found"
            raise  # Re-raise it
    # Name, identifier and description
    body = {"name": PROJECT_NAME, "identifier": PROJECT_IDENT, "description": {"raw": PROJECT_DESC}}
    template = find_template(op)  # A project to copy the settings from
    if template:  # Found one
        # New projects created through the API start with no work package types, and types
        # cannot be enabled through the API. Copying a project that has them (structure only,
        # nothing else) gives the new project Epic, Task, Milestone and the Gantt module.
        # Say what happens
        print(f"  Copying the settings (types, modules) of '{template['name']}' - no content is copied")
        meta = {f"copy{flag}": False for flag in COPY_FLAGS}  # Copy none of the content
        meta["sendNotifications"] = False  # Send no emails
        try:  # The copy may fail
            # Start the copy
            res = op.post(f"/api/v3/projects/{template['id']}/copy", dict(body, _meta=meta))
            if res.get("_location"):  # It runs as a background job
                wait_for_job(op, res["_location"])  # Wait for it
            for _ in range(10):  # Up to 10 tries
                try:  # The new project may not be visible yet
                    p = op.get(f"/api/v3/projects/{PROJECT_IDENT}")  # Look it up
                    # Set the description
                    op.patch(f"/api/v3/projects/{p['id']}", {"description": {"raw": PROJECT_DESC}})
                    print(f"  Created project '{p['name']}' (id {p['id']})")  # Report it
                    return p, True  # New project
                except ApiError as e:  # Not there yet
                    if e.status != 404:  # Another error
                        raise  # Re-raise it
                    time.sleep(2)  # Wait and try again
        except ApiError as e:  # The copy failed
            # Fall back to an empty project
            print(f"  Copy failed ({e.detail()}); creating an empty project instead")
    p = op.post("/api/v3/projects", body)  # Create an empty project
    print(f"  Created project '{p['name']}' (id {p['id']})")  # Report it
    return p, True  # New project


def check_types(op, project, url):  # Check that the needed work package types are enabled
    step("Work package types")  # Progress heading
    types = project_types(op, project)  # Enabled types
    # Best available type for the deliverables
    parent = next((types[n] for n in PARENT_TYPES if n in types), None)
    # Required types that are not enabled
    missing = [n for n in ("Task", "Milestone") if n not in types]
    if missing or "Epic" not in types:  # Something is not ideal
        settings = f"{url}/projects/{PROJECT_IDENT}/settings/types"  # Where types are enabled
        if missing:  # Task or Milestone is missing
            raise SystemExit(  # Stop with instructions
                # Name the missing types
                f"\nThe project does not have these work package types enabled: {', '.join(missing)}"
                f"{'' if 'Epic' in types else ', Epic'}.\n"  # Epic too, if it is missing
                # How to fix it
                f"Open {settings}\ntick Epic, Task and Milestone, click Save, then run this script again.")
        # Only Epic is missing: use another type instead
        print(f"  Epic is not enabled; using '{next(n for n in PARENT_TYPES if n in types)}' for "
              # How to switch to Epic later
              f"level-2 deliverables. (Enable Epic at {settings} and re-run with --reset to change.)")
    print("  Enabled: " + ", ".join(sorted(types)))  # List the enabled types
    # Type link for each kind of item
    return {"epic": parent, "task": types["Task"], "milestone": types["Milestone"]}


def clear_existing(op, project, reset):  # Handle work packages from an earlier run
    # Every work package, with no filters
    path = f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000&filters={q([])}"
    existing = elements(op.get(path))  # List them
    if not existing:  # None
        return  # Nothing to do
    if not reset:  # Without --reset
        # Stop rather than create duplicates
        raise SystemExit(f"\nThe project already has {len(existing)} work packages. Run with --reset to "
                         "delete them and rebuild the WBS.")  # Rest of the message
    step(f"Reset: deleting {len(existing)} existing work packages")  # Progress heading
    # Newest first, so children go before parents
    for wp in sorted(existing, key=lambda w: -w["id"]):
        try:  # It may already be gone
            op.delete(f"/api/v3/work_packages/{wp['id']}")  # Delete it
        except ApiError as e:  # The request failed
            if e.status != 404:  # Anything other than "already gone"
                raise  # Re-raise it


def ensure_team(op, project, me):  # Create the team accounts and add them to the project
    """Create the four team members as users and add them to the project (best effort)."""
    step("Team members")  # Progress heading
    project_href = href(project)  # Link to the project
    try:  # Roles may not be readable
        # A member role, found by its usual names
        role = find_by_name(elements(op.get("/api/v3/roles")), "Member", "Project member", "Developer")
    except ApiError:  # Not allowed
        role = None  # No role
    users = {}  # Team key to user link
    for key, (first, last, login) in TEAM.items():  # Each member
        try:  # Creating the account may fail
            # The signed-in admin is Aryan
            if key == "aryan" and me.get("firstName") == first and me.get("lastName") == last:
                user = me  # Use that account
            else:  # Someone else
                found = elements(op.get("/api/v3/users?filters=" +  # Look for the login
                                        # Exact login match
                                        q([{"login": {"operator": "=", "values": [login]}}])))
                user = found[0] if found else None  # The account, if it exists
                if not user:  # It does not
                    # Random password that meets the password rules
                    password = "Trfd-" + secrets.token_urlsafe(12) + "a1A!"
                    user = op.post("/api/v3/users", {  # Create the account
                        # Login, placeholder email and first name
                        "login": login, "email": f"{login}@{EMAIL_DOMAIN}", "firstName": first,
                        # Last name; not an admin; English; active
                        "lastName": last, "admin": False, "language": "en", "status": "active",
                        "password": password})  # The random password
            users[key] = href(user)  # Keep the link
        except ApiError as e:  # Could not create it
            print(f"  ! {first} {last}: could not create the account ({e.detail()})")  # Warn
            continue  # Go to the next member
        if role:  # A member role exists
            try:  # Adding may fail
                op.post("/api/v3/memberships", {  # Add the user to the project
                    # The project and the user
                    "_links": {"project": {"href": project_href}, "principal": {"href": users[key]},
                               "roles": [{"href": href(role)}]},  # The member role
                    "_meta": {"sendNotification": False}})  # Send no email
            except ApiError as e:  # Adding failed
                if e.status != 422:   # 422 = already a member
                    print(f"  ! {first} {last}: could not add to project ({e.detail()})")  # Warn
    print(f"  Team: {', '.join(person(k) for k in users) or 'none'}"  # List the team
          # Note when no member role was found
          f"{'' if role else ' (no Member role found; not added to the project)'}")
    if not role:  # No members could be added
        users = {}  # Assign no one
    return users  # Team key to user link


# Create every WBS item in OpenProject
def create_work_packages(op, project, items, types, users, statuses):
    step("Work packages (WBS elements and milestones)")  # Progress heading
    ids = {}  # Code to work package id
    closed = statuses.get("closed")  # Link to the Closed status, if found
    for i in items:  # Each item, in WBS order
        links = {"type": {"href": types[i["kind"]]}}  # Its type: Epic, Task or Milestone
        body = {"subject": f"{i['code']} {i['name']}",  # Subject: code and name
                # WBS dictionary text
                "description": {"format": "markdown", "raw": dictionary_text(i)},
                "scheduleManually": True}  # Fixed dates for now
        if i["parent"]:  # A work package under a deliverable
            # Link its parent
            links["parent"] = {"href": f"/api/v3/work_packages/{ids[i['parent']]}"}
        if i["kind"] == "task":  # A work package
            # Planned start and finish dates
            body.update(startDate=i["start"].isoformat(), dueDate=i["finish"].isoformat(),
                        # Work as an ISO 8601 duration, such as PT6H
                        estimatedTime=f"PT{i['hours']}H")
        elif i["kind"] == "milestone":  # A milestone
            body["date"] = i["date"].isoformat()  # Its single date
            if not is_workday(i["date"]):  # A weekend date (M6 is a Saturday)
                body["ignoreNonWorkingDays"] = True  # Allow it
        if i["R"] and i["R"] in users:  # The responsible member has an account
            links["assignee"] = {"href": users[i["R"]]}  # Assignee = R
        if i["A"] and i["A"] in users:  # The accountable member has an account
            links["responsible"] = {"href": users[i["A"]]}  # Accountable = A
        if i["done"] and closed:  # Completed Phase 1 work
            links["status"] = {"href": closed}  # Create it as Closed
        body["_links"] = links  # Attach the links
        # Create endpoint; notify=false sends no emails
        path = f"/api/v3/projects/{project['id']}/work_packages?notify=false"
        try:  # Creation may fail
            try:  # The Closed status may be refused
                wp = op.post(path, body, note=body["subject"][:60])  # Create it
            except ApiError as e:  # Refused
                if "status" not in links or e.status != 422:  # For another reason
                    raise  # Re-raise
                del links["status"]   # workflow does not allow Closed here: keep the default status
                wp = op.post(path, body, note=body["subject"][:60])  # Try again
        except ApiError as e:  # Still refused
            # Stop with the reason
            raise SystemExit(f"\nCould not create {i['code']} {i['name']}:\n  {e.detail()}")
        ids[i["code"]] = wp["id"]  # Remember its id
        if not op.verbose:  # Quiet mode
            print(f"  #{wp['id']:<5} {i['code']} {i['name']}")  # Print a short line instead
    return ids  # Code to id


def create_relations(op, items, ids):  # Create the finish-to-start links
    step("Relations (finish-to-start: successor follows predecessor)")  # Progress heading
    n = 0  # Links created
    for i in items:  # Each item
        for p in i["preds"]:  # Each predecessor
            try:  # The link may already exist
                # A relation from the successor
                op.post(f"/api/v3/work_packages/{ids[i['code']]}/relations",
                        # Type "follows", pointing to the predecessor
                        {"type": "follows", "_links": {"to": {"href": f"/api/v3/work_packages/{ids[p]}"}}},
                        note=f"{i['code']} follows {p}")  # Log text
                n += 1  # Count it
            except ApiError as e:  # Refused
                if e.status == 422 and "taken" in e.detail().lower():  # It already exists
                    continue  # That is fine
                # Stop with the reason
                raise SystemExit(f"\nCould not link {i['code']} after {p}:\n  {e.detail()}")
    print(f"  {n} relations created")  # Report the count


def planned_dates(i):  # Dates the plan expects, in API field names
    if i["kind"] == "milestone":  # A milestone
        return {"date": i["date"].isoformat()}  # It has a single date
    # Start and finish
    return {"startDate": i["start"].isoformat(), "dueDate": i["finish"].isoformat()}


def current_dates(wp, i):  # Dates OpenProject has, in the same shape
    if i["kind"] == "milestone":  # A milestone
        return {"date": wp.get("date")}  # Its date
    return {"startDate": wp.get("startDate"), "dueDate": wp.get("dueDate")}  # Start and finish


def pin_fixed_dates(op, items, ids):  # Put milestones and Phase 1 work back on fixed dates
    """OpenProject 16+ switches a work package to automatic scheduling as soon as it gets a
    predecessor, which pulls milestones to the day after their predecessors. Milestones are
    fixed dates from the Phase 1 scope statement and Phase 1 work is already done, so both
    are set back to manual scheduling on their planned dates (in network order, so each
    change reschedules the automatic work that follows it)."""
    step("Fixed dates: milestones and completed Phase 1 work")  # Progress heading
    by = {i["code"]: i for i in items}  # Code to item
    pinned = 0  # Items set back to fixed dates
    for c in topo_order(items):  # In network order
        i = by[c]  # The item
        if i["kind"] != "milestone" and not i["done"]:  # Open work stays automatic
            continue  # Skip it
        wp = op.get(f"/api/v3/work_packages/{ids[c]}")  # Current state in OpenProject
        if wp.get("scheduleManually") and current_dates(wp, i) == planned_dates(i):  # Already right
            continue  # Nothing to do
        # Manual scheduling, on the planned dates
        body = {"lockVersion": wp["lockVersion"], "scheduleManually": True, **planned_dates(i)}
        if i["kind"] == "milestone" and not is_workday(i["date"]):  # A weekend milestone
            body["ignoreNonWorkingDays"] = True  # Allow it
        try:  # The update may fail
            # Update it, sending no emails
            op.patch(f"/api/v3/work_packages/{ids[c]}?notify=false", body,
                     note=f"{c} fixed on {' - '.join(planned_dates(i).values())}")  # Log text
            pinned += 1  # Count it
        except ApiError as e:  # Refused
            print(f"  ! {c}: could not fix its date ({e.detail()})")  # Warn
    print(f"  {pinned} work packages set back to their fixed dates"  # Report the count
          if pinned else "  All fixed dates already in place")  # Or say nothing needed changing


def switch_to_automatic(op, items, ids):  # Let open work follow its predecessors automatically
    """Open tasks follow their predecessors automatically; epics take their dates from their
    children. Milestones and completed Phase 1 work keep fixed (manual) dates."""
    step("Automatic scheduling")  # Progress heading
    by = {i["code"]: i for i in items}  # Code to item
    targets = [c for c in topo_order(items)  # Codes in network order
               # Only open tasks that have predecessors
               if by[c]["kind"] == "task" and by[c]["preds"] and not by[c]["done"]]
    targets += [i["code"] for i in items if i["kind"] == "epic"]  # Plus every deliverable
    switched = already = failed = 0  # Counters
    for c in targets:  # Each target
        try:  # The update may fail
            wp = op.get(f"/api/v3/work_packages/{ids[c]}")  # Current state
            if wp.get("scheduleManually") is False:  # Already automatic
                already += 1  # Count it
                continue  # Nothing to do
            op.patch(f"/api/v3/work_packages/{ids[c]}?notify=false",  # Switch it, sending no emails
                     # lockVersion prevents overwriting someone else's change
                     {"lockVersion": wp["lockVersion"], "scheduleManually": False},
                     note=f"{c} -> automatic scheduling")  # Log text
            switched += 1  # Count it
        except ApiError as e:  # Refused
            failed += 1  # Count it
            print(f"  ! {c}: stays manually scheduled ({e.detail()})")  # Warn
    print(f"  {switched + already} work packages scheduled automatically"  # Report the total
          + (f" ({already} already were)" if already else "")  # How many already were automatic
          + (f", {failed} left manual" if failed else ""))  # How many could not be switched


def verify_dates(op, project, items, ids):  # Compare OpenProject's dates with the plan
    step("Check: OpenProject dates vs. plan")  # Progress heading
    # Every work package
    path = f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000&filters={q([])}"
    live = {wp["id"]: wp for wp in elements(op.get(path))}  # Id to work package
    wrong = []  # Differences found
    for i in items:  # Each item
        wp = live.get(ids[i["code"]])  # Its work package
        if wp is None:  # Missing
            wrong.append(f"{i['code']}: not found")  # Note it
            continue  # Next item
        want = planned_dates(i)  # Planned dates
        have = current_dates(wp, i)  # Actual dates
        if have != want:  # They differ
            # Both date ranges
            wrong.append(f"{i['code']}: OpenProject {' - '.join(str(v) for v in have.values())}, "
                         f"plan {' - '.join(want.values())}")  # The plan's dates
    if wrong:  # Some differ
        print(f"  {len(wrong)} dates differ from the plan:")  # Say how many
        for w in wrong:  # Each difference
            print(f"    {w}")  # Print it
    else:  # All match
        print(f"  All {len(items)} work packages match the planned dates")  # Confirm it
    return not wrong  # True when everything matches


def create_views(op, project):  # Save the WBS table and Gantt views
    step("Saved views")  # Progress heading
    project_href = href(project)  # Link to the project
    try:  # Listing may fail
        have = {x["name"] for x in elements(op.get(  # Names of the views already saved
            # Only the queries of this project
            "/api/v3/queries?filters=" + q([{"project": {"operator": "=", "values": [str(project["id"])]}}])))}
    except ApiError:  # Could not list them
        have = set()  # Assume there are none
    views = [  # Name, view type, timeline shown, and columns
        ("TRFD WBS", "work_packages_table", False,  # WBS table view
         # Its columns
         ["id", "subject", "type", "status", "startDate", "dueDate", "duration", "estimatedTime",
          "assignee", "responsible"]),  # R and A columns
        ("TRFD Schedule (Gantt)", "gantt", True,  # Gantt view, with the timeline
         ["id", "subject", "startDate", "dueDate", "duration", "assignee"]),  # Its columns
    ]  # End of the views
    for name, view_type, timeline, cols in views:  # Each view
        if name in have:  # Saved before
            print(f"  = {name} (already exists)")  # Say so
            continue  # Next view
        # Public, unfiltered and shown as a tree
        body = {"name": name, "public": True, "filters": [], "showHierarchies": True,
                "timelineVisible": timeline, "timelineZoomLevel": "weeks",  # Gantt zoomed to weeks
                "_links": {"project": {"href": project_href},  # The project
                           # The columns
                           "columns": [{"href": f"/api/v3/queries/columns/{c}"} for c in cols],
                           "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc"}]}}  # Sorted by id
        try:  # Saving may fail
            try:  # Some columns may not exist
                query = op.post("/api/v3/queries", body)  # Save the query
            except ApiError:  # Refused
                # Fall back to basic columns
                body["_links"]["columns"] = [{"href": f"/api/v3/queries/columns/{c}"}
                                             # Columns that every OpenProject version has
                                             for c in ("id", "subject", "type", "startDate", "dueDate")]
                query = op.post("/api/v3/queries", body)  # Try again
            try:  # Optional step
                # Show the view in the sidebar
                op.post(f"/api/v3/views/{view_type}", {"_links": {"query": {"href": href(query)}}})
            except ApiError:  # Not supported
                pass   # older versions list saved queries without a view record
            print(f"  + {name}")  # Report success
        except ApiError as e:  # Could not save it
            print(f"  ! Could not save view '{name}' ({e.detail()})")  # Warn


def main():  # Command-line entry point
    # Command-line parser
    ap = argparse.ArgumentParser(description="Build the TRFD WBS in OpenProject")
    # OpenProject address
    ap.add_argument("--url", default=os.environ.get("OP_URL", "http://localhost:8080"))
    # API token, read from the environment
    ap.add_argument("--token", default=os.environ.get("OP_API_KEY"))
    # Offline mode
    ap.add_argument("--dry-run", action="store_true", help="no API calls; print the plan, write the CSV")
    # Rebuild mode
    ap.add_argument("--reset", action="store_true", help="delete existing work packages first")
    # Skip the team accounts
    ap.add_argument("--no-team", action="store_true", help="do not create team member accounts")
    # Less output
    ap.add_argument("--quiet", action="store_true", help="do not print each API request")
    # Where to write the CSV
    ap.add_argument("--csv", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "TRFD_WBS.csv"))
    a = ap.parse_args()  # Read the options

    items = schedule(build_items())  # Build and schedule the WBS
    write_csv(items, a.csv)  # Always write the CSV
    tasks = [i for i in items if i["kind"] == "task"]  # Work packages only
    # Summary: deliverables and work packages
    print(f"TRFD WBS: {sum(i['kind'] == 'epic' for i in items)} deliverables, {len(tasks)} work packages, "
          f"{sum(i['kind'] == 'milestone' for i in items)} milestones, "  # Milestones
          # Dependencies and total work
          f"{sum(len(i['preds']) for i in items)} dependencies, {sum(t['hours'] for t in tasks)} h of work")
    print(f"WBS dictionary written to {a.csv}")  # Report the file
    if a.dry_run:  # Offline mode
        print_outline(items)  # Print the plan
        return  # No API calls

    if not a.token:  # No token given
        # Explain how to set it
        raise SystemExit("\nSet your API token first, e.g. in PowerShell:\n"
                         '  $env:OP_API_KEY = "paste-your-token-here"\n'  # PowerShell example
                         # Where to create a token
                         "(OpenProject: avatar > My account > Access tokens > + API token)")
    op = OpenProject(a.url, a.token.strip(), verbose=not a.quiet)  # API client
    step(f"Connecting to {op.url}")  # Progress heading
    me = op.login()  # Check the token
    try:  # The version may not be readable
        version = op.get("/api/v3").get("coreVersion")  # OpenProject version
    except ApiError:  # Not available
        version = None  # Unknown
    # Who is signed in, and the version
    print(f"  Signed in as {me.get('name')}" + (f" - OpenProject {version}" if version else ""))
    _, changed = load_calendar(op)  # Use the instance's working days
    if changed:   # re-plan on the instance's calendar so OpenProject accepts every date
        items = schedule(build_items())  # Schedule again
        write_csv(items, a.csv)  # Rewrite the CSV
        print("  Schedule recalculated on this calendar; CSV updated")  # Say so

    project, _ = ensure_project(op)  # Find or create the project
    types = check_types(op, project, op.url)  # Check the types
    clear_existing(op, project, a.reset)  # Handle an earlier run

    statuses = {}  # Status links by role
    try:  # Statuses may not be readable
        # The closing status
        st = find_by_name(elements(op.get("/api/v3/statuses")), "Closed", "Done")
        if st:  # Found
            statuses["closed"] = href(st)  # Keep its link
    except ApiError:  # Not available
        pass  # Phase 1 work then stays open
    users = {} if a.no_team else ensure_team(op, project, me)  # Team accounts, unless --no-team

    ids = create_work_packages(op, project, items, types, users, statuses)  # Create every item
    create_relations(op, items, ids)  # Link them
    pin_fixed_dates(op, items, ids)  # Fix the milestone and Phase 1 dates
    switch_to_automatic(op, items, ids)  # Let open work follow its predecessors
    verify_dates(op, project, items, ids)  # Check the result
    create_views(op, project)  # Save the views

    print_outline(items)  # Print the plan
    print(f"\n{op.calls} API requests sent.")  # Request count
    # Where to look
    print(f"Done. Open:\n  WBS table: {op.url}/projects/{PROJECT_IDENT}/work_packages"
          f"\n  Gantt:     {op.url}/projects/{PROJECT_IDENT}/gantt"  # The Gantt chart link
          # Which views to pick
          "\nPick the saved views 'TRFD WBS' / 'TRFD Schedule (Gantt)' in the left sidebar; the default "
          "view hides closed (Phase 1) work packages.")  # Why Phase 1 items may be hidden


if __name__ == "__main__":  # Run as a script
    main()  # Build the WBS
