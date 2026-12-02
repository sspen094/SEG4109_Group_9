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

import argparse
import csv
import os
import sys

try:
    from build_trfd_wbs import (ApiError, OpenProject, PROJECT_IDENT, TEAM, elements, href,
                                person, q, step)
except ImportError:
    sys.exit("build_trfd_risks.py needs build_trfd_wbs.py in the same folder.")

# ---------------------------------------------------------------------------
# 1. Risk data, from the final Phase 2 risk register and response matrix, risk breakdown
#    structure and severity matrix. Risks 1-4 are the four Phase 1 risks.
# ---------------------------------------------------------------------------

SCALE = {1: "Very Low", 2: "Low", 3: "Medium", 4: "High", 5: "Very High"}  # probability, impact
SEVERITIES = ("Critical", "High", "Medium", "Low")
STRATEGIES = ("Avoid", "Mitigate", "Transfer", "Accept", "Avoid / Mitigate", "Mitigate / Accept")
PHASE1_RISKS = (1, 2, 3, 4)

# Risk breakdown structure: category, its sub-categories, and the risk sources under each.
RBS = [
    ("Technical", [
        ("Performance & Quality", ["Accessibility non-conformance",
                                   "Dashboard load time under large data volume"]),
        ("Requirements & Scope", ["Ambiguous acceptance criteria / Scope creep"]),
        ("Technology & Architecture", ["Unproven sentiment / NLP model accuracy",
                                       "Complex component integration (pipeline)"]),
        ("Tagging & Data Resolution", ["GTFS feed mismatch / Colloquial route resolution"]),
    ]),
    ("External", [
        ("API & Third-Party Access", ["API access denial or revocation (Reddit, Google)",
                                      "Rate limits, quotas, or breaking changes"]),
        ("Data Compliance & ToS", ["Violation of platform Terms of Service"]),
    ]),
    ("Data & Privacy", [
        ("Data Quality", ["Sample dataset representativeness / label noise"]),
        ("Privacy & PII", ["PII leakage in unstructured body text"]),
    ]),
    ("Project Management", [
        ("Schedule & Resourcing", ["Fixed academic milestone slippage",
                                   "Team member availability / skill gaps"]),
        ("Documentation & Acceptance", ["Incomplete final report or demo artifacts"]),
    ]),
    ("Operational", [
        ("User Trust & Adoption", ["Alert fatigue / Low trust in automated scores"]),
        ("Operational Sustainability", ["Free-tier operational limits"]),
    ]),
]
CATEGORY_OF = {sub: cat for cat, subs in RBS for sub, _ in subs}

# (number, name, RBS sub-category, probability 1-5, impact 1-5, response strategy, owner,
#  description, response, trigger, contingency plan, affected WBS codes)
RISKS = [
    (1, "NLP misreads sarcasm", "Technology & Architecture", 5, 3, "Mitigate", "ali",
     "Sentiment engine misreads sarcasm/slang, corrupting trend charts",
     "Mitigate: Build 500-item validation set",
     "Agreement drops below 80% on validation set",
     "Flag low-confidence items for manual review. Adjust model before demo.",
     ["1.6.2", "1.6.3", "1.6.5"]),
    (2, "Feedback misattribution", "Tagging & Data Resolution", 3, 5, "Mitigate", "ali",
     "Vague feedback is misattributed to wrong route/stop/issue",
     "Mitigate: GTFS confidence threshold",
     "Auto-resolution drops below 70%",
     "Manual tagging queue. Filter dashboard by source. document unresolved items.",
     ["1.7.1", "1.7.2", "1.7.4"]),
    (3, "PII data leak", "Privacy & PII", 3, 5, "Mitigate", "sam",
     "PII in body text leaks to dashboard despite username removal",
     "Mitigate: PII scrub before storage",
     "PII detected in staging or sample data",
     "Purge and re-scrub affected data. Restrict dashboard access immediately.",
     ["1.5.6"]),
    (4, "API access denied/limited", "API & Third-Party Access", 5, 5, "Mitigate / Accept", "ali",
     "API access denied, limited, or changed mid-project",
     "Mitigate: Apply early; Accept: Use sample data",
     "API denial, limit change, or access delay",
     "Demonstrate affected source on curated anonymized sample dataset",
     ["1.3.3", "1.5.1", "1.5.2", "1.5.3"]),
    (5, "GTFS feed changes", "Tagging & Data Resolution", 3, 5, "Mitigate", "ali",
     "GTFS/colloquial route resolution fails or feed changes",
     "Mitigate: Pin GTFS version",
     "GTFS schema change or resolution rate drops",
     "Use last known good GTFS feed. Manual mapping table for demo.",
     []),
    (6, "Free-tier quota limits", "Operational Sustainability", 3, 3, "Mitigate", "aryan",
     "Free-tier quotas or operational limits block nightly collection",
     "Mitigate: Monitor quotas; cache data",
     "Quota warning or collection failure",
     "Use cached/backfilled data for demo. Reduce nonessential processing.",
     ["1.5.7", "1.9.4", "1.9.5"]),
    (7, "Dashboard slow (>3s)", "Performance & Quality", 3, 3, "Mitigate", "liam",
     "Dashboard exceeds 3-second load target with 12 months of data",
     "Mitigate: Precompute aggregates",
     "Page load exceeds 3 seconds",
     "Default to shorter date range. Optimize queries before milestone.",
     []),
    (8, "Schedule slip / Availability", "Schedule & Resourcing", 5, 3, "Mitigate / Accept", "aryan",
     "Team availability or schedule slip threatens fixed milestones",
     "Mitigate: Weekly stand-ups; Accept: Absorb hours",
     "Missed milestone or member unavailable",
     "Rebalance tasks. Defer non-acceptance extras. Escalate to instructor.",
     ["1.2.4", "1.6.2", "1.8.2", "1.8.8", "1.10.1"]),
    (9, "Scope creep", "Requirements & Scope", 3, 3, "Avoid / Mitigate", "aryan",
     "Scope creep: French support, mobile app, CRM, real-time collection",
     "Avoid: Freeze scope baseline",
     "New feature request or \"while we're at it\" change",
     "Log as future phase. Do not commit without scope review.",
     ["1.3.1"]),
    (10, "WCAG accessibility fails", "Performance & Quality", 3, 3, "Mitigate", "liam",
     "Interface fails WCAG 2.1 Level AA requirements",
     "Mitigate: Run automated axe checks",
     "Accessibility audit failure",
     "Fix blockers before demo. Document known exceptions if unavoidable.",
     []),
    (11, "ToS violation", "Data Compliance & ToS", 3, 5, "Avoid / Mitigate", "sam",
     "Collection violates platform ToS or rate limits",
     "Avoid: Use official APIs only",
     "ToS ambiguity or platform warning",
     "Stop collection for that source. Use sample data. Document decision.",
     []),
    (12, "Alert fatigue", "User Trust & Adoption", 3, 3, "Mitigate", "liam",
     "Alert false positives cause alert fatigue and reduce staff trust",
     "Mitigate: Tune thresholds",
     "Staff report alert noise",
     "Raise threshold. Switch to daily digest. Explain alert logic.",
     []),
    (13, "Integration failure", "Technology & Architecture", 3, 5, "Mitigate", "sam",
     "Integration failure across collection \u2192 sentiment \u2192 tagging \u2192 dashboard",
     "Mitigate: Integration tests at milestones",
     "Integration test fails or data shape mismatch",
     "Isolate adapter layer. Fix before next milestone. Use static fixtures.",
     ["1.4.5", "1.8.8"]),
    (14, "Incomplete documentation", "Documentation & Acceptance", 3, 3, "Mitigate", "ali",
     "Documentation or final demonstration is incomplete",
     "Mitigate: Assign documentation owner",
     "Documentation behind schedule",
     "Prioritize acceptance artifacts and final report. Trim nonessential extras.",
     []),
    (15, "Poor sample data", "Data Quality", 3, 3, "Mitigate", "aryan",
     "Sample dataset fallback is not representative or poorly disclosed",
     "Mitigate: Curate sample with known labels",
     "API access denied. Sample needed for demo",
     "Clearly disclose sample limitations in final report and demo.",
     []),
]

FIELDS = ["Probability", "Impact", "Severity", "Response strategy", "Trigger", "Contingency plan"]


def severity(s):
    """Severity matrix legend: 15-25 Critical, 10-14 High, 5-9 Medium, 1-4 Low."""
    return "Critical" if s >= 15 else "High" if s >= 10 else "Medium" if s >= 5 else "Low"


def build_risks():
    risks = []
    for (no, name, sub, p, i, strategy, owner, description, response, trigger, contingency,
         wbs) in RISKS:
        assert no == len(risks) + 1, no
        assert sub in CATEGORY_OF and p in SCALE and i in SCALE and owner in TEAM, no
        assert strategy in STRATEGIES, no
        risks.append(dict(no=no, code=f"Risk {no}", name=name, category=CATEGORY_OF[sub],
                          subcategory=sub, probability=p, impact=i, score=p * i,
                          severity=severity(p * i), strategy=strategy, owner=owner,
                          description=description, response=response, trigger=trigger,
                          contingency=contingency, wbs=wbs))
    return risks


def risk_text(r):
    lines = [
        f"**{r['code']}: {r['name']}** ({r['category']} / {r['subcategory']})", "",
        f"**Risk:** {r['description']}", "",
        f"* Probability: {r['probability']} of 5; Impact: {r['impact']} of 5; "
        f"score {r['score']} of 25, severity {r['severity']}",
        f"* Response strategy: {r['strategy']}",
        f"* Response: {r['response']}",
        f"* Trigger: {r['trigger']}",
        f"* Contingency plan: {r['contingency']}",
        f"* Risk owner: {person(r['owner'])}",
    ]
    if r["wbs"]:
        lines.append(f"* Affects WBS: {', '.join(r['wbs'])}")
    return "\n".join(lines)


def label(n):
    return f"{n} ({SCALE[n]})"


def matrix(risks):
    grid = {(p, i): [] for p in SCALE for i in SCALE}
    for r in risks:
        grid[(r["probability"], r["impact"])].append(str(r["no"]))
    return grid


def write_csvs(risks, folder):
    reg = os.path.join(folder, "TRFD_risk_register.csv")
    with open(reg, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Risk ID", "RBS category", "Risk", "Risk description", "Probability (1-5)",
                    "Impact (1-5)", "Score (P x I)", "Severity", "Response strategy",
                    "Response actions", "Trigger", "Contingency plan", "Risk owner", "Affected WBS"])
        for r in risks:
            w.writerow([r["no"], f"{r['category']} / {r['subcategory']}", r["name"],
                        r["description"], r["probability"], r["impact"], r["score"], r["severity"],
                        r["strategy"], r["response"], r["trigger"], r["contingency"],
                        person(r["owner"]), ", ".join(r["wbs"])])
    mat = os.path.join(folder, "TRFD_risk_matrix.csv")
    grid = matrix(risks)
    levels = sorted(SCALE)
    with open(mat, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Likelihood \\ Impact"] + [label(i) for i in levels])
        for p in reversed(levels):
            w.writerow([label(p)] + [", ".join(grid[(p, i)]) for i in levels])
    return reg, mat


def print_summary(risks):
    print("\nRisk breakdown structure and register")
    for cat, subs in RBS:
        print(f"  {cat}")
        for sub, _ in subs:
            print(f"    {sub}")
            for r in risks:
                if r["subcategory"] == sub:
                    print(f"      {r['code']:<8} {r['name'][:30]:<30} P={r['probability']} "
                          f"I={r['impact']} {r['score']:>2}/25 {r['severity']:<8} "
                          f"{r['strategy']:<17} {TEAM[r['owner']][0]}")
    grid = matrix(risks)
    levels = sorted(SCALE)
    cell = 25
    print("\nRisk severity matrix (rows: likelihood, columns: impact)")
    print(" " * 17 + "".join(f"{label(i):<{cell}}" for i in levels))
    for p in reversed(levels):
        print(f"  {label(p):<15}" + "".join(f"{(', '.join(grid[(p, i)]) or '-'):<{cell}}"
                                            for i in levels))
    counts = {s: sum(r["severity"] == s for r in risks) for s in SEVERITIES}
    print(f"\n{len(risks)} risks in {len(RBS)} categories: "
          + ", ".join(f"{n} {s}" for s, n in counts.items())
          + f"  ({sum(r['no'] in PHASE1_RISKS for r in risks)} from Phase 1)")


# ---------------------------------------------------------------------------
# 2. OpenProject steps
# ---------------------------------------------------------------------------


def setup_help(url, problem):
    return (f"\n{problem}\n\nOne-time setup (as admin):\n"
            "  1. Administration > Work packages > Types > + Type: name it Risk, save.\n"
            "  2. Administration > Custom fields > Work packages > + New custom field, each with\n"
            "     'For all projects' ticked: Probability and Impact (List: 1, 2, 3, 4, 5),\n"
            "     Severity (List: Critical, High, Medium, Low), Response strategy (List: Avoid,\n"
            "     Mitigate, Transfer, Accept, Avoid / Mitigate, Mitigate / Accept), Trigger (Text),\n"
            "     Contingency plan (Long text). List values go in each field's Items tab.\n"
            "  3. Types > Risk > Form configuration: drag the 6 fields from Inactive into a group, save.\n"
            f"  4. {url}/projects/{PROJECT_IDENT}/settings/types: tick Risk, save.\n"
            "Then run this script again.")


def find_setup(op, url):
    step("Project, Risk type and custom fields")
    try:
        project = op.get(f"/api/v3/projects/{PROJECT_IDENT}")
    except ApiError as e:
        if e.status == 404:
            sys.exit(f"\nProject '{PROJECT_IDENT}' not found. Run build_trfd_wbs.py first.")
        raise
    types = {t["name"]: t for t in elements(op.get(f"/api/v3/projects/{project['id']}/types"))}
    if "Risk" not in types:
        sys.exit(setup_help(url, "The Risk type is not enabled in the TRFD project."))
    risk_type = types["Risk"]
    schema = op.get(f"/api/v3/work_packages/schemas/{project['id']}-{risk_type['id']}")
    fields = {}
    for key, prop in schema.items():
        if not key.startswith("customField") or not isinstance(prop, dict) or "name" not in prop:
            continue
        options = {}
        for opt in prop.get("_embedded", {}).get("allowedValues", []):
            options[str(opt.get("value", opt.get("name", ""))).strip().lower()] = href(opt)
        if not options:
            for link in prop.get("_links", {}).get("allowedValues", []) or []:
                if isinstance(link, dict) and link.get("href"):
                    options[str(link.get("title", "")).strip().lower()] = link["href"]
        fields[prop["name"].strip().lower()] = dict(key=key, type=prop.get("type"), options=options)
    missing = [f for f in FIELDS if f.lower() not in fields]
    if missing:
        sys.exit(setup_help(url, "These fields are not on the Risk type's form yet: "
                            + ", ".join(missing) + " (step 3)."))
    found = {f: fields[f.lower()] for f in FIELDS}
    levels = [str(n) for n in SCALE]
    needed = {"Probability": levels, "Impact": levels, "Severity": SEVERITIES,
              "Response strategy": STRATEGIES}
    for f, values in needed.items():
        absent = [v for v in values if v.lower() not in found[f]["options"]]
        if absent:
            sys.exit(setup_help(url, f"Custom field '{f}' is missing the list value(s) "
                                     f"{', '.join(absent)} (its Items tab)."))
    print(f"  Project id {project['id']}, Risk type id {risk_type['id']}")
    print("  Fields: " + ", ".join(f"{f} = {found[f]['key']}" for f in FIELDS))
    return project, risk_type, found


def clear_risks(op, project, risk_type, reset):
    flt = q([{"type": {"operator": "=", "values": [str(risk_type["id"])]}},
             {"status": {"operator": "*", "values": []}}])
    existing = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                               f"&filters={flt}"))
    if not existing:
        return
    if not reset:
        sys.exit(f"\nThe project already has {len(existing)} Risk work packages. Run with --reset to "
                 "delete them (only Risk work packages; the WBS is not touched) and rebuild.")
    step(f"Reset: deleting {len(existing)} existing Risk work packages")
    for wp in sorted(existing, key=lambda w: -w["id"]):
        try:
            op.delete(f"/api/v3/work_packages/{wp['id']}")
        except ApiError as e:
            if e.status != 404:
                raise


def team_hrefs(op):
    users = {}
    for key, (_, _, login) in TEAM.items():
        try:
            found = elements(op.get("/api/v3/users?filters=" +
                                    q([{"login": {"operator": "=", "values": [login]}}])))
            if found:
                users[key] = href(found[0])
        except ApiError:
            pass
    if len(users) < len(TEAM):
        print("  ! Some team accounts were not found; their risks will have no Assignee")
    return users


def wbs_ids(op, project):
    wps = elements(op.get(f"/api/v3/projects/{project['id']}/work_packages?pageSize=1000"
                          f"&filters={q([])}"))
    return {wp["subject"].split(" ", 1)[0]: wp["id"] for wp in wps}


def field_value(body, links, field, value):
    if field["type"] == "CustomOption":
        links[field["key"]] = {"href": field["options"][value.lower()]}
    elif field["type"] == "Formattable":
        body[field["key"]] = {"format": "markdown", "raw": value}
    else:
        body[field["key"]] = value


def create_risks(op, project, risk_type, fields, users, risks):
    step("Risk breakdown structure and risk register")
    path = f"/api/v3/projects/{project['id']}/work_packages?notify=false"
    type_link = {"href": href(risk_type)}
    ids = {}

    def rbs_node(subject, raw, parent=None):
        links = {"type": type_link}
        if parent:
            links["parent"] = {"href": f"/api/v3/work_packages/{parent}"}
        return op.post(path, {"subject": subject, "scheduleManually": True,
                              "description": {"format": "markdown", "raw": raw},
                              "_links": links}, note=subject)["id"]

    for cat, subs in RBS:
        cat_id = rbs_node(cat, f"**{cat}** (risk breakdown structure category)\n\nSub-categories: "
                          + ", ".join(sub for sub, _ in subs) + ".")
        for sub, sources in subs:
            sub_id = rbs_node(sub, f"**{cat} / {sub}** (risk breakdown structure sub-category)"
                              "\n\nRisk sources: " + "; ".join(sources) + ".", cat_id)
            for r in [r for r in risks if r["subcategory"] == sub]:
                body = {"subject": f"{r['code']}: {r['name']}", "scheduleManually": True,
                        "description": {"format": "markdown", "raw": risk_text(r)}}
                links = {"type": type_link, "parent": {"href": f"/api/v3/work_packages/{sub_id}"}}
                if r["owner"] in users:
                    links["assignee"] = {"href": users[r["owner"]]}
                field_value(body, links, fields["Probability"], str(r["probability"]))
                field_value(body, links, fields["Impact"], str(r["impact"]))
                field_value(body, links, fields["Severity"], r["severity"])
                field_value(body, links, fields["Response strategy"], r["strategy"])
                field_value(body, links, fields["Trigger"], r["trigger"])
                field_value(body, links, fields["Contingency plan"], r["contingency"])
                body["_links"] = links
                try:
                    wp = op.post(path, body, note=f"{r['code']}: {r['name']}"[:60])
                except ApiError as e:
                    sys.exit(f"\nCould not create {r['code']}: {e.detail()}")
                ids[r["code"]] = wp["id"]
    return ids


def link_to_wbs(op, risks, ids, wbs):
    step("Links from risks to the WBS work packages they affect")
    n, missing = 0, set()
    for r in risks:
        for code in r["wbs"]:
            if code not in wbs:
                missing.add(code)
                continue
            try:
                op.post(f"/api/v3/work_packages/{ids[r['code']]}/relations",
                        {"type": "relates", "_links": {"to": {"href": f"/api/v3/work_packages/{wbs[code]}"}}},
                        note=f"{r['code']} relates to {code}")
                n += 1
            except ApiError as e:
                if not (e.status == 422 and "taken" in e.detail().lower()):
                    print(f"  ! {r['code']} -> {code}: {e.detail()}")
    print(f"  {n} links created" + (f"; WBS items not found: {', '.join(sorted(missing))}"
                                    f" (run build_trfd_wbs.py first)" if missing else ""))


def create_views(op, project, risk_type, fields):
    step("Saved views")
    try:
        have = {x["name"] for x in elements(op.get(
            "/api/v3/queries?filters=" + q([{"project": {"operator": "=", "values": [str(project["id"])]}}])))}
    except ApiError:
        have = set()
    col = lambda name: {"href": f"/api/v3/queries/columns/{name}"}
    cf = {f: fields[f]["key"] for f in FIELDS}
    type_filter = {"_links": {"filter": {"href": "/api/v3/queries/filters/type"},
                              "operator": {"href": "/api/v3/queries/operators/="},
                              "values": [{"href": href(risk_type)}]}}
    risks_only = {"_links": {"filter": {"href": f"/api/v3/queries/filters/{cf['Probability']}"},
                             "operator": {"href": "/api/v3/queries/operators/*"}}}
    views = [
        ("TRFD Risk register", [type_filter, risks_only], False, None,
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Severity"], cf["Response strategy"],
          cf["Trigger"], "assignee"]),
        ("TRFD Risk breakdown structure", [type_filter], True, None,
         ["id", "subject", cf["Severity"], cf["Response strategy"], "assignee"]),
        ("TRFD Risk severity", [type_filter, risks_only], False, cf["Severity"],
         ["id", "subject", cf["Probability"], cf["Impact"], cf["Response strategy"], "assignee"]),
    ]
    for name, filters, hierarchy, group, cols in views:
        if name in have:
            print(f"  = {name} (already exists)")
            continue
        body = {"name": name, "public": True, "filters": filters, "showHierarchies": hierarchy,
                "timelineVisible": False,
                "_links": {"project": {"href": href(project)}, "columns": [col(c) for c in cols],
                           "sortBy": [{"href": "/api/v3/queries/sort_bys/id-asc"}]}}
        if group:
            body["_links"]["groupBy"] = {"href": f"/api/v3/queries/group_bys/{group}"}
        try:
            query = op.post("/api/v3/queries", body)
        except ApiError as e:
            print(f"  ! Could not save '{name}' ({e.detail()}). Filter the work package list by "
                  "Type = Risk by hand instead.")
            continue
        try:
            op.post("/api/v3/views/work_packages_table", {"_links": {"query": {"href": href(query)}}})
        except ApiError:
            pass
        print(f"  + {name}")


def main():
    ap = argparse.ArgumentParser(description="Build the TRFD risk portfolio in OpenProject")
    ap.add_argument("--url", default=os.environ.get("OP_URL", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("OP_API_KEY"))
    ap.add_argument("--dry-run", action="store_true", help="no API calls; print the register, write CSVs")
    ap.add_argument("--reset", action="store_true", help="delete existing Risk work packages first")
    ap.add_argument("--quiet", action="store_true", help="do not print each API request")
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)),
                    help="folder for the CSV files")
    a = ap.parse_args()

    risks = build_risks()
    reg, mat = write_csvs(risks, a.out)
    print(f"Risk register written to {reg}\nSeverity matrix written to {mat}")
    if a.dry_run:
        print_summary(risks)
        return
    if not a.token:
        sys.exit("\nSet your API token first, e.g. in PowerShell:\n"
                 '  $env:OP_API_KEY = "paste-your-token-here"')

    op = OpenProject(a.url, a.token.strip(), verbose=not a.quiet)
    step(f"Connecting to {op.url}")
    me = op.login()
    print(f"  Signed in as {me.get('name')}")
    project, risk_type, fields = find_setup(op, op.url)
    clear_risks(op, project, risk_type, a.reset)
    users = team_hrefs(op)
    ids = create_risks(op, project, risk_type, fields, users, risks)
    link_to_wbs(op, risks, ids, wbs_ids(op, project))
    create_views(op, project, risk_type, fields)
    print_summary(risks)
    print(f"\n{op.calls} API requests sent.\nDone. Open {op.url}/projects/{PROJECT_IDENT}/work_packages "
          "and pick 'TRFD Risk register', 'TRFD Risk breakdown structure' or 'TRFD Risk severity' "
          "in the left sidebar.")


if __name__ == "__main__":
    main()
