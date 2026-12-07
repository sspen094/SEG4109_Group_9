#!/usr/bin/env python3
"""Schedule risk simulation for TRFD (WBS 1.2.8).

Runs a Monte Carlo simulation over the WBS network in wbs.csv and compares it
with the PERT calculation (Larson & Gray, Chapter 7 appendix).

Estimates  optimistic = 0.8 x, most likely = 1.0 x, pessimistic = 1.5 x the
           WBS duration of every work package.
Calendar   Monday to Friday, day 1 = Mon Sep 14, 2026 (the baseline calendar).
Gates      milestones M1 to M6 keep their baseline dates: work after a gate
           cannot start before the gate date, even when its inputs are early.

    python docs/risk-simulation/monte_carlo.py
    python docs/risk-simulation/monte_carlo.py --runs 5000 --seed 1

Before simulating, the script checks that the network reproduces every
baseline date in wbs.csv. Results go to results/ and NETWORK.md next to this
file. Only the Python standard library is used (Python 3.12+).
"""
import argparse  # Command-line options
import csv  # Reads wbs.csv and writes the result tables
import datetime as dt  # Calendar dates
import math  # Rounding up and square roots
import random  # Random draws for the simulation
import statistics  # Mean, deviation, normal distribution and correlation
from collections import Counter, namedtuple  # Counters, and light record types
from pathlib import Path  # File paths

HERE = Path(__file__).resolve().parent  # Folder of this script
PROJECT_START = dt.date(2026, 9, 14)  # Day 1 of the baseline calendar (a Monday)
TARGET = 60               # working days from Sep 14 through Fri Dec 4; M6 is Sat Dec 5
OPTIMISTIC, PESSIMISTIC = 0.8, 1.5  # Duration multipliers for the best and the worst case
EPS = 1e-9  # Tolerance when comparing fractional days
PHASE_1 = "1.1."          # completed work packages (M1 met on Oct 8)

# One WBS row: code, name, duration, predecessors, baseline dates, gate day
Node = namedtuple("Node", "code name days preds start finish gate")
# One setup: key, label, distribution, gates held, prefix of fixed packages
Scenario = namedtuple("Scenario", "key label draw gates fixed")


# ---- Calendar ----------------------------------------------------------------

def working_days_through(date):  # Count working days from the start through a date
    """Number of working days from the project start through the given date."""
    # Whole weeks and leftover days since the start, inclusive
    weeks, extra = divmod((date - PROJECT_START).days + 1, 7)
    # Five working days per week, and at most 5 of the leftover days
    return weeks * 5 + min(extra, 5)


def to_date(day):  # Convert a working day number to a calendar date
    """Calendar date of a working day (1 = Sep 14). A part day counts as that day."""
    index = max(math.ceil(day - EPS), 1) - 1  # Zero-based working day, rounding part days up
    # Add two weekend days for every five working days
    return PROJECT_START + dt.timedelta(days=index // 5 * 7 + index % 5)


# ---- Network -------------------------------------------------------------------

def load(path=HERE / "wbs.csv"):  # Read the network in dependency order
    """Nodes in an order where every predecessor comes before its successors."""
    rows = {}  # Code to Node
    with open(path, encoding="utf-8", newline="") as f:  # Read the WBS table
        for r in csv.DictReader(f):  # Each row
            is_gate = r["code"].startswith("M")  # Milestones are coded M1 to M6
            finish = dt.date.fromisoformat(r["baseline_finish"])  # Baseline finish date
            rows[r["code"]] = Node(  # Build the node
                # Code, name, duration in days and predecessor codes
                r["code"], r["name"], float(r["duration_days"]), r["predecessors"].split(),
                dt.date.fromisoformat(r["baseline_start"]), finish,  # Baseline start and finish
                # A gate keeps its baseline working day
                working_days_through(finish) if is_gate else None)
    ordered, done = [], set()  # Dependency order, and the codes placed so far
    while len(ordered) < len(rows):  # Until every node is placed
        # Nodes whose predecessors are all placed
        ready = [n for n in rows.values() if n.code not in done and done.issuperset(n.preds)]
        if not ready:  # Nothing can be placed
            # So the network is broken
            raise ValueError("The network has a loop or an unknown predecessor.")
        ordered += ready  # Place them
        done.update(n.code for n in ready)  # Mark them as placed
    return ordered  # Predecessors always come first


def forward(nodes, durations, gates=frozenset()):  # Forward pass of the critical path method
    """Finish time of every node, and what its start waited for: the predecessor
    that finished last, or None for the project start or a gate date."""
    finish, driver = {}, {}  # Finish day, and what each start waited for
    for n in nodes:  # In order, so the predecessors are already done
        # The predecessor that finishes last
        last = max(n.preds, key=finish.__getitem__, default=None)
        start = finish[last] if last else 0.0  # Start when it finishes, or at day 0
        if n.code in gates and n.gate >= start:  # A held gate that is not late
            start, last = float(n.gate), None  # Waits for its own date instead
        finish[n.code] = start + durations[n.code]  # Finish = start + duration
        driver[n.code] = last  # Remember what it waited for
    return finish, driver  # Both maps


def work_finish(nodes, finish):  # The latest finish among the work packages
    """When the last work package is done (M6 itself may be held to its date)."""
    return max(finish[n.code] for n in nodes if n.gate is None)  # Milestones are left out


def check_baseline(nodes):  # Check the network against the baseline dates
    """The network must reproduce the baseline start and finish of every node."""
    # Forward pass with baseline durations and every gate held
    finish, _ = forward(nodes, {n.code: n.days for n in nodes}, gate_codes(nodes))
    for n in nodes:  # Compare each node
        start = to_date(finish[n.code] - n.days + 1)  # Calendar start date
        end = to_date(finish[n.code])  # Calendar finish date
        if n.gate is None:  # A work package
            matches = (start, end) == (n.start, n.finish)  # It must match both baseline dates
        else:  # A milestone
            matches = finish[n.code] == n.gate  # It must land on its gate day
        if not matches:  # A mismatch
            # Stop the script and show both date ranges
            raise SystemExit(f"{n.code}: network gives {start} to {end},"
                             # The baseline dates, for comparison
                             f" baseline is {n.start} to {n.finish}")


def gate_codes(nodes):  # Codes of every milestone
    return frozenset(n.code for n in nodes if n.gate is not None)  # Nodes that have a gate day


def slack(nodes):  # Critical path values for the network table
    """{code: (ES, EF, LS, LF, slack)} in working days, gates held, duration = baseline."""
    # Forward pass: early finish times
    finish, _ = forward(nodes, {n.code: n.days for n in nodes}, gate_codes(nodes))
    # The backward pass starts from day 60 for every node
    latest = {n.code: float(TARGET) for n in nodes}
    for n in reversed(nodes):  # Successors before predecessors
        for p in n.preds:  # Each predecessor
            # It must finish before this node's latest start
            latest[p] = min(latest[p], latest[n.code] - n.days)
    # ES, EF and LS for each node
    return {n.code: (finish[n.code] - n.days, finish[n.code], latest[n.code] - n.days,
                     # LF, and slack = LF - EF
                     latest[n.code], latest[n.code] - finish[n.code]) for n in nodes}


# ---- Duration estimates ----------------------------------------------------------

def beta_pert(rng):  # Random duration multiplier with a beta-PERT shape
    """Beta-PERT multiplier: same mean as the PERT formula (a + 4m + b) / 6."""
    spread = PESSIMISTIC - OPTIMISTIC  # Width of the range (0.7)
    alpha = 1 + 4 * (1 - OPTIMISTIC) / spread  # First beta shape parameter
    beta = 1 + 4 * (PESSIMISTIC - 1) / spread  # Second beta shape parameter
    # Scale the beta draw to the 0.8 to 1.5 range
    return OPTIMISTIC + spread * rng.betavariate(alpha, beta)


def triangular(rng):  # Alternative distribution, used in scenario B
    return rng.triangular(OPTIMISTIC, PESSIMISTIC, 1.0)  # Low 0.8, high 1.5, most likely 1.0


# ---- PERT ------------------------------------------------------------------------

def pert(nodes, gates):  # PERT calculation on the longest expected path
    """PERT on the longest expected path: te = (a + 4m + b) / 6, sigma = (b - a) / 6."""
    factor = (OPTIMISTIC + 4 + PESSIMISTIC) / 6  # Expected duration multiplier
    sigma = (PESSIMISTIC - OPTIMISTIC) / 6  # Standard deviation multiplier
    # Forward pass with expected durations
    finish, driver = forward(nodes, {n.code: n.days * factor for n in nodes}, gates)
    # The work package that finishes last
    code = max((n.code for n in nodes if n.gate is None), key=finish.__getitem__)
    end, path = finish[code], []  # Expected end day, and the path to build
    while code:  # Walk back along what each start waited for
        path.append(code)  # Add it to the path
        code = driver[code]  # Step to its driver
    days = {n.code: n.days for n in nodes}  # Most likely durations
    # Path sigma: square root of the summed variances
    deviation = math.sqrt(sum((days[c] * sigma) ** 2 for c in path))
    z = (TARGET - end) / deviation  # Z score of day 60
    normal = statistics.NormalDist()  # Standard normal distribution
    # Path in order, TE, sigma and Z
    return {"path": path[::-1], "te": end, "sigma": deviation, "z": z,
            # Chance of finishing by day 60, and the 80% day
            "on_time": normal.cdf(z), "p80": end + normal.inv_cdf(0.8) * deviation,
            # Chance if Saturday Dec 5 is also worked
            "saturday": normal.cdf((TARGET + 1 - end) / deviation)}


# ---- Simulation ------------------------------------------------------------------

def simulate(nodes, scenario, runs, seed):  # Run one Monte Carlo scenario
    rng = random.Random(seed)  # Seeded, so the results repeat
    gates = scenario.gates  # Gates held in this scenario
    work = [n for n in nodes if n.gate is None]  # Work packages only
    # End days, gates met, and times on the driving path
    ends, met, critical = [], Counter(), Counter()
    samples = {n.code: [] for n in work}  # Every drawn duration, for the correlations
    durations = {n.code: 0.0 for n in nodes}  # Durations for one run (milestones take 0 days)
    for _ in range(runs):  # Each run
        for n in work:  # Each work package
            # Completed work keeps its actual duration
            fixed = scenario.fixed and n.code.startswith(scenario.fixed)
            # Otherwise draw a random multiplier
            durations[n.code] = n.days if fixed else n.days * scenario.draw(rng)
            samples[n.code].append(durations[n.code])  # Keep the draw
        finish, driver = forward(nodes, durations, gates)  # Schedule this run
        for n in nodes:  # Each node
            # A milestone reached by its date
            if n.gate is not None and finish[n.code] <= n.gate + EPS:
                met[n.code] += 1  # Count it as met
        code = max((n.code for n in work), key=finish.__getitem__)  # The package that finished last
        ends.append(finish[code])  # The project's end day in this run
        while code:  # trace what the finish date waited for
            critical[code] += 1  # Count it as driving the end
            code = driver[code]  # Step to its driver
    # Everything the reports need
    return {"ends": ends, "met": met, "critical": critical, "samples": samples}


def percentile(sorted_values, share):  # Nearest-rank percentile of a sorted list
    # The value at rank ceil(share x n)
    return sorted_values[max(math.ceil(share * len(sorted_values)) - 1, 0)]


def describe(result):  # Summary statistics of the end days
    ends, n = sorted(result["ends"]), len(result["ends"])  # Sorted end days and the number of runs
    # Mean and standard deviation
    return {"mean": statistics.fmean(ends), "sd": statistics.stdev(ends),
            # Median and 80th percentile
            "p50": percentile(ends, 0.5), "p80": percentile(ends, 0.8),
            "p95": percentile(ends, 0.95),  # 95th percentile
            "on_time": sum(e <= TARGET + EPS for e in ends) / n,  # Share finishing by day 60
            # Share if Saturday is also worked
            "saturday": sum(e <= TARGET + 1 + EPS for e in ends) / n}


# ---- Output ----------------------------------------------------------------------

def write_csv(name, header, rows):  # Write one results table
    # Into the results folder
    with open(HERE / "results" / name, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")  # Same line endings on every OS
        writer.writerow(header)  # Column names
        writer.writerows(rows)  # Data rows


def short(date):  # Short date text
    return f"{date:%b} {date.day}"  # For example "Dec 4"


def histogram(panels, path):  # Draw the finish-date histograms as an SVG file
    """Two stacked histograms on one date axis, written as a static SVG."""
    # Colours: text, secondary text, grid, on time, late
    ink, muted, grid, on_time, late = "#191919", "#666666", "#e4e4e4", "#257de0", "#f47230"
    # Runs per whole finish day, for each panel
    counts = [Counter(math.ceil(e - EPS) for e in ends) for _, _, ends in panels]
    first = min(min(c) for c in counts)  # Earliest day in any panel
    last = max(max(c) for c in counts)  # Latest day in any panel
    left, width, band_height = 64, 1040, 250  # Layout sizes in pixels
    band = width / (last - first + 1)  # Width of one day
    # Highest share of runs on one day
    peak = max(max(c.values()) / len(p[2]) for c, p in zip(counts, panels))
    ceiling = math.ceil(peak * 10) / 10  # one scale, so the panels can be compared
    bar = min(24, band - 2)  # Bar width, leaving a gap
    # SVG root element with its size
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {left + width + 24} 666"'
           ' font-family="Segoe UI, Arial, sans-serif" role="img"'  # Font and accessibility role
           # Text read by screen readers
           ' aria-label="Histograms of simulated TRFD finish dates">',
           f'<rect width="{left + width + 24}" height="666" fill="#ffffff"/>',  # White background
           f'<text x="{left}" y="30" font-size="18" font-weight="600" fill="{ink}">'  # Chart title
           'Simulated date when the last work package finishes</text>',  # Title text
           # Blue legend square
           f'<rect x="{left}" y="42" width="12" height="12" rx="2" fill="{on_time}"/>'
           # Legend text for "on time"
           f'<text x="{left + 18}" y="53" font-size="13" fill="{muted}">By Fri Dec 4'
           ' (meets M6)</text>',  # End of that legend text
           # Orange legend square
           f'<rect x="{left + 170}" y="42" width="12" height="12" rx="2" fill="{late}"/>'
           # Legend text for "late"
           f'<text x="{left + 188}" y="53" font-size="13" fill="{muted}">After Dec 5'
           ' (misses M6)</text>']  # End of the header elements
    for index, (title, note, ends) in enumerate(panels):  # Each panel
        top, total = 78 + index * 290, len(ends)  # Panel top edge and its number of runs
        floor = top + band_height - 12  # Baseline of the bars
        scale = (band_height - 52) / ceiling  # Pixels per unit of share
        # Panel title element
        out.append(f'<text x="{left}" y="{top + 14}" font-size="14" font-weight="600"'
                   f' fill="{ink}">{title}</text>'  # Title colour and text
                   # Panel note element
                   f'<text x="{left + width}" y="{top + 14}" font-size="13" fill="{muted}"'
                   f' text-anchor="end">{note}</text>')  # Right-aligned note text
        for step in range(int(round(ceiling * 10)) + 1):  # One grid line per 10%
            y = floor - step / 10 * scale  # Its height on the chart
            # Grid line
            out.append(f'<line x1="{left}" x2="{left + width}" y1="{y:.1f}" y2="{y:.1f}"'
                       # Grid colour, then the percent label
                       f' stroke="{grid}"/><text x="{left - 8}" y="{y + 4:.1f}" font-size="12"'
                       # Label text, right-aligned
                       f' fill="{muted}" text-anchor="end">{step * 10}%</text>')
        for day in range(first, last + 1):  # Each finish day
            middle = left + (day - first + 0.5) * band  # Centre of its band
            share = counts[index].get(day, 0) / total  # Share of runs ending that day
            height = share * scale  # Bar height in pixels
            if height > 0:  # Some runs end that day
                r = min(4, height)  # Corner radius
                x0, x1 = middle - bar / 2, middle + bar / 2  # Bar edges
                out.append(  # A bar with rounded top corners, as an SVG path
                    f'<path d="M{x0:.1f} {floor:.1f}V{floor - height + r:.1f}'  # Up the left edge
                    # Round the top-left corner
                    f'Q{x0:.1f} {floor - height:.1f} {x0 + r:.1f} {floor - height:.1f}'
                    # Across the top, then round the top-right corner
                    f'H{x1 - r:.1f}Q{x1:.1f} {floor - height:.1f} {x1:.1f}'
                    # Down the right edge and close the shape
                    f' {floor - height + r:.1f}V{floor:.1f}Z"'
                    # Blue up to day 60, orange after
                    f' fill="{on_time if day <= TARGET else late}"/>')
            if share >= 0.005:  # At least 0.5% of runs
                # Percentage above the bar
                out.append(f'<text x="{middle:.1f}" y="{floor - height - 6:.1f}" font-size="11"'
                           f' fill="{ink}" text-anchor="middle">{share:.0%}</text>')  # Centred text
            # Date label under the band
            out.append(f'<text x="{middle:.1f}" y="{floor + 18:.1f}" font-size="11"'
                       # Centred date
                       f' fill="{muted}" text-anchor="middle">{short(to_date(day))}</text>')
    # Footnote
    out.append(f'<text x="{left}" y="650" font-size="12" fill="{muted}">Share of runs per finish'
               # Footnote text
               ' date, Monday to Friday calendar. Dates with under 0.5% of runs are not'
               ' labelled.</text></svg>')  # End of the footnote and of the SVG
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")  # Save the SVG


def network_page(nodes, times, path):  # Write NETWORK.md with the diagram and the CPM table
    """NETWORK.md: activity-on-node diagram (Mermaid) and the CPM table."""
    def label(text):  # Activity name for a Mermaid box
        # Drop any bracketed note and swap double quotes for single
        return text.split(" (")[0].replace('"', "'")

    def number(value):  # Compact number text
        return f"{value:g}"  # 5.0 becomes "5"

    def key(code):  # Mermaid node name
        # Milestones keep their code; work packages become W1_2_3
        return code if code.startswith("M") else "W" + code.replace(".", "_")

    critical = {n.code for n in nodes if times[n.code][4] < EPS}  # Zero-slack nodes are critical
    lines = ["# Project network diagram", "",  # Page title and introduction
             # Introduction, line 1
             "Activity-on-node network of the WBS (WBS 1.2.4), generated by `monte_carlo.py`",
             # Introduction, line 2
             "from `wbs.csv`. Each box shows the WBS code, name, duration in working days (d) and",
             # Introduction, line 3
             "total slack (SL). Hexagons are the milestone gates, held to their baseline dates.",
             # Introduction, line 4
             "Orange boxes have zero slack: they are the critical path.", "",
             "```mermaid", "flowchart LR"]  # Start the Mermaid diagram, drawn left to right
    for n in nodes:  # One box per node
        sl = number(times[n.code][4])  # Its slack
        if n.gate is None:  # A work package
            # Rectangle with the code and the name
            lines.append(f'    {key(n.code)}["{n.code} {label(n.name)}<br/>'
                         f'{n.days:g} d, SL {sl}"]')  # Then its duration and slack
        else:  # A milestone
            # Hexagon with its date and slack
            lines.append(f'    {n.code}{{{{"{n.code}: {short(n.finish)}<br/>SL {sl}"}}}}')
    for n in nodes:  # One arrow per dependency
        for p in n.preds:  # Each predecessor
            hot = p in critical and n.code in critical  # Both ends are critical
            # Thick arrow only along the critical chain
            arrow = "==>" if hot and abs(times[p][1] - times[n.code][0]) < EPS else "-->"
            lines.append(f"    {key(p)} {arrow} {key(n.code)}")  # The arrow line
    # Orange style for critical boxes
    lines += ["    classDef critical fill:#fde3d3,stroke:#c2410c,stroke-width:2px,color:#191919",
              # Apply it to every critical node
              "    class " + ",".join(key(n.code) for n in nodes if n.code in critical)
              + " critical", "```", "",  # End of the class list, and of the diagram
              # Link to the PNG version
              "A PNG copy for reports is in [network.png](../diagrams/network.png).", "",
              "## Forward and backward pass", "",  # Section heading
              # Explanation of the table, line 1
              "Days are working days from Sep 14, 2026 (Monday to Friday). ES and LS are the",
              # Explanation, line 2
              "number of working days completed before the activity starts; EF and LF are the",
              # Explanation, line 3
              "working day on which it ends. Slack is measured against day 60 (Fri Dec 4), the",
              # Explanation, line 4
              "last working day before M6, so it shows how far an activity can slip without",
              # Explanation, line 5
              "moving the end of the project. It can still miss the milestone in between: 1.1.6",
              "has 7 days of slack, but only 2 before M1.", "",  # Explanation, line 6
              # Table header
              "| Code | Activity | Dur | ES | EF | LS | LF | SL | Early start | Early finish |"
              " Predecessors |",  # Last header cell
              # Column alignment row
              "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- | :--- |"]
    # Rows in time order
    for n in sorted(nodes, key=lambda n: (times[n.code][1] if n.gate else times[n.code][0],
                                          # Work before a milestone on the same day
                                          n.gate is not None)):
        es, ef, ls, lf, sl = (number(v) for v in times[n.code])  # The five CPM values as text
        bold = "**" if n.code in critical else ""  # Bold the critical rows
        # Early start date
        start = short(n.finish) if n.gate else short(to_date(times[n.code][0] + 1))
        end = short(n.finish) if n.gate else short(to_date(times[n.code][1]))  # Early finish date
        # One table row
        lines.append(f"| {bold}{n.code}{bold} | {n.name} | {n.days:g} | {es} | {ef} | {ls} | {lf}"
                     # Slack, dates and predecessors
                     f" | {bold}{sl}{bold} | {start} | {end} | {', '.join(n.preds)} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")  # Save NETWORK.md


def main(argv=None):  # Command-line entry point
    # Command-line parser
    parser = argparse.ArgumentParser(description="TRFD schedule risk simulation (WBS 1.2.8)")
    parser.add_argument("--runs", type=int, default=20000)  # Number of simulated runs
    parser.add_argument("--seed", type=int, default=4105)  # Random seed, so the results repeat
    args = parser.parse_args(argv)  # Read the options

    nodes = load()  # Read the network
    check_baseline(nodes)  # Stop if it does not match the baseline
    all_gates = gate_codes(nodes)  # Every milestone
    # Confirmation line
    print(f"{sum(n.gate is None for n in nodes)} work packages and {len(all_gates)} milestones"
          # Run count and seed
          f" reproduce the baseline dates. {args.runs} runs, seed {args.seed}.")

    none = frozenset()  # No gates held
    scenarios = [  # The six scenarios compared
        # The main result
        Scenario("A", "Gates held, beta-PERT (main result)", beta_pert, all_gates, ""),
        # Triangular instead of beta-PERT
        Scenario("B", "Gates held, triangular distribution", triangular, all_gates, ""),
        # Phase 1 work keeps its actual length
        Scenario("C", "Gates held, Phase 1 fixed (already complete)", beta_pert, all_gates,
                 PHASE_1),  # Prefix of the fixed work packages
        # Release the M4 and M5 gates
        Scenario("D", "M4 and M5 gates released", beta_pert, all_gates - {"M4", "M5"}, ""),
        # Also release M3
        Scenario("E", "M3, M4 and M5 gates released", beta_pert, frozenset({"M1", "M2", "M6"}),
                 ""),  # Nothing fixed
        # No gates at all
        Scenario("F", "All gates released (work starts when inputs are ready)", beta_pert,
                 none, ""),  # No gates and nothing fixed
    ]  # End of the scenarios
    # Run every scenario
    results = {s.key: simulate(nodes, s, args.runs, args.seed) for s in scenarios}
    stats = {k: describe(r) for k, r in results.items()}  # Summarize each one
    # PERT for the two extremes
    perts = {"Gates held": pert(nodes, all_gates), "All gates released": pert(nodes, none)}

    (HERE / "results").mkdir(exist_ok=True)  # Make sure the results folder exists
    rows = []  # Rows for scenarios.csv
    print("\nMonte Carlo: finish date of the last work package")  # Section title
    for s in scenarios:  # Each scenario
        d = stats[s.key]  # Its statistics
        # Key, label, mean, deviation and P50
        rows.append([s.key, s.label, f"{d['mean']:.2f}", f"{d['sd']:.2f}", to_date(d["p50"]),
                     # P80, P95 and the on-time share
                     to_date(d["p80"]), to_date(d["p95"]), f"{d['on_time']:.4f}",
                     f"{d['saturday']:.4f}"])  # Share if Saturday is worked
        # Console summary line
        print(f"  {s.key} {s.label:<58} by Dec 5 {d['on_time']:6.1%} (Sat worked"
              f" {d['saturday']:6.1%})  P50 {short(to_date(d['p50']))}"  # Saturday share and P50
              # P80 and P95 dates
              f"  P80 {short(to_date(d['p80']))}  P95 {short(to_date(d['p95']))}")
    # Save the scenario table
    write_csv("scenarios.csv", ["scenario", "description", "mean_day", "sd_days", "p50_date",
                                "p80_date", "p95_date", "prob_by_dec_5",  # More column names
                                # Last column name, then the rows
                                "prob_if_sat_dec_5_is_worked"], rows)

    rows = []  # Rows for pert.csv
    print("\nPERT (longest expected path)")  # Section title
    for label, p in perts.items():  # Each PERT case
        # Case, path, TE, sigma and target
        rows.append([label, " > ".join(p["path"]), f"{p['te']:.2f}", f"{p['sigma']:.3f}", TARGET,
                     # Z and the two probabilities
                     f"{p['z']:.2f}", f"{p['on_time']:.4f}", f"{p['saturday']:.4f}",
                     to_date(p["p80"])])  # The 80% date
        # Console summary
        print(f"  {label}: TE {p['te']:.2f}, sigma {p['sigma']:.3f}, Z {p['z']:.2f},"
              # The two probabilities
              f" by Dec 5 {p['on_time']:.1%} (Sat worked {p['saturday']:.1%}),"
              # P80 date and the path
              f" P80 {short(to_date(p['p80']))}\n    {' > '.join(p['path'])}")
    # Save the PERT table
    write_csv("pert.csv", ["case", "path", "expected_day_TE", "sigma_TE", "target_day_TS", "Z",
                           # More columns, then the rows
                           "prob_by_dec_5", "prob_if_sat_dec_5_is_worked", "p80_date"], rows)

    main_run, released = results["A"], results["F"]  # The two scenarios compared per milestone
    # Save the milestone table
    write_csv("milestones.csv", ["milestone", "name", "baseline_date", "prob_met_gates_held",
                                 "prob_met_gates_released"],  # Last column name
              # Each milestone and its chance when gates are held
              [[n.code, n.name, n.finish, f"{main_run['met'][n.code] / args.runs:.4f}",
                # Its chance when gates are released
                f"{released['met'][n.code] / args.runs:.4f}"] for n in nodes if n.gate])

    times = slack(nodes)  # CPM values for every node
    rows = []  # Rows for activities.csv
    for n in nodes:  # Each node
        if n.gate is None:  # Work packages only
            # Spearman rank correlation of its duration
            rank = statistics.correlation(main_run["samples"][n.code], main_run["ends"],
                                          method="ranked")  # Correlate with the project end
            # Code, name, most likely and optimistic days
            rows.append([n.code, n.name, n.days, f"{n.days * OPTIMISTIC:.2f}",
                         f"{n.days * PESSIMISTIC:.2f}",  # Pessimistic days
                         f"{n.days * (OPTIMISTIC + 4 + PESSIMISTIC) / 6:.2f}",  # PERT expected days
                         # PERT standard deviation
                         f"{n.days * (PESSIMISTIC - OPTIMISTIC) / 6:.3f}",
                         # Baseline slack and criticality index
                         f"{times[n.code][4]:g}", f"{main_run['critical'][n.code] / args.runs:.4f}",
                         f"{rank:.3f}"])  # Rank correlation
    rows.sort(key=lambda r: (-float(r[8]), r[0]))  # Most critical first, then by code
    # Save the activity table
    write_csv("activities.csv", ["code", "name", "most_likely_days", "optimistic_days",
                                 # More column names
                                 "pessimistic_days", "te_days", "sigma_days", "baseline_slack",
                                 # Last columns, then the rows
                                 "criticality_index", "rank_correlation_with_finish"], rows)
    print("\nCriticality index (gates held), top 12")  # Section title
    for r in rows[:12]:  # The 12 most critical packages
        # Code, criticality, correlation, slack and name
        print(f"  {r[0]:<7} {float(r[8]):6.1%}  r={r[9]:>6}  slack {r[7]:>2}  {r[1]}")

    a, f = stats["A"], stats["F"]  # Statistics for the two panels
    histogram([  # Draw the two histograms
        ("Gates held to their baseline dates",  # Top panel title
         f"By Dec 5: {a['on_time']:.0%} of runs. 80% of runs finish by"  # Its note
         f" {short(to_date(a['p80']))}.", main_run["ends"]),  # The P80 date, then the panel's data
        ("Gates released: work starts as soon as its inputs are ready",  # Bottom panel title
         f"By Dec 5: {f['on_time']:.1%} of runs. 80% of runs finish by"  # Its note
         f" {short(to_date(f['p80']))}.", released["ends"]),  # The P80 date, then the panel's data
    ], HERE / "results" / "histogram.svg")  # Output file
    network_page(nodes, times, HERE / "NETWORK.md")  # Write the network diagram page


if __name__ == "__main__":  # Run as a script
    main()  # Parse the options and run everything
