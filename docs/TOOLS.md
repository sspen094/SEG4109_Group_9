# Tools and Resources

As of Nov 29, 2026. All tools are free or have a free tier (TR12).

## Modeling

| Tool | Used for | Where |
| :--- | :--- | :--- |
| Visual Paradigm Online | Data flow diagrams | Phase 1 report (context DFD) |
| Mermaid | Architecture, data pipeline, ERD and network diagrams, drawn by GitHub from text | [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_PIPELINE.md](DATA_PIPELINE.md), [DATA_MODEL.md](DATA_MODEL.md), [NETWORK.md](risk-simulation/NETWORK.md); PNG copies in [diagrams/](diagrams/) |
| OpenProject 17.9.1 (Docker) | WBS, schedule, milestones, risk register | [openproject/](openproject/README.md): scripts for the OpenProject API, WBS and risk CSVs, and the build log. Each member runs a local copy. The WBS was built on Nov 7; the risk script was tested but not run on a real OpenProject instance |
| Python (standard library) | Monte Carlo and PERT simulation, in place of Crystal Ball or Primavera | [risk-simulation/](risk-simulation/RESULTS.md) |

## Versioning

| Tool | Used for | Where |
| :--- | :--- | :--- |
| Git and GitHub | Source code, documents, review | <https://github.com/sspen094/SEG4109_Group_9> |
| GitHub Flow | Short branches (`feature/*`, `fix/*`, `docs/*`) merged into `main` by pull request | Pull requests #1 and #3 to #10, all merged; issue #2, closed |
| Conventional Commits | Commit messages (`feat:`, `fix:`, `docs:`, `chore:`) | [METHODOLOGY.md](METHODOLOGY.md) |
| Docker Hub | Versioned images | `ap046/trfd-dashboard`: `1.0` (Nov 22), `2.0` (Nov 25), `2.1` (Nov 29, commit `d11624e`), `2.2` and `latest` (Dec 7, commit `f08aa6e`) |

## Development and testing

| Tool | Version | Used for |
| :--- | :--- | :--- |
| Python, Flask | 3.12 in Docker, 3.1.3 | Pipeline and dashboard |
| Node.js | 20.12 or newer | Ingestion package |
| SQLite | Bundled with Python | Storage |
| pytest, pytest-cov | 9.2.0, 7.1.0 | Python tests and coverage |
| node:test | Bundled with Node.js | Ingestion tests and coverage |
| flake8, pylint, radon, bandit | 7.5.0, 4.1.5, 6.0.1, 1.9.4 | Python static analysis ([report](testing/STATIC_ANALYSIS.md)) |
| ESLint | 10.16.0 | JavaScript static analysis |
| pip-audit, npm audit | 2.10.1, 10.9.4 | Known vulnerabilities in dependencies |
| axe-core | 4.14.1 | Automated accessibility rules ([report](testing/DYNAMIC_ANALYSIS.md)) |
| Docker | 29.9.3 | Container build |

## Data sources

| Source | Access | Status |
| :--- | :--- | :--- |
| App Store customer reviews RSS feed | Public, no key | Live |
| Reddit, through a Devvit app | Needs Reddit approval for External Endpoints | Sample data until a Devvit endpoint and token are configured |
| Google Places API | Key needed; review text may not be stored | Sample data |
| OC Transpo GTFS Schedule feed | Public, no key | Loaded: 178 routes, 61 stations |
