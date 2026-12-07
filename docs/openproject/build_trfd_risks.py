#!/usr/bin/env python3
"""
build_trfd_risks.py - SEG4105 Group 9 term project, Phase 2
Builds the TRFD Risk Analysis Portfolio in OpenProject through its REST API v3:

  * Risk breakdown structure: 5 categories, their 12 sub-categories, and the 15 risks
    as children of their sub-category
  * Risk register with response matrix: each risk has Probability and Impact (1-5),
    Severity, Response strategy, Trigger, Contingency plan and an owner (Assignee)
  * "relates" links from each risk to the WBS work packages it threatens
  * Three saved views: Risk register, Risk breakdown structure, Risk severity
  * TRFD_risk_register.csv and TRFD_risk_matrix.csv (5 x 5 severity matrix) for the report

Needs build_trfd_wbs.py in the same folder (shared API client and team list) and
this one-time admin setup in OpenProject:
  1. Work package type "Risk"
  2. Work package custom fields (For all projects): Probability, Impact (lists: 1, 2, 3,
     4, 5), Severity (list: Critical, High, Medium, Low), Response strategy (list: Avoid,
     Mitigate, Transfer, Accept, Avoid / Mitigate, Mitigate / Accept), Trigger (text),
     Contingency plan (long text)
  3. The 6 fields added to the Risk type's form configuration
  4. Risk enabled in the TRFD project (Project settings > Work package types)

Usage (Windows PowerShell)
  $env:OP_API_KEY = "<API token>"
  python build_trfd_risks.py             # build the risk portfolio
  python build_trfd_risks.py --dry-run   # no API calls: print register + matrix, write CSVs
  python build_trfd_risks.py --reset     # delete existing Risk work packages and rebuild
"""

import argparse  # Command-line options
import csv  # Writes the register and matrix CSV files
import os  # Environment variables and file paths
import sys  # Exit with a message

try:  # The shared helpers live in the WBS script
    # API client, project id, team list and helper functions
    from build_trfd_wbs import (ApiError, OpenProject, PROJECT_IDENT, TEAM, elements, href,
                                # Name lookup, query filter encoding and progress headings
                                person, q, step)
except ImportError:  # The WBS script is not next to this one
    # Stop with a clear message
    sys.exit("build_trfd_risks.py needs build_trfd_wbs.py in the same folder.")

# ---------------------------------------------------------------------------
# 1. Risk data, from the final Phase 2 risk register and response matrix, risk breakdown
#    structure and severity matrix. Risks 1-4 are the four Phase 1 risks.
# ---------------------------------------------------------------------------

SCALE = {1: "Very Low", 2: "Low", 3: "Medium", 4: "High", 5: "Very High"}  # probability, impact
SEVERITIES = ("Critical", "High", "Medium", "Low")  # Severity levels, highest first
# Allowed response strategies
STRATEGIES = ("Avoid", "Mitigate", "Transfer", "Accept", "Avoid / Mitigate", "Mitigate / Accept")
PHASE1_RISKS = (1, 2, 3, 4)  # Risk numbers carried over from Phase 1

# Risk breakdown structure: category, its sub-categories, and the risk sources under each.
RBS = [  # Five categories, each with its sub-categories and risk sources
    ("Technical", [  # Category 1: Technical
        # Accessibility and load time risks
        ("Performance & Quality", ["Accessibility non-conformance",
                                   # Second risk source in this sub-category
                                   "Dashboard load time under large data volume"]),
        ("Requirements & Scope", ["Ambiguous acceptance criteria / Scope creep"]),  # Scope risks
        # Sentiment model accuracy
        ("Technology & Architecture", ["Unproven sentiment / NLP model accuracy",
                                       # Integration of the pipeline components
                                       "Complex component integration (pipeline)"]),
        # Route and stop resolution
        ("Tagging & Data Resolution", ["GTFS feed mismatch / Colloquial route resolution"]),
    ]),  # End of Technical
    ("External", [  # Category 2: External
        # API access risks
        ("API & Third-Party Access", ["API access denial or revocation (Reddit, Google)",
                                      # Second API risk source
                                      "Rate limits, quotas, or breaking changes"]),
        ("Data Compliance & ToS", ["Violation of platform Terms of Service"]),  # Terms of service
    ]),  # End of External
    ("Data & Privacy", [  # Category 3: Data & Privacy
        # Sample data quality
        ("Data Quality", ["Sample dataset representativeness / label noise"]),
        ("Privacy & PII", ["PII leakage in unstructured body text"]),  # Personal data in post text
    ]),  # End of Data & Privacy
    ("Project Management", [  # Category 4: Project Management
        ("Schedule & Resourcing", ["Fixed academic milestone slippage",  # Milestone slippage
                                   # Availability and skills
                                   "Team member availability / skill gaps"]),
        # Final report and demo
        ("Documentation & Acceptance", ["Incomplete final report or demo artifacts"]),
    ]),  # End of Project Management
    ("Operational", [  # Category 5: Operational
        # Alert fatigue and trust
        ("User Trust & Adoption", ["Alert fatigue / Low trust in automated scores"]),
        ("Operational Sustainability", ["Free-tier operational limits"]),  # Free-tier limits
    ]),  # End of Operational
]  # End of the RBS
# Sub-category name to its category
CATEGORY_OF = {sub: cat for cat, subs in RBS for sub, _ in subs}

# (number, name, RBS sub-category, probability 1-5, impact 1-5, response strategy, owner,
#  description, response, trigger, contingency plan, affected WBS codes)
RISKS = [  # The 15 risks, in register order
    # Risk 1: probability x impact = 5 x 3 = 15, Critical; owner Ali
    (1, "NLP misreads sarcasm", "Technology & Architecture", 5, 3, "Mitigate", "ali",
     # Risk 1 description: what could go wrong
     "Sentiment engine misreads sarcasm/slang, corrupting trend charts",
     "Mitigate: Build 500-item validation set",  # Planned response for risk 1
     "Agreement drops below 80% on validation set",  # Trigger that starts the contingency plan
     # Contingency plan for risk 1
     "Flag low-confidence items for manual review. Adjust model before demo.",
     ["1.6.2", "1.6.3", "1.6.5"]),  # WBS work packages this risk threatens
    # Risk 2: probability x impact = 3 x 5 = 15, Critical; owner Ali
    (2, "Feedback misattribution", "Tagging & Data Resolution", 3, 5, "Mitigate", "ali",
     # Risk 2 description: what could go wrong
     "Vague feedback is misattributed to wrong route/stop/issue",
     "Mitigate: GTFS confidence threshold",  # Planned response for risk 2
     "Auto-resolution drops below 70%",  # Trigger that starts the contingency plan
     # Contingency plan for risk 2
     "Manual tagging queue. Filter dashboard by source. document unresolved items.",
     ["1.7.1", "1.7.2", "1.7.4"]),  # WBS work packages this risk threatens
    # Risk 3: probability x impact = 3 x 5 = 15, Critical; owner Sam
    (3, "PII data leak", "Privacy & PII", 3, 5, "Mitigate", "sam",
     # Risk 3 description: what could go wrong
     "PII in body text leaks to dashboard despite username removal",
     "Mitigate: PII scrub before storage",  # Planned response for risk 3
     "PII detected in staging or sample data",  # Trigger that starts the contingency plan
     # Contingency plan for risk 3
     "Purge and re-scrub affected data. Restrict dashboard access immediately.",
     ["1.5.6"]),  # WBS work packages this risk threatens
    # Risk 4: probability x impact = 5 x 5 = 25, Critical; owner Ali
    (4, "API access denied/limited", "API & Third-Party Access", 5, 5, "Mitigate / Accept", "ali",
     # Risk 4 description: what could go wrong
     "API access denied, limited, or changed mid-project",
     "Mitigate: Apply early; Accept: Use sample data",  # Planned response for risk 4
     "API denial, limit change, or access delay",  # Trigger that starts the contingency plan
     # Contingency plan for risk 4
     "Demonstrate affected source on curated anonymized sample dataset",
     ["1.3.3", "1.5.1", "1.5.2", "1.5.3"]),  # WBS work packages this risk threatens
    # Risk 5: probability x impact = 3 x 5 = 15, Critical; owner Ali
    (5, "GTFS feed changes", "Tagging & Data Resolution", 3, 5, "Mitigate", "ali",
     # Risk 5 description: what could go wrong
     "GTFS/colloquial route resolution fails or feed changes",
     "Mitigate: Pin GTFS version",  # Planned response for risk 5
     "GTFS schema change or resolution rate drops",  # Trigger that starts the contingency plan
     "Use last known good GTFS feed. Manual mapping table for demo.",  # Contingency plan for risk 5
     []),  # No WBS work package linked
    # Risk 6: probability x impact = 3 x 3 = 9, Medium; owner Aryan
    (6, "Free-tier quota limits", "Operational Sustainability", 3, 3, "Mitigate", "aryan",
     # Risk 6 description: what could go wrong
     "Free-tier quotas or operational limits block nightly collection",
     "Mitigate: Monitor quotas; cache data",  # Planned response for risk 6
     "Quota warning or collection failure",  # Trigger that starts the contingency plan
     # Contingency plan for risk 6
     "Use cached/backfilled data for demo. Reduce nonessential processing.",
     ["1.5.7", "1.9.4", "1.9.5"]),  # WBS work packages this risk threatens
    # Risk 7: probability x impact = 3 x 3 = 9, Medium; owner Liam
    (7, "Dashboard slow (>3s)", "Performance & Quality", 3, 3, "Mitigate", "liam",
     # Risk 7 description: what could go wrong
     "Dashboard exceeds 3-second load target with 12 months of data",
     "Mitigate: Precompute aggregates",  # Planned response for risk 7
     "Page load exceeds 3 seconds",  # Trigger that starts the contingency plan
     # Contingency plan for risk 7
     "Default to shorter date range. Optimize queries before milestone.",
     []),  # No WBS work package linked
    # Risk 8: probability x impact = 5 x 3 = 15, Critical; owner Aryan
    (8, "Schedule slip / Availability", "Schedule & Resourcing", 5, 3, "Mitigate / Accept", "aryan",
     # Risk 8 description: what could go wrong
     "Team availability or schedule slip threatens fixed milestones",
     "Mitigate: Weekly stand-ups; Accept: Absorb hours",  # Planned response for risk 8
     "Missed milestone or member unavailable",  # Trigger that starts the contingency plan
     # Contingency plan for risk 8
     "Rebalance tasks. Defer non-acceptance extras. Escalate to instructor.",
     ["1.2.4", "1.6.2", "1.8.2", "1.8.8", "1.10.1"]),  # WBS work packages this risk threatens
    # Risk 9: probability x impact = 3 x 3 = 9, Medium; owner Aryan
    (9, "Scope creep", "Requirements & Scope", 3, 3, "Avoid / Mitigate", "aryan",
     # Risk 9 description: what could go wrong
     "Scope creep: French support, mobile app, CRM, real-time collection",
     "Avoid: Freeze scope baseline",  # Planned response for risk 9
     # Trigger that starts the contingency plan
     "New feature request or \"while we're at it\" change",
     "Log as future phase. Do not commit without scope review.",  # Contingency plan for risk 9
     ["1.3.1"]),  # WBS work packages this risk threatens
    # Risk 10: probability x impact = 3 x 3 = 9, Medium; owner Liam
    (10, "WCAG accessibility fails", "Performance & Quality", 3, 3, "Mitigate", "liam",
     "Interface fails WCAG 2.1 Level AA requirements",  # Risk 10 description: what could go wrong
     "Mitigate: Run automated axe checks",  # Planned response for risk 10
     "Accessibility audit failure",  # Trigger that starts the contingency plan
     # Contingency plan for risk 10
     "Fix blockers before demo. Document known exceptions if unavoidable.",
     []),  # No WBS work package linked
    # Risk 11: probability x impact = 3 x 5 = 15, Critical; owner Sam
    (11, "ToS violation", "Data Compliance & ToS", 3, 5, "Avoid / Mitigate", "sam",
     "Collection violates platform ToS or rate limits",  # Risk 11 description: what could go wrong
     "Avoid: Use official APIs only",  # Planned response for risk 11
     "ToS ambiguity or platform warning",  # Trigger that starts the contingency plan
     # Contingency plan for risk 11
     "Stop collection for that source. Use sample data. Document decision.",
     []),  # No WBS work package linked
    # Risk 12: probability x impact = 3 x 3 = 9, Medium; owner Liam
    (12, "Alert fatigue", "User Trust & Adoption", 3, 3, "Mitigate", "liam",
     # Risk 12 description: what could go wrong
     "Alert false positives cause alert fatigue and reduce staff trust",
     "Mitigate: Tune thresholds",  # Planned response for risk 12
     "Staff report alert noise",  # Trigger that starts the contingency plan
     # Contingency plan for risk 12
     "Raise threshold. Switch to daily digest. Explain alert logic.",
     []),  # No WBS work package linked
    # Risk 13: probability x impact = 3 x 5 = 15, Critical; owner Sam
    (13, "Integration failure", "Technology & Architecture", 3, 5, "Mitigate", "sam",
     # Risk 13 description: what could go wrong
     "Integration failure across collection \u2192 sentiment \u2192 tagging \u2192 dashboard",
     "Mitigate: Integration tests at milestones",  # Planned response for risk 13
     "Integration test fails or data shape mismatch",  # Trigger that starts the contingency plan
     # Contingency plan for risk 13
     "Isolate adapter layer. Fix before next milestone. Use static fixtures.",
     ["1.4.5", "1.8.8"]),  # WBS work packages this risk threatens
    # Risk 14: probability x impact = 3 x 3 = 9, Medium; owner Ali
    (14, "Incomplete documentation", "Documentation & Acceptance", 3, 3, "Mitigate", "ali",
     # Risk 14 description: what could go wrong
     "Documentation or final demonstration is incomplete",
     "Mitigate: Assign documentation owner",  # Planned response for risk 14
     "Documentation behind schedule",  # Trigger that starts the contingency plan
     # Contingency plan for risk 14
     "Prioritize acceptance artifacts and final report. Trim nonessential extras.",
     []),  # No WBS work package linked
    # Risk 15: probability x impact = 3 x 3 = 9, Medium; owner Aryan
    (15, "Poor sample data", "Data Quality", 3, 3, "Mitigate", "aryan",
     # Risk 15 description: what could go wrong
     "Sample dataset fallback is not representative or poorly disclosed",
     "Mitigate: Curate sample with known labels",  # Planned response for risk 15
     "API access denied. Sample needed for demo",  # Trigger that starts the contingency plan
     # Contingency plan for risk 15
     "Clearly disclose sample limitations in final report and demo.",
     []),  # No WBS work package linked
]  # End of the risks

# Custom fields each risk needs in OpenProject
FIELDS = ["Probability", "Impact", "Severity", "Response strategy", "Trigger", "Contingency plan"]


def severity(s):  # Severity level for a score (probability x impact)
    """Severity matrix legend: 15-25 Critical, 10-14 High, 5-9 Medium, 1-4 Low."""
    # Map the score to its level
    return "Critical" if s >= 15 else "High" if s >= 10 else "Medium" if s >= 5 else "Low"


def build_risks():  # Turn RISKS into checked dicts
    risks = []  # Output list
    # Unpack each tuple
    for (no, name, sub, p, i, strategy, owner, description, response, trigger, contingency,
         wbs) in RISKS:  # The last field is the WBS list
        assert no == len(risks) + 1, no  # Numbers run from 1 to 15 with no gaps
        # Known sub-category, valid scales and a known owner
        assert sub in CATEGORY_OF and p in SCALE and i in SCALE and owner in TEAM, no
        assert strategy in STRATEGIES, no  # A known strategy
        # Number, code, name and category
        risks.append(dict(no=no, code=f"Risk {no}", name=name, category=CATEGORY_OF[sub],
                          # Sub-category, scales and score
                          subcategory=sub, probability=p, impact=i, score=p * i,
                          # Severity, strategy and owner
                          severity=severity(p * i), strategy=strategy, owner=owner,
                          # Description, response and trigger
                          description=description, response=response, trigger=trigger,
                          contingency=contingency, wbs=wbs))  # Contingency plan and WBS links
    return risks  # The checked list


def risk_text(r):  # Markdown description for a risk work package
    lines = [  # One line per item
        # Bold title with its RBS path
        f"**{r['code']}: {r['name']}** ({r['category']} / {r['subcategory']})", "",
        f"**Risk:** {r['description']}", "",  # What could go wrong
        # Probability and impact
        f"* Probability: {r['probability']} of 5; Impact: {r['impact']} of 5; "
        f"score {r['score']} of 25, severity {r['severity']}",  # Score and severity
        f"* Response strategy: {r['strategy']}",  # Strategy
        f"* Response: {r['response']}",  # Planned response
        f"* Trigger: {r['trigger']}",  # Trigger
        f"* Contingency plan: {r['contingency']}",  # Contingency plan
        f"* Risk owner: {person(r['owner'])}",  # Owner's full name
    ]  # End of the lines
    if r["wbs"]:  # Linked to WBS packages
        lines.append(f"* Affects WBS: {', '.join(r['wbs'])}")  # List them
    return "\n".join(lines)  # One Markdown text


def label(n):  # Scale label such as "3 (Medium)"
    return f"{n} ({SCALE[n]})"  # Number and name


def matrix(risks):  # Place every risk in the 5 x 5 grid
    grid = {(p, i): [] for p in SCALE for i in SCALE}  # An empty cell for every pair
    for r in risks:  # Each risk
        # Add it to its probability and impact cell
        grid[(r["probability"], r["impact"])].append(str(r["no"]))
    return grid  # Cell to risk numbers


def write_csvs(risks, folder):  # Write the register and the matrix as CSV files
    reg = os.path.join(folder, "TRFD_risk_register.csv")  # Register file path
    # utf-8-sig so Excel shows special characters correctly
    with open(reg, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)  # CSV writer
        # Header row
        w.writerow(["Risk ID", "RBS category", "Risk", "Risk description", "Probability (1-5)",
                    # More headers
                    "Impact (1-5)", "Score (P x I)", "Severity", "Response strategy",
                    # Last headers
                    "Response actions", "Trigger", "Contingency plan", "Risk owner", "Affected WBS"])
        for r in risks:  # One row per risk
            # Number, RBS path and name
            w.writerow([r["no"], f"{r['category']} / {r['subcategory']}", r["name"],
                        # Description, scales, score and severity
                        r["description"], r["probability"], r["impact"], r["score"], r["severity"],
                        # Strategy, response, trigger and contingency
                        r["strategy"], r["response"], r["trigger"], r["contingency"],
                        person(r["owner"]), ", ".join(r["wbs"])])  # Owner and WBS codes
    mat = os.path.join(folder, "TRFD_risk_matrix.csv")  # Matrix file path
    grid = matrix(risks)  # Risks by cell
    levels = sorted(SCALE)  # 1 to 5
    with open(mat, "w", newline="", encoding="utf-8-sig") as f:  # Write the matrix
        w = csv.writer(f)  # CSV writer
        # Header: the impact levels across
        w.writerow(["Likelihood \\ Impact"] + [label(i) for i in levels])
        for p in reversed(levels):  # Likelihood from 5 down to 1
            w.writerow([label(p)] + [", ".join(grid[(p, i)]) for i in levels])  # One row of cells
    return reg, mat  # Both file paths


def print_summary(risks):  # Print the RBS, register and matrix to the console
    print("\nRisk breakdown structure and register")  # Section title
    for cat, subs in RBS:  # Each category
        print(f"  {cat}")  # Category name
        for sub, _ in subs:  # Each sub-category
            print(f"    {sub}")  # Sub-category name
            for r in risks:  # Each risk
                if r["subcategory"] == sub:  # In this sub-category
                    # Code and name
                    print(f"      {r['code']:<8} {r['name'][:30]:<30} P={r['probability']} "
                          # Impact, score and severity
                          f"I={r['impact']} {r['score']:>2}/25 {r['severity']:<8} "
                          f"{r['strategy']:<17} {TEAM[r['owner']][0]}")  # Strategy and owner
    grid = matrix(risks)  # Risks by cell
    levels = sorted(SCALE)  # 1 to 5
    cell = 25  # Column width in characters
    print("\nRisk severity matrix (rows: likelihood, columns: impact)")  # Section title
    print(" " * 17 + "".join(f"{label(i):<{cell}}" for i in levels))  # Header row of impact labels
    for p in reversed(levels):  # Likelihood from 5 down to 1
        # One row; "-" marks an empty cell
        print(f"  {label(p):<15}" + "".join(f"{(', '.join(grid[(p, i)]) or '-'):<{cell}}"
                                            for i in levels))  # Across the impact levels
    counts = {s: sum(r["severity"] == s for r in risks) for s in SEVERITIES}  # Risks per severity
    print(f"\n{len(risks)} risks in {len(RBS)} categories: "  # Totals line
          + ", ".join(f"{n} {s}" for s, n in counts.items())  # Count per severity
          # How many came from Phase 1
          + f"  ({sum(r['no'] in PHASE1_RISKS for r in risks)} from Phase 1)")


# ---------------------------------------------------------------------------
# 2. OpenProject steps
# ---------------------------------------------------------------------------


def setup_help(url, problem):  # Message explaining the one-time admin setup
    return (f"\n{problem}\n\nOne-time setup (as admin):\n"  # The problem, then the steps
            # Step 1: the Risk type
            "  1. Administration > Work packages > Types > + Type: name it Risk, save.\n"
            # Step 2: the custom fields
            "  2. Administration > Custom fields > Work packages > + New custom field, each with\n"
            # Step 2, continued: Probability and Impact
            "     'For all projects' ticked: Probability and Impact (List: 1, 2, 3, 4, 5),\n"
            # Step 2, continued: Severity and Response strategy
            "     Severity (List: Critical, High, Medium, Low), Response strategy (List: Avoid,\n"
            # Step 2, continued: Trigger
            "     Mitigate, Transfer, Accept, Avoid / Mitigate, Mitigate / Accept), Trigger (Text),\n"
            # Step 2, continued: Contingency plan
            "     Contingency plan (Long text). List values go in each field's Items tab.\n"
            # Step 3: the form configuration
            "  3. Types > Risk > Form configuration: drag the 6 fields from Inactive into a group, save.\n"
            # Step 4: enable Risk in the project
            f"  4. {url}/projects/{PROJECT_IDENT}/settings/types: tick Risk, save.\n"
            "Then run this script again.")  # Final instruction


def find_setup(op, url):  # Check the admin setup; return the project, type and fields
    step("Project, Risk type and custom fields")  # Progress heading
    try:  # The project may not exist yet
        project = op.get(f"/api/v3/projects/{PROJECT_IDENT}")  # Look up the TRFD project
    except ApiError as e:  # The request failed
        if e.status == 404:  # Not found
            # The WBS script must run first
            sys.exit(f"\nProject '{PROJECT_IDENT}' not found. Run build_trfd_wbs.py first.")
        raise  # Any other error is unexpected
    # Types enabled in the project, by name
    types = {t["name"]: t for t in elements(op.get(f"/api/v3/projects/{project['id']}/types"))}
    if "Risk" not in types:  # Risk is not enabled
        # Explain the setup
        sys.exit(setup_help(url, "The Risk type is not enabled in the TRFD project."))
    risk_type = types["Risk"]  # The Risk type
    # Form schema for Risk work packages
    schema = op.get(f"/api/v3/work_packages/schemas/{project['id']}-{risk_type['id']}")
    fields = {}  # Lower-case field name to its key, type and options
    for key, prop in schema.items():  # Each schema property
        # Only custom fields that have a name
        if not key.startswith("customField") or not isinstance(prop, dict) or "name" not in prop:
            continue  # Skip the rest
        options = {}  # Allowed list values
        # Values embedded in the schema
        for opt in prop.get("_embedded", {}).get("allowedValues", []):
            # Value text to its API link
            options[str(opt.get("value", opt.get("name", ""))).strip().lower()] = href(opt)
        if not options:  # Not embedded
            # Read them from the links instead
            for link in prop.get("_links", {}).get("allowedValues", []) or []:
                if isinstance(link, dict) and link.get("href"):  # A usable link
                    # Title to its link
                    options[str(link.get("title", "")).strip().lower()] = link["href"]
        # Keep the field
        fields[prop["name"].strip().lower()] = dict(key=key, type=prop.get("type"), options=options)
    missing = [f for f in FIELDS if f.lower() not in fields]  # Required fields not on the form
    if missing:  # Some are missing
        # Explain which ones
        sys.exit(setup_help(url, "These fields are not on the Risk type's form yet: "
                            + ", ".join(missing) + " (step 3)."))  # The missing names
    found = {f: fields[f.lower()] for f in FIELDS}  # The six fields by their real names
    levels = [str(n) for n in SCALE]  # "1" to "5"
    # List values each field must offer
    needed = {"Probability": levels, "Impact": levels, "Severity": SEVERITIES,
              "Response strategy": STRATEGIES}  # Strategy values
    for f, values in needed.items():  # Each list field
        # Values missing from it
        absent = [v for v in values if v.lower() not in found[f]["options"]]
        if absent:  # Some are missing
            # Explain which ones
            sys.exit(setup_help(url, f"Custom field '{f}' is missing the list value(s) "
                                     f"{', '.join(absent)} (its Items tab)."))  # The missing values
    print(f"  Project id {project['id']}, Risk type id {risk_type['id']}")  # Report the ids found
    # Report the field keys
    print("  Fields: " + ", ".join(f"{f} = {found[f]['key']}" for f in FIELDS))
    return project, risk_type, found  # Everything the later steps need


def clear_risks(op, project, risk_type, reset):  # Handle Risk work packages from an earlier run
    flt = q([{"type": {"operator": "=", "values": [str(risk_type["id"])]}},  # Filter: type is Risk
             {"status": {"operator": "*", "values": []}}])  # In any status, open or closed
    # Risk work packages already there
    existing = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                               f"&filters={flt}"))  # With the filter applied
    if not existing:  # None yet
        return  # Nothing to do
    if not reset:  # Without --reset
        # Stop rather than create duplicates
        sys.exit(f"\nThe project already has {len(existing)} Risk work packages. Run with --reset to "
                 # Rest of the message
                 "delete them (only Risk work packages; the WBS is not touched) and rebuild.")
    step(f"Reset: deleting {len(existing)} existing Risk work packages")  # Progress heading
    # Newest first, so children go before parents
    for wp in sorted(existing, key=lambda w: -w["id"]):
        try:  # It may already be gone
            op.delete(f"/api/v3/work_packages/{wp['id']}")  # Delete it
        except ApiError as e:  # The request failed
            if e.status != 404:  # Anything other than "already gone"
                raise  # Re-raise it


def team_hrefs(op):  # API links of the team's user accounts
    users = {}  # Team key to user link
    for key, (_, _, login) in TEAM.items():  # Each member's login name
        try:  # The lookup may fail
            found = elements(op.get("/api/v3/users?filters=" +  # Search the users by login
                                    # Exact login match
                                    q([{"login": {"operator": "=", "values": [login]}}])))
            if found:  # The account exists
                users[key] = href(found[0])  # Keep its link
        except ApiError:  # Lookup not allowed, or it failed
            pass  # Leave that member out
    if len(users) < len(TEAM):  # Someone was not found
        # Warn about it
        print("  ! Some team accounts were not found; their risks will have no Assignee")
    return users  # Key to link


def wbs_ids(op, project):  # WBS code to work package id
    # Every work package in the project
    wps = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                          f"&filters={q([])}"))  # With no filters
    # Each subject starts with its WBS code
    return {wp["subject"].split(" ", 1)[0]: wp["id"] for wp in wps}


def field_value(body, links, field, value):  # Set one custom field in a request body
    if field["type"] == "CustomOption":  # A list field
        # Put it in _links as the option's link
        links[field["key"]] = {"href": field["options"][value.lower()]}
    elif field["type"] == "Formattable":  # A long text field
        body[field["key"]] = {"format": "markdown", "raw": value}  # Send it as Markdown
    else:  # A plain field
        body[field["key"]] = value  # Send it as it is


def create_risks(op, project, risk_type, fields, users, risks):  # Create the RBS tree and the risks
    step("Risk breakdown structure and risk register")  # Progress heading
    # Create endpoint; notify=false sends no emails
    path = f"/api/v3/projects/{project['id']}/work_packages?notify=false"
    type_link = {"href": href(risk_type)}  # Link to the Risk type
    ids = {}  # Risk code to work package id

    def rbs_node(subject, raw, parent=None):  # Create one category or sub-category node
        links = {"type": type_link}  # It is a Risk work package
        if parent:  # A sub-category
            links["parent"] = {"href": f"/api/v3/work_packages/{parent}"}  # goes under its category
        # Create it, with no automatic scheduling
        return op.post(path, {"subject": subject, "scheduleManually": True,
                              # Markdown description
                              "description": {"format": "markdown", "raw": raw},
                              "_links": links}, note=subject)["id"]  # Return the new id

    for cat, subs in RBS:  # Each category
        # Create the category node
        cat_id = rbs_node(cat, f"**{cat}** (risk breakdown structure category)\n\nSub-categories: "
                          # Its description lists the sub-categories
                          + ", ".join(sub for sub, _ in subs) + ".")
        for sub, sources in subs:  # Each sub-category
            # Create it under its category
            sub_id = rbs_node(sub, f"**{cat} / {sub}** (risk breakdown structure sub-category)"
                              # Its description lists the risk sources
                              "\n\nRisk sources: " + "; ".join(sources) + ".", cat_id)
            # Each risk in this sub-category
            for r in [r for r in risks if r["subcategory"] == sub]:
                # Risk title, with no automatic scheduling
                body = {"subject": f"{r['code']}: {r['name']}", "scheduleManually": True,
                        # Full Markdown description
                        "description": {"format": "markdown", "raw": risk_text(r)}}
                # Risk type, under its sub-category
                links = {"type": type_link, "parent": {"href": f"/api/v3/work_packages/{sub_id}"}}
                if r["owner"] in users:  # The owner's account was found
                    links["assignee"] = {"href": users[r["owner"]]}  # Make them the assignee
                # Probability
                field_value(body, links, fields["Probability"], str(r["probability"]))
                field_value(body, links, fields["Impact"], str(r["impact"]))  # Impact
                field_value(body, links, fields["Severity"], r["severity"])  # Severity
                # Response strategy
                field_value(body, links, fields["Response strategy"], r["strategy"])
                field_value(body, links, fields["Trigger"], r["trigger"])  # Trigger
                # Contingency plan
                field_value(body, links, fields["Contingency plan"], r["contingency"])
                body["_links"] = links  # Attach the links
                try:  # Creation may fail
                    # Create the risk; the log note is cut to 60 characters
                    wp = op.post(path, body, note=f"{r['code']}: {r['name']}"[:60])
                except ApiError as e:  # The API refused
                    # Stop with the reason
                    sys.exit(f"\nCould not create {r['code']}: {e.detail()}")
                ids[r["code"]] = wp["id"]  # Remember its id
    return ids  # Risk code to id


def link_to_wbs(op, risks, ids, wbs):  # Relate each risk to the work packages it threatens
    step("Links from risks to the WBS work packages they affect")  # Progress heading
    n, missing = 0, set()  # Links made, and codes not found
    for r in risks:  # Each risk
        for code in r["wbs"]:  # Each affected WBS code
            if code not in wbs:  # Not in the project
                missing.add(code)  # Note it
                continue  # Skip it
            try:  # The link may already exist
                # Create a relation from the risk
                op.post(f"/api/v3/work_packages/{ids[r['code']]}/relations",
                        # Type "relates", pointing to the WBS work package
                        {"type": "relates", "_links": {"to": {"href": f"/api/v3/work_packages/{wbs[code]}"}}},
                        note=f"{r['code']} relates to {code}")  # Log text
                n += 1  # Count it
            except ApiError as e:  # The API refused
                # Unless the link already exists
                if not (e.status == 422 and "taken" in e.detail().lower()):
                    # Warn about any other failure
                    print(f"  ! {r['code']} -> {code}: {e.detail()}")
    # Report the count
    print(f"  {n} links created" + (f"; WBS items not found: {', '.join(sorted(missing))}"
                                    # Add any WBS codes that were not found
                                    f" (run build_trfd_wbs.py first)" if missing else ""))


def create_views(op, project, risk_type, fields):  # Save the three work package views
    step("Saved views")  # Progress heading
    try:  # Listing may fail
        have = {x["name"] for x in elements(op.get(  # Names of the views already saved
            # Only the queries of this project
            "/api/v3/queries?filters=" + q([{"project": {"operator": "=", "values": [str(project["id"])]}}])))}
    except ApiError:  # Could not list them
        have = set()  # Assume there are none
    col = lambda name: {"href": f"/api/v3/queries/columns/{name}"}  # Link to a column by name
    cf = {f: fields[f]["key"] for f in FIELDS}  # Field name to its customFieldN key
    # Filter: type = Risk
    type_filter = {"_links": {"filter": {"href": "/api/v3/queries/filters/type"},
                              # Operator "equals"
                              "operator": {"href": "/api/v3/queries/operators/="},
                              "values": [{"href": href(risk_type)}]}}  # Value: the Risk type
    # Filter: Probability has a value
    risks_only = {"_links": {"filter": {"href": f"/api/v3/queries/filters/{cf['Probability']}"},
                             # This leaves out the RBS nodes
                             "operator": {"href": "/api/v3/queries/operators/*"}}}
    views = [  # Name, filters, tree view, grouping and columns
        ("TRFD Risk register", [type_filter, risks_only], False, None,  # Register view
         # Its columns
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Severity"], cf["Response strategy"],
          cf["Trigger"], "assignee"]),  # Trigger and owner columns
        ("TRFD Risk breakdown structure", [type_filter], True, None,  # RBS view, shown as a tree
         ["id", "subject", cf["Severity"], cf["Response strategy"], "assignee"]),  # Its columns
        # Severity view, grouped by severity
        ("TRFD Risk severity", [type_filter, risks_only], False, cf["Severity"],
         # Its columns
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Response strategy"], "assignee"]),
    ]  # End of the views
    for name, filters, hierarchy, group, cols in views:  # Each view
        if name in have:  # Saved before
            print(f"  = {name} (already exists)")  # Say so
            continue  # Go to the next view
        # A public query with its filters
        body = {"name": name, "public": True, "filters": filters, "showHierarchies": hierarchy,
                "timelineVisible": False,  # No Gantt chart
                # Project and columns
                "_links": {"project": {"href": href(project)}, "columns": [col(c) for c in cols],
                           "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc"}]}}  # Sorted by id
        if group:  # A grouping is wanted
            # Group by that field
            body["_links"]["groupBy"] = {"href": f"/api/v3/queries/group_bys/{group}"}
        try:  # Saving may fail
            query = op.post("/api/v3/queries", body)  # Save the query
        except ApiError as e:  # The API refused
            # Explain the manual alternative
            print(f"  ! Could not save '{name}' ({e.detail()}). Filter the work package list by "
                  "Type = Risk by hand instead.")  # Rest of the message
            continue  # Go to the next view
        try:  # Optional step
            # Show the view in the sidebar
            op.post("/api/v3/views/work_packages_table", {"_links": {"query": {"href": href(query)}}})
        except ApiError:  # Not supported by this version
            pass  # Ignore it
        print(f"  + {name}")  # Report success


def main():  # Command-line entry point
    # Command-line parser
    ap = argparse.ArgumentParser(description="Build the TRFD risk portfolio in OpenProject")
    # OpenProject address
    ap.add_argument("--url", default=os.environ.get("OP_URL", "http://localhost:8080"))
    # API token, read from the environment
    ap.add_argument("--token", default=os.environ.get("OP_API_KEY"))
    # Offline mode
    ap.add_argument("--dry-run", action="store_true", help="no API calls; print the register, write CSVs")
    # Rebuild mode
    ap.add_argument("--reset", action="store_true", help="delete existing Risk work packages first")
    # Less output
    ap.add_argument("--quiet", action="store_true", help="do not print each API request")
    # Folder for the CSV files
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)),
                    help="folder for the CSV files")  # Help text
    a = ap.parse_args()  # Read the options

    risks = build_risks()  # Checked risk list
    reg, mat = write_csvs(risks, a.out)  # Always write the CSV files
    # Report the file paths
    print(f"Risk register written to {reg}\nSeverity matrix written to {mat}")
    if a.dry_run:  # Offline mode
        print_summary(risks)  # Print the tables
        return  # No API calls
    if not a.token:  # No token given
        sys.exit("\nSet your API token first, e.g. in PowerShell:\n"  # Explain how to set it
                 '  $env:OP_API_KEY = "paste-your-token-here"')  # PowerShell example

    op = OpenProject(a.url, a.token.strip(), verbose=not a.quiet)  # API client
    step(f"Connecting to {op.url}")  # Progress heading
    me = op.login()  # Check the token
    print(f"  Signed in as {me.get('name')}")  # Show who is signed in
    project, risk_type, fields = find_setup(op, op.url)  # Check the admin setup
    clear_risks(op, project, risk_type, a.reset)  # Handle risks from an earlier run
    users = team_hrefs(op)  # Team accounts
    ids = create_risks(op, project, risk_type, fields, users, risks)  # Create the RBS and the risks
    link_to_wbs(op, risks, ids, wbs_ids(op, project))  # Link the risks to the WBS
    create_views(op, project, risk_type, fields)  # Save the views
    print_summary(risks)  # Print the tables
    # Final message
    print(f"\n{op.calls} API requests sent.\nDone. Open {op.url}/projects/{PROJECT_IDENT}/work_packages "
          # Which views to open
          "and pick 'TRFD Risk register', 'TRFD Risk breakdown structure' or 'TRFD Risk severity' "
          "in the left sidebar.")  # End of the message


if __name__ == "__main__":  # Run as a script
    main()  # Build the portfolio
