# Schedule Risk Simulation: Monte Carlo and PERT

WBS 1.2.8. Supports risk 8 (schedule slip and team availability). Method: PERT and PERT simulation (Larson & Gray, Chapter 7 appendix).

## 1. Result

| Question | Monte Carlo (main result) | PERT |
| :--- | :--- | :--- |
| Chance of finishing by Dec 5 (M6) | **4.2%** | 19.9% |
| Same, if the group also works Saturday Dec 5 | **57.1%** | 75.6% |
| Date met in 80% of runs (P80) | **Tue Dec 8** | Tue Dec 8 |
| Expected finish (working day; 60 = Fri Dec 4) | 60.9 (Mon Dec 7) | 60.6 (Mon Dec 7) |

The baseline has no slack in front of M6. Work is expected to run about one working day over, because the estimates allow more overrun (+50%) than underrun (-20%). The cause is where the slack sits: M1 to M4 each have 2 spare working days in front of them and M5 has 5, but with fixed gate dates that time cannot be carried forward. If work starts as soon as its inputs are ready, the same plan finishes by Dec 5 in 98.2% of runs.

![Histograms of the simulated finish date](results/histogram.png)

## 2. Method

| Item | Choice |
| :--- | :--- |
| Network | 55 work packages, 6 milestones and all finish-to-start links of the baseline WBS ([wbs.csv](wbs.csv)). The script stops unless the network reproduces every baseline date. The diagram and CPM table are in [NETWORK.md](NETWORK.md) |
| Estimates | **Group rule, not individual estimates:** most likely = WBS duration, optimistic = 0.8 times, pessimistic = 1.5 times the WBS duration, for every work package. The WBS has only one duration per package |
| Distribution | Beta-PERT, which has the same mean as PERT: te = (a + 4m + b) / 6. Triangular is run as a check |
| Calendar | Monday to Friday, day 1 = Mon Sep 14, 2026, no holidays, as in the baseline. M6 is a Saturday, so on time means done by Fri Dec 4 (day 60). A part day counts as that day |
| Gates | M1 to M6 hold their baseline dates: work after a gate does not start before it, and starts later if its inputs are late |
| Runs | 20,000 per scenario, seed 4105. With three other seeds the 4.2% was 3.9%, 4.1% and 4.3%. A separate short implementation gave 4.0% |

Run it with `python docs/risk-simulation/monte_carlo.py` (Python 3.12 or newer, no packages needed). It rewrites the files in [results/](results/) and `NETWORK.md`.

## 3. Scenarios

| | Scenario | By Dec 5 | If Sat Dec 5 is worked | P50 | P80 | P95 |
| :--- | :--- | ---: | ---: | :--- | :--- | :--- |
| A | **Gates held, beta-PERT (main result)** | **4.2%** | **57.1%** | Dec 7 | **Dec 8** | Dec 9 |
| B | Gates held, triangular distribution | 0.5% | 20.1% | Dec 8 | Dec 9 | Dec 10 |
| C | Gates held, Phase 1 fixed (already complete) | 4.4% | 56.8% | Dec 7 | Dec 8 | Dec 9 |
| D | M4 and M5 gates released | 31.5% | 74.0% | Dec 7 | Dec 8 | Dec 8 |
| E | M3, M4 and M5 gates released | 84.0% | 96.5% | Dec 3 | Dec 4 | Dec 7 |
| F | All gates released | 98.2% | 99.6% | Dec 1 | Dec 2 | Dec 4 |

- **A and B** differ because the triangular distribution puts more weight on overruns (mean 1.10 times the WBS duration, against 1.05). Both say the same thing: Dec 5 is not protected.
- **A and C** agree, so treating Phase 1 as uncertain or complete does not matter: the M1 gate absorbs it.
- **D to F** release a gate by letting the next work package start when its inputs are ready, without waiting for the gate date. The review itself still happens.

## 4. Comparison with PERT

PERT uses te = (a + 4m + b) / 6 and sigma = (b - a) / 6 on the longest expected path, with Z = (TS - TE) / sigma of the path. With this rule, te = 1.05 and sigma = 0.1167 times the WBS duration of each package.

| | Gates held | All gates released |
| :--- | :--- | :--- |
| Critical path | M4 (Nov 19), 1.8.6, 1.8.8, 1.9.3, 1.9.6 | 1.1.1, 1.1.3, 1.1.4, 1.1.6, 1.3.1, 1.3.2, 1.4.1, 1.4.2, 1.7.1, 1.7.2, 1.7.4, 1.8.5, 1.8.8, 1.9.3, 1.9.6 |
| Baseline length | 11 working days after day 49 | 53 working days |
| TE | 49 + 11.55 = 60.55 | 55.65 |
| Sigma of the path | 0.650 | 1.687 |
| TS | 60 | 60 |
| Z | (60 - 60.55) / 0.650 = -0.85 | (60 - 55.65) / 1.687 = 2.58 |
| PERT: chance of finishing by Dec 5 | 19.9% | 99.5% |
| Monte Carlo: chance of finishing by Dec 5 | 4.2% | 98.2% |

PERT is more optimistic because it looks at one path. The simulation also counts the paths that run beside it and can finish last: 1.10.1 in parallel with 1.9.6, 1.10.3 on the last day after the M5 gate, and 1.7.1, 1.7.2, 1.7.4, 1.8.5, which has one day of slack (merge bias).

## 5. What drives the finish date

Criticality index: share of runs (scenario A) in which the activity is on the path that sets the finish date. All values are in [activities.csv](results/activities.csv).

| WBS | Work package | Baseline slack (days) | Criticality | Rank correlation with finish |
| :--- | :--- | ---: | ---: | ---: |
| 1.8.8 | End-to-end component integration | 0 | 88.0% | 0.51 |
| 1.9.3 | Dynamic code analysis report | 0 | 87.5% | 0.52 |
| 1.8.6 | Threshold-based alerting | 0 | 63.6% | 0.26 |
| 1.10.1 | Final report and technical documentation | 0 | 44.5% | 0.28 |
| 1.9.6 | Defect fixing and regression testing | 0 | 43.5% | 0.28 |
| 1.8.5 | Retagging and override screen | 1 | 24.4% | 0.09 |
| 1.7.1, 1.7.2, 1.7.4 | GTFS loader, route and stop resolver, manual queue | 1 | 22.0% each | 0.08 to 0.15 |
| 1.10.3 | Lessons learned report | 0 | 12.0% | 0.03 |

## 6. Milestones

| Milestone | Baseline | Met, gates held | Met, gates released |
| :--- | :--- | ---: | ---: |
| M1 Phase 1 report and video | Oct 8 | 84.3% | 84.3% |
| M2 Requirements and WBS | Oct 22 | 94.7% | 97.2% |
| M3 Architecture, data model, wireframes | Nov 5 | 97.9% | 99.7% |
| M4 Pipeline on sample data | Nov 19 | 98.4% | 99.9% |
| M5 Dashboard prototype | Dec 3 | 100.0% | 100.0% |
| M6 Final report and demonstration | Dec 5 | 4.2% | 98.2% |

M1 to M5 are protected by the spare days in front of each gate. M6 is not.

## 7. Responses to consider (risk 8)

1. **Start work when its inputs are ready, not on the gate date.** Doing this from M3 on raises the chance of meeting Dec 5 from 4.2% to 84.0% at no cost, and P80 becomes Fri Dec 4.
2. **Plan Saturday Dec 5 as a working day.** On its own this raises the chance to 57.1%.
3. **Write 1.10.1 and 1.10.3 in parallel with testing.** Both wait for the end of a chain although most of their content exists earlier.
4. **Watch 1.8.8 and 1.9.3.** They decide the finish date in almost nine of ten runs. Trigger from the register: a critical-path package slips.

## 8. Limits

- The 0.8 and 1.5 factors are a rule for all packages, not estimates from their owners. Wider factors for risk 4, risk 1 or risk 8 work would lower the results.
- Durations are sampled independently. Midterms and finals (risk 8) affect everyone at once, which would widen the spread.
- People are not modelled. A member assigned to two packages at the same time is treated as available for both.
- Risk events from the register are not simulated separately; they are covered only by the pessimistic factor.
- It simulates the baseline plan, not progress to date. It needs actual dates and remaining durations per work package to forecast from today.
