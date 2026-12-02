# Static Code Analysis Report

WBS 1.9.2. Code analyzed without running it: commit `57b5fe9` (main, Nov 27, 2026). Run on Nov 29, 2026 with Python 3.15.0 and Node.js 22.22.0 on Windows 11. The Docker image uses Python 3.12.

## 1. Summary

| Tool | Version | Checks | Scope | Result |
| :--- | :--- | :--- | :--- | :--- |
| flake8 | 7.5.0 | Style and simple errors, 100 characters per line | `app.py`, `trfd`, `tests` | **0 issues** |
| pylint | 4.1.5 | Errors, design and code smells | `app.py`, `trfd` | **9.89 / 10**, 10 messages, no errors |
| radon | 6.0.1 | Cyclomatic complexity, maintainability | `app.py`, `trfd` (1,573 lines, 107 blocks) | **Average A (3.85)**; every file has maintainability A |
| bandit | 1.9.4 | Security | `app.py`, `trfd` | **16 findings: 0 high, 13 medium, 3 low** |
| ESLint | 10.16.0 | Errors, complexity limit 10, strict equality | `packages/ingestion`, `static` (16 files) and its own config file | **0 errors, 0 warnings** |
| TypeScript compiler | 6.0.3 | Type errors | `packages/reddit-devvit` | **0 errors** |
| pip-audit | 2.10.1 | Known vulnerabilities | `requirements.txt` | **None** |
| npm audit | npm 10.9.4 | Known vulnerabilities | All npm packages | **6: 2 high, 2 moderate, 2 low**, all in the Devvit deployment tool |

No finding needs a code change before M6. Two are worth fixing if time allows: S2 (network binding) and S7 (Devvit tool).

## 2. Commands

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m flake8 --max-line-length=100 app.py trfd tests
.venv\Scripts\python -m pylint --disable=missing-docstring app.py trfd
.venv\Scripts\python -m radon cc -s -a app.py trfd
.venv\Scripts\python -m radon mi -s app.py trfd
.venv\Scripts\python -m bandit -r app.py trfd
npm install --no-package-lock --workspaces=false
npm run lint
```

`flake8` without `--max-line-length=100` reports 210 lines over 79 characters and nothing else. The code is written to 100 characters.

## 3. Security findings (bandit) and how each was handled

| ID | Finding | Where | Severity | Decision | Reason |
| :--- | :--- | :--- | :--- | :--- | :--- |
| S1 | B608, SQL built from strings (11) | `store.py` lines 188, 196, 214, 223, 241, 253, 274, 286, 297, 337; `alerts.py` line 22 | Medium | **False positive** | See section 3.1 |
| S2 | B104, binds to all network interfaces | `app.py` line 322 | Medium | **Accepted** | Docker needs `0.0.0.0` to publish the port. Side effect: `python app.py` on a laptop is also reachable by others on the same network, with the published demo password. Suggested fix: default to `127.0.0.1` and set the address in the Dockerfile |
| S3 | B310, `urlopen` may open `file:` URLs | `gtfs.py` line 202 | Medium | **False positive** | The call is inside a check that the address starts with `http://` or `https://`. The zip is saved to a temporary folder and its members are read without extracting them |
| S4 | B404 and B603, subprocess | `scheduler.py` lines 17 and 47 | Low | **Accepted** | Arguments are passed as a list with no shell. The program is the Node.js found on the path, the script is fixed, and the two file paths come from environment variables set by whoever runs the server. No web request reaches them |
| S5 | B105, hard-coded password `trfd-demo` | `store.py` line 71 | Low | **Accepted for the demo** | It only seeds the three demo accounts on a new database, is documented in the README and can be changed with `TRFD_DEMO_PASSWORD`. Passwords are stored as Werkzeug hashes. It must be changed before any public deployment, which is out of scope (exclusion 9) |

### 3.1 Why S1 is a false positive

Every query passes values as bound parameters (`?`). Only these parts are placed in the SQL text, and none comes from a user:

| Part | Lines | Where it comes from |
| :--- | :--- | :--- |
| `{where}` | `store.py` 188 to 297 | `_where()` joins column names from the fixed tuple `FILTERS` and fixed conditions written in the code. Values are bound |
| `{int(limit)}` | `store.py` `query`, `by_route` | Converted to an integer first |
| `{bucket}` | `store.py` 274 | One of two constant strings |
| `{field}` | `store.py` 337 | `validate()` only returns names from the fixed tuple `EDITABLE` |
| `{window}` | `alerts.py` 22 | Empty or one constant string |

Confirmed at run time: 120 requests with injection strings in every filter and 20 in the override API changed nothing and leaked nothing ([DYNAMIC_ANALYSIS.md](DYNAMIC_ANALYSIS.md), section 5).

## 4. Code quality findings (pylint)

Docstring messages are turned off because the project does not require a docstring on every function; with them on there are 68 such messages and the score is 9.11.

| ID | Message | Where | Decision | Reason |
| :--- | :--- | :--- | :--- | :--- |
| P1 | W0718, catches any exception (2) | `app.py` 276, `scheduler.py` 82 | Accepted | The Admin page and the retry loop must survive any failure (risk 6). The failure is recorded in the `runs` table |
| P2 | W1510, `subprocess.run` without `check` | `scheduler.py` 47 | Accepted | The return code is read and included in the run status |
| P3 | W0621, name reused from the outer scope (3) | `app.py` 273 (2), `pipeline.py` 111 | Fix later | The outer names only exist in the `if __name__ == "__main__"` block. No effect on behaviour |
| P4 | R0914, more than 15 local variables (2) | `gtfs.py` 132, `pipeline.py` 90 | Accepted | One-pass functions; splitting them would pass the same values around |
| P5 | R0913 and R0917, six arguments | `store.py` 421 | Accepted | Three have defaults, and only the pipeline calls it |

## 5. Complexity and maintainability (radon, ESLint)

| Complexity rank | Blocks |
| :--- | ---: |
| A (1 to 5) | 82 |
| B (6 to 10) | 20 |
| C (11 to 20) | 5 |
| D or worse | 0 |

| Most complex functions | Complexity | Test coverage of the file (lines) |
| :--- | ---: | ---: |
| `collectors._from_ingestion` | 16 | 93% |
| `gtfs.station_rows` | 15 | 86% |
| `sentiment.score` | 14 | 100% |
| `pipeline.run_cycle` | 13 | 90% |
| `store.trend` | 12 | 93% |

The maintainability index is A for all 11 files. The lowest is `store.py` (28.2, where A means above 19): it holds schema, queries, settings, users and the run log in 461 lines. Splitting it is the first refactoring to make if the project continues. In JavaScript the highest complexity is 9 (`google-maps.js`).

## 6. JavaScript and TypeScript

- ESLint was added for this report: `eslint.config.js` and `npm run lint`. It uses the recommended rules plus `eqeqeq`, `no-var`, `prefer-const`, `no-shadow` and a complexity limit of 10. A file with three planted errors was rejected with all three, so the configuration works.
- `packages/reddit-devvit` is TypeScript and has its own `typecheck` script, which passes.
- Read by hand: Jinja2 escapes all template output (no `safe` filter), `static/overview.js` builds its map tooltip with `textContent`, and the CDN scripts and stylesheet carry integrity hashes. No place was found where rider text could run as script.

## 7. Dependencies

| ID | Finding | Decision | Reason |
| :--- | :--- | :--- | :--- |
| S6 | `requirements.txt` (Flask 3.1.3 and its dependencies): no known vulnerabilities | None needed | |
| S7 | `devvit` 0.15.4 brings in `isomorphic-git` (high) and `tmp` (high), plus four lower findings that depend on them | Deferred | They are in the command-line tool that uploads the Reddit app. They are not in the Docker image, and `packages/ingestion` has no npm dependencies. npm offers `devvit` 1.0.0, a breaking change; update it before the Reddit app is next deployed |

## 8. Not covered

- SonarQube Cloud was not set up: it needs the repository owner to link the project. It is free for public repositories and covers Python and JavaScript in one dashboard.
- The lint commands run by hand. No CI workflow runs them on pull requests yet.
