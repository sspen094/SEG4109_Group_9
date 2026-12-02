# TRFD – Phase 2 OpenProject work (SEG4105 Group 9)

Scripts that build our Transit Rider Feedback Dashboard (TRFD) plan in OpenProject through its REST API v3, plus the data files for the Phase 2 report.

## What's here

| File | What it is |
|---|---|
| `build_trfd_wbs.py` | Builds the **work breakdown structure** in OpenProject: 10 deliverables (1.1–1.10), 55 work packages, milestones M1–M6 on the Phase 1 dates, 97 finish-to-start dependencies, R/A from our Phase 1 RACI, saved WBS and Gantt views. |
| `build_trfd_risks.py` | Builds the **risk analysis portfolio**: risk breakdown structure (5 categories, 12 sub-categories), risk register with response matrix (15 risks: 4 from Phase 1 + 11 new), links to affected WBS items, 3 saved views. Needs a one-time admin setup (below). |
| `TRFD_WBS.csv` | WBS dictionary (codes, dates, durations, hours, R/A, predecessors) – for the report. |
| `TRFD_risk_register.csv` | Risk register with response matrix – for the report. |
| `TRFD_risk_matrix.csv` | Risk severity matrix (5 × 5, likelihood × impact) – for the report. |
| `wbs_build_log.txt` | Output of the WBS script on Aryan's OpenProject 17.9.1: every API request it sent, ending with "All 71 work packages match the planned dates". |

**Status:** the WBS was built in OpenProject 17.9.1 on Nov 7, 2026. The risk script was tested but not run on a real OpenProject instance.

## Run it on your own computer

OpenProject runs locally, so everyone runs their own copy. Each copy is separate: nothing syncs between them.

1. Install **Docker Desktop** and **Python 3** (tick "Add python.exe to PATH" on Windows).
2. Start OpenProject (PowerShell, one line). Replace `<your-own-random-string>` with a long random string of your own:
   ```powershell
   docker run -d --name openproject -p 8080:80 -e SECRET_KEY_BASE=<your-own-random-string> -e OPENPROJECT_HOST__NAME=localhost:8080 -e OPENPROJECT_HTTPS=false -e OPENPROJECT_DEFAULT__LANGUAGE=en openproject/openproject:17
   ```
3. Wait 3–5 minutes, open http://localhost:8080, log in as `admin` / `admin` and set a new password (10+ characters, with a symbol).
4. Create an API token: avatar → **My account** → **Access tokens** → **+ API token**. Copy it right away.
5. In the folder with these files:
   ```powershell
   $env:OP_API_KEY = "paste-your-token-here"
   python build_trfd_wbs.py
   ```
   On a brand-new OpenProject the first run will probably stop and print a settings link. Open it, tick **Epic**, **Task** and **Milestone**, click Save, and run the command again.
6. Open http://localhost:8080/projects/trfd/work_packages and pick the **TRFD WBS** or **TRFD Schedule (Gantt)** view in the left sidebar (the default view hides the closed Phase 1 items).

Later: `docker stop openproject` / `docker start openproject`. Never `docker rm` it – that deletes everything.

## Risk portfolio: one-time setup, then the script

The API can't create work package types or custom fields, so these are done by hand once (as admin):

1. **Risk type:** Administration → Work packages → Types → **+ Type** → name `Risk` → Save.
2. **6 custom fields:** Administration → Custom fields → Work packages → **+ New custom field**. For each: tick **For all projects**, keep **Used as a filter**, Save, then add the list values in the field's **Items** tab (not alphabetical).

   | Name | Format | Items |
   |---|---|---|
   | Probability | List | 1, 2, 3, 4, 5 |
   | Impact | List | 1, 2, 3, 4, 5 |
   | Severity | List | Critical, High, Medium, Low |
   | Response strategy | List | Avoid, Mitigate, Transfer, Accept, Avoid / Mitigate, Mitigate / Accept |
   | Trigger | Text | – |
   | Contingency plan | Long text | – |
3. **Put the fields on the form:** Types → Risk → **Form** tab. Drag the 6 fields from **Inactive attributes** into an existing group (e.g. under Accountable in *People*). Creating new groups is an Enterprise feature – not needed. Save.
4. **Enable Risk for TRFD:** http://localhost:8080/projects/trfd/settings/types → tick **Risk** → Save.
5. Run:
   ```powershell
   python build_trfd_risks.py
   ```
   If a setup step is missing, the script stops and says which one.

## Changing things

- The plan data is at the top of each script (`WBS` / `MILESTONES` in the WBS script, `RISKS` in the risk script). Edit it, then re-run with `--reset` (deletes and rebuilds only that script's work packages).
- `--dry-run` prints the plan and rewrites the CSVs without touching OpenProject.
- Commit the changed script so everyone re-runs the same version.

## Notes

- Dates are the **Phase 1 baseline** (start Sept 14, milestones Oct 8 – Dec 5), not actual progress.
- OpenProject 17.9 switches a work package to automatic scheduling when it gets a predecessor; the WBS script puts the milestones and Phase 1 work back on their fixed dates and checks every date at the end.
- The script creates local accounts for the four of us (`apandit`, `sspencer`, `lmadgett`, `amirzakhalili`, placeholder `@example.com` emails) so tasks can be assigned. Use `--no-team` to skip.
- **Never commit or share your API token.** It gives full access to your OpenProject.
