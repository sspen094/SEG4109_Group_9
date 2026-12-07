# Dynamic Code Analysis Report

WBS 1.9.3 and 1.9.4, with an automated scan for 1.8.7. Code analyzed by running it: commit `57b5fe9` (main, Nov 27, 2026). Run on Nov 29, 2026 on Windows 11 with Python 3.15.0, Node.js 22.22.0 and Microsoft Edge (headless). Covers development testing (unit, component and system tests) and requirements-based and performance testing (Sommerville, Chapter 8).

## 1. Summary

| Check | Target | Result | Status |
| :--- | :--- | :--- | :--- |
| Python unit and integration tests | All pass | 48 of 48 | Pass |
| Python coverage (`trfd`, `app.py`) | 80% of lines | 86% lines (85% with branches) | Pass |
| Node.js tests (`packages/ingestion`) | All pass | 9 of 9 | Pass |
| Node.js coverage, source files only | No target set | 93% lines, 62% branches of the 7 files the tests load; 3 files are not loaded | Gap |
| TR3: sentiment agreement | 80% on 500 labelled items | The labelled set is not in the repository | **Not verified** |
| TR4, criterion 3: items tagged automatically | 70% | 91% of location-specific sample items | Pass on sample data |
| TR6: access by role | Three roles | 12 requests by 4 users, all as required | Pass |
| TR7: page load with 12 months of data | Under 3 s | 0.17 s at most in a browser (dashboard, cold cache) | Pass |
| TR8: cycle time | Finished before 06:00 | 0.9 s including live App Store collection | Pass |
| TR9: personal data removed | Usernames, handles, contact details | Profile links missed (D1); removed after the fix | Pass after fix |
| TR11: WCAG 2.1 AA, automated rules | No violations | 1 violation (D4) and 2 layout problems (D2, D3); none after the fix | Pass after fix |
| Criterion 1: five unattended daily cycles | 5 in a row | No scheduled night run found | **Not verified** |

Sections 3 to 5 describe commit `57b5fe9`, before the fixes. The defects found are in section 6, and the results after fixing them are in section 7.

## 2. Commands

```powershell
.venv\Scripts\python -m pytest --cov=trfd --cov=app --cov-branch --cov-report=term-missing
npm test
cd packages\ingestion; node --test --experimental-test-coverage --test-coverage-include='src/**'
.venv\Scripts\python docs\testing\acceptance_checks.py
```

`acceptance_checks.py` uses a temporary database and file. It does not touch `trfd.db` or `data/reviews.jsonl` and makes no network calls.

## 3. Unit and integration tests

| Suite | Tests | Passed | Time | Notes |
| :--- | ---: | ---: | ---: | :--- |
| Python (`tests/test_trfd.py`) | 48 | 48 | 5 s | Repeated 5 times with the same result. Also passes with `-X dev -W error`, so there are no unclosed connections or deprecation warnings |
| Node.js (`packages/ingestion/test`) | 9 | 9 | 0.1 s | Network calls replaced by test data |

### 3.1 Python coverage

| File | Statements | Missed | Line coverage | Not covered |
| :--- | ---: | ---: | ---: | :--- |
| `app.py` | 201 | 33 | 84% | Sign out, some admin form errors, deleting a user, "run now", the start-up block |
| `trfd/alerts.py` | 10 | 0 | 100% | |
| `trfd/auth.py` | 19 | 0 | 100% | |
| `trfd/collectors.py` | 67 | 5 | 93% | Bad dates and unreadable lines in the staging file |
| `trfd/gtfs.py` | 131 | 18 | 86% | Download and command line |
| `trfd/pipeline.py` | 77 | 8 | 90% | Failed cycle, command line |
| `trfd/scheduler.py` | 75 | 43 | **43%** | Running Node.js, retries, the nightly loop |
| `trfd/sentiment.py` | 29 | 0 | 100% | |
| `trfd/store.py` | 248 | 18 | 93% | Upgrade of an old database, some checks |
| `trfd/tagging.py` | 57 | 0 | 100% | |
| **Total** | **914** | **125** | **86%** | |

`scheduler.py` is the weak spot: acceptance criterion 1 and risk 6 depend on it. Its main path was run by hand for this report (section 4.2); the retries were not.

### 3.2 Node.js coverage

| File | Lines | Branches |
| :--- | ---: | ---: |
| `location.js` | 100% | 75% |
| `sources/app-store.js` | 100% | 78% |
| `sources/devvit-reddit.js` | 96% | 33% |
| `ingest.js` | 95% | 67% |
| `store.js` | 93% | 79% |
| `sources/yelp.js` | 91% | 40% |
| `http.js` | 13% | 100% |
| **Files loaded by the tests** | **93%** | **62%** |
| `sources/google-maps.js`, `cli.js`, `index.js` | Not loaded | Not loaded |

The default report shows 96% lines and 71% branches because it also counts the test files. The figures above count source files only. The Google Maps adapter has no test.

## 4. Performance

### 4.1 Page load, 12 months of data (TR7)

8,760 live-format items (one per hour for a year). Server time is measured over HTTP, 20 requests per page:

| Page | Median (ms) | Slowest (ms) | Size (KB) |
| :--- | ---: | ---: | ---: |
| `/` (dashboard) | 17 | 22 | 50 |
| `/?days=365` | 20 | 21 | 50 |
| `/feedback` | 7 | 13 | 120 |
| `/feedback?route=1&sentiment=negative` | 7 | 8 | 121 |
| `/feedback?q=late` | 7 | 9 | 120 |
| `/feedback/1` | 3 | 8 | 3 |
| `/api/hotspots` | 7 | 7 | 49 |
| `/api/feedback` (no filter, all items) | 34 | 49 | 2,743 |

Full load in Edge (navigation start to the load event, including the chart and map scripts from the CDN), 5 loads per page:

| Page | Cold cache (ms) | Warm cache (ms) |
| :--- | ---: | ---: |
| `/` | 137 to 172 | 48 to 73 |
| `/feedback` | 32 to 41 | 32 to 34 |
| `/admin` | 20 to 24 | 16 to 19 |

All pages are far below 3 s. The browser and server ran on one laptop, so add the network delay of the demonstration site. Map tiles load after the page.

### 4.2 Nightly cycle (TR8)

| Measure | Result |
| :--- | :--- |
| Full cycle, `python -m trfd.scheduler --once` (live App Store collection, then the pipeline) | 0.9 s; 34 reviews fetched, 69 items stored, 3 alerts |
| Live collection repeated | 34 fetched, 0 new: no duplicates |
| Pipeline on 8,760 new records | 0.56 s |
| Five more pipeline cycles on the same data | 0 new records each, 0.34 s each |
| Peak Python memory in a cycle | 12 MB |
| SQLite `integrity_check` and `foreign_key_check` | ok, 0 rows |

Only the App Store runs live: there are no Reddit or Google credentials yet, so those sources use the sample dataset (exclusion 10).

## 5. Requirements checks

### 5.1 Access by role (TR6)

| Request | Signed out | executive | staff | admin |
| :--- | :--- | :--- | :--- | :--- |
| GET `/health` | 200 | 200 | 200 | 200 |
| GET `/`, `/feedback`, `/feedback/1` | To sign in | 200 | 200 | 200 |
| GET `/admin` | To sign in | 403 | 403 | 200 |
| GET `/api/feedback`, `/api/hotspots` | 401 | 200 | 200 | 200 |
| POST `/feedback/1` (retag) | To sign in | 403 | 302 saved | 302 saved |
| POST `/api/feedback/1/override` | 401 | 403 | 200 | 200 |
| POST `/admin/settings`, `/admin/users`, `/admin/users/999/delete` | To sign in | 403 | 403 | 302 done |

### 5.2 Hostile input

120 requests with five SQL injection strings in every filter of `/`, `/feedback` and `/api/feedback`: no error and no data leaked. 20 override requests with the same strings: all rejected with 400. The number of feedback rows and users did not change.

### 5.3 Tagging (criterion 3) and sentiment (TR3)

- The sample dataset has 88 records, 86 after the filters. Of 65 location-specific items, 59 (91%) are tagged to a route or stop. Counting all 86 items, including app and fare feedback that has no location, it is 60 (70%). The sample text was written by the team, so live text may do worse.
- TR3 needs the 500-item labelled set (WBS 1.6.1). Once it exists as a CSV with columns `text` and `label`, run `acceptance_checks.py --labels <file>` to get the agreement and the confusion matrix. With 10 live App Store reviews in the last 12 months, the set will need curated public posts.

### 5.4 Personal data (TR9)

| Text contains | Removed before storage |
| :--- | :--- |
| Phone number (dashes, brackets, dots) | Yes |
| Email address | Yes |
| `@name`, `u/name`, `/u/name` | Yes |
| `reddit.com/user/name`, `https://www.reddit.com/u/name` | **No (D1)** |
| A person's name | **No** (see section 8) |

### 5.5 Accessibility, automated rules (TR11)

axe-core 4.14.1, WCAG 2.0 and 2.1 A and AA rules, on the sign-in, dashboard, feedback, retagging and admin pages at 1366 and 390 pixels wide, in the light and dark themes.

- One violation: D4. No browser script errors.
- Contrast could not be decided on the logo (gradient background), and on the zoom buttons of the map the label rule could not be decided. Check these by hand.
- Automated rules find only some problems. The manual part of 1.8.7 (keyboard, screen reader, zoom to 400%) is still to be done.

## 6. Defects found (input to WBS 1.9.6)

All five are fixed (pull request #10). D1, D4 and D5 have automated tests that failed before the fix. D2 and D3 are layout defects and were checked in the browser.

| ID | Severity | Defect | Fix |
| :--- | :--- | :--- | :--- |
| D1 | High (TR9, risk 3) | Usernames inside Reddit profile links are stored. Found while fixing: a username with an escaped underscore (`u/name\_x`, as Reddit text can contain) was only partly removed | `pipeline.scrub_pii` also replaces Reddit profile links, and the handle rule allows an escaped underscore |
| D2 | Medium (TR5, TR11) | On the retagging page the four fields run off the card and 335 pixels off the right side of a 1366-pixel screen (425 on a phone), because the route list has long names | `static/app.css`: the fields take the width of the card |
| D3 | Low (TR11) | On a phone the feedback page scrolls 428 pixels sideways into empty space | `static/app.css`: hidden labels stay inside their table |
| D4 | Medium (TR11) | On a phone the run log on the admin page cannot be scrolled with the keyboard (axe `scrollable-region-focusable`, serious) | `admin.html`: the table is a labelled region with a tab stop. The override history in `item.html` gets the same |
| D5 | Low (TR8) | `runs.started_at` is set after the Node.js step, so the run log leaves out collection time | `scheduler.nightly_cycle` and the Admin page take the start time before the Node.js step |

## 7. Regression test after the fixes (WBS 1.9.6)

| Check | Before | After |
| :--- | :--- | :--- |
| Python tests | 48 passed | 58 passed (10 added) |
| Python line coverage | 86%; `scheduler.py` 43% | 87%; `scheduler.py` 47% |
| Node.js tests | 9 passed | 9 passed |
| flake8, pylint, bandit, ESLint | 0, 9.89, 16, 0 | 0, 9.89, 16, 0 |
| Personal-data checks (section 5.4) | 7 of 10 removed | 9 of 10 removed; a person's name is still kept |
| axe-core violations, 5 pages, 2 widths, 2 themes | 1 page | None |
| Sideways scrolling | Retagging page 335 and 425 pixels, feedback page 428 | None |
| Slowest browser load of the dashboard (cold cache) | 172 ms | 184 ms |
| Pipeline cycle on 8,760 new records | 0.56 s | 0.59 s |
| Access by role, hostile input, tagging share | Section 5 | Same results |

Stored data: the 29 items in the database on the machine used for this report were checked with the new scrubber and none needs to change. A database with live Reddit data would need the new scrubber run over its stored items (risk 3 contingency).

## 8. Not verified, and decisions for the group

1. **Criterion 1, five consecutive daily cycles.** The run log on the machine used for this report has no scheduled night run. The last five nights that end by Dec 5 are Dec 1 to Dec 5 (02:00 each), so the scheduler must be running by the evening of Nov 30, on a machine that stays on. Starting on Nov 29 leaves one spare night.
2. **TR3, 80% agreement.** Waiting for the labelled set.
3. **Names in post text.** TR9 lists usernames, handles and contact details; the risk assessment (risk 3) also lists names. The scrubber does not detect names. Either accept this and say so, or add a rule.
4. **Coverage of `scheduler.py` (47% after the fixes)** and of `google-maps.js` (none): add tests if time allows.
5. **Docker image: done.** `ap046/trfd-dashboard:2.1` was built from `d11624e` on Nov 29 and includes these fixes; its files matched the repository at that commit. The container started, answered sign-in, the dashboard and the API, and ran a full cycle with live App Store reviews (34 fetched, 10 from the last 12 months stored). `2.2` (now also `latest`) was built from `f08aa6e` on Dec 7. It adds the hover, pressed and focus styles from pull request #12 and the line comments from pull request #15. Its pages and API responses are the same as those of `2.1`; only the stylesheet and the scripts changed.
6. **App Store feed.** For a few minutes on Nov 29 Apple returned an empty feed, and collection reported 0 reviews without an error. Reviews collected earlier stay in the staging file. On a new container, run the collection again if the App Store shows sample data.
