"""Writes every number of the README, the docs and the front page from committed results.

A block between <!-- numbers:NAME --> and <!-- /numbers --> is replaced by what the results say.

python -m tools.render_docs [--check]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.scope import IN_SCOPE
from tools import lines

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    "README.md",
    "docs/LIMITS.md",
    "docs/METHOD.md",
    "docs/PRODUCTION.md",
    "docs/ARCHITECTURE.md",
    "docs/LINES.md",
)
BLOCK = re.compile(r"(<!-- numbers:([a-z_0-9]+) -->\n).*?(<!-- /numbers -->)", re.S)
Data = dict[str, Any]


def newest(folder: str, prefix: str) -> Data | None:
    """Return the newest committed result with a prefix."""
    paths = sorted((ROOT / folder).glob(f"{prefix}-*.json"))
    return json.loads(paths[-1].read_text(encoding="utf-8")) if paths else None


def scan_summary() -> tuple[str, Data]:
    """Return (folder, summary) of the newest committed scan."""
    path = sorted((ROOT / "scan" / "results").iterdir())[-1]
    return path.name, json.loads((path / "summary.json").read_text(encoding="utf-8"))


def table(heads: list[str], rows: list[list[Any]]) -> str:
    """Return a Markdown table; heads that start with # are number columns."""
    line = "|" + "|".join("---:" if h.startswith("#") else "---" for h in heads) + "|"
    out = ["| " + " | ".join(h.lstrip("#") for h in heads) + " |", line]
    for row in rows:
        cells = [f"{c:,}" if isinstance(c, int) else str(c) for c in row]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def national() -> tuple[Data, Data]:
    """Return (the Netherlands entry, its tools)."""
    data = newest("eval/results", "compare-national")
    entry = (data or {"results": [{"tools": {}}]})["results"][0]
    return entry, entry["tools"]


def headline() -> str:
    """The Netherlands before and after, led by trips lost and citations."""
    entry, tools = national()
    ours = tools["gtfsrepair"]
    cited, total = (f"{int(n):,}" for n in ours["cited"].split(" of "))
    return (
        f"Netherlands national feed: {ours['trips_lost']} of {ours['trips_before']:,} trips lost. "
        f"{cited} of {total} changes cited. Certificate {ours['certificate']}. "
        f"Errors {entry['errors_before']:,} to {ours['errors_left']:,}; "
        f"{ours['agency_decisions']:,} places are left to the agency."
    )


SHOWN = {
    "gtfs-guru --fix": "other tool A, safe fixes",
    "gtfs-guru --fix-unsafe": "other tool A, all fixes",
    "gtfs-guru --thorough --fix-unsafe": "other tool A, all fixes, thorough",
    "gtfstidy -e -D": "other tool B, drop errors",
}


def compare_rows(tools: Data) -> list[list[Any]]:
    """Return one row per tool: trips lost, cited, certificate, errors left, dollars."""
    rows = []
    for name, row in tools.items():
        none = row.get("errors_left") is None
        rows.append(
            [
                SHOWN.get(name, name),
                "no output" if none else row["trips_lost"],
                re.sub(r"\d+", lambda n: f"{int(n.group()):,}", row.get("cited", "none")),
                row.get("certificate", "none"),
                "no output" if none else row["errors_left"],
                f"{row.get('dollars', 0):.2f}",
            ]
        )
    return rows


HEADS = ["tool", "#trips lost", "#changes cited", "#certificate", "#errors left", "#dollars"]


def compare_national() -> str:
    """The Netherlands, every tool."""
    _, tools = national()
    return table(HEADS, compare_rows(tools))


def totals(prefix: str) -> list[list[Any]]:
    """Return one row per tool over all feeds of a comparison."""
    data = newest("eval/results", prefix)
    if data is None:
        return []
    sums: dict[str, list[int]] = {}
    feeds = len(data["results"])
    for entry in data["results"]:
        for name, row in entry["tools"].items():
            one = sums.setdefault(name, [0, 0, 0, 0, 0, 0, 0])
            none = row.get("errors_left") is None
            left = entry["errors_before"] if none else row["errors_left"]
            one[0] += left == 0
            one[6] += not none
            one[1] += 0 if none else row["trips_lost"]
            one[2] += left
            one[3] += row.get("certificate") == "verifies"
            cited = re.findall(r"\d+", row.get("cited", "") or "")
            one[4] += int(cited[0]) if len(cited) == 2 else 0
            one[5] += int(cited[1]) if len(cited) == 2 else 0
    return [
        [
            SHOWN.get(name, name),
            f"{s[6]} of {feeds}",
            f"{s[0]} of {feeds}",
            s[1],
            f"{s[4]:,} of {s[5]:,}" if s[5] else "none",
            s[3],
            s[2],
        ]
        for name, s in sums.items()
    ]


TOTALS = [
    "tool",
    "#wrote a feed",
    "#feeds at 0 errors",
    "#trips lost",
    "#changes cited",
    "#certificates that verify",
    "#errors left",
]


def compare_eval() -> str:
    """The 20 eval feeds, every tool."""
    return table(TOTALS, totals("compare-eval"))


def compare_heldout() -> str:
    """The held-out feeds, every tool."""
    return table(TOTALS, totals("compare-heldout"))


def stopped(count: int) -> str:
    """Say how many runs stopped."""
    return f"{count} run stopped" if count == 1 else f"{count} runs stopped"


def scan() -> str:
    """The scan line."""
    _, data = scan_summary()
    done = newest("eval/results", "repair")
    text = (
        f"{data['feeds_failing']:,} of {data['feeds_validated']:,} public feeds fail the official "
        f"validator v9.0.0 ({data['scanned_at'][:10]})."
    )
    if done:
        text += (
            f" {done['feeds_at_zero']:,} of the {data['feeds_failing']:,} were brought to 0 "
            f"errors: {done['in_scope_only_repaired']:,} of the {done['in_scope_only_feeds']:,} "
            "that fail "
            f"only on codes in scope. {stopped(len(done['stopped']))}. Trips lost: "
            f"{done['trips_lost']:,} of {done['trips']:,}. Certificates that verify: "
            f"{done['certificates_verify']:,} of {done['certificates']:,}."
        )
    return text


def codes() -> str:
    """The per-code table of the scan and the repair run."""
    _, data = scan_summary()
    done = newest("eval/results", "repair") or {"codes": {}}
    rows = []
    for code, entry in data["codes"].items():
        mine = done["codes"].get(code)
        rows.append(
            [
                f"`{code}`",
                entry["feeds"],
                entry["notices"],
                entry["trips_in_feeds"],
                f"{mine['feeds_cleared']:,} of {mine['feeds']:,}"
                if mine and code in IN_SCOPE
                else "not in scope",
            ]
        )
    heads = ["notice code", "#failing feeds", "#notices", "#trips in them", "#feeds cleared of it"]
    return table(heads, rows)


def reliability() -> str:
    """The reliability numbers of the repair run."""
    done = newest("eval/results", "repair")
    if done is None:
        return ""
    before, left = done["in_scope_notices_before"], done["in_scope_notices_after"]
    share = 100 * (before - left) / before
    scanned = scan_summary()[1]["feeds_failing"]
    stopped = "; ".join(
        f"{row['feed_id']}: {row['status']}, {row['in_scope_notices']:,} notices"
        for row in done["stopped"]
    )
    rows = [
        ["in-scope notices resolved", f"{before - left:,} of {before:,} ({share:.2f}%)"],
        ["failing feeds brought to 0 errors", f"{done['feeds_at_zero']} of {scanned}"],
        [
            "feeds with only in-scope codes brought to 0 errors",
            f"{done['in_scope_only_repaired']} of {done['in_scope_only_feeds']}",
        ],
        [
            "feeds with only shape_dist_traveled codes brought to 0 errors",
            f"{done['shape_only_repaired']} of {done['shape_only_feeds']}",
        ],
        ["runs that stopped", stopped or "none"],
        ["trips lost", f"{done['trips_lost']:,} of {done['trips']:,}"],
        ["changes cited", f"{done['changes_cited']:,} of {done['changes']:,}"],
        ["certificates that verify", f"{done['certificates_verify']} of {done['certificates']}"],
        [
            "feeds marked repaired whose certificate fails",
            str(done["repaired_with_bad_certificate"]),
        ],
        ["problems listed for the agency", f"{done['agency_decisions']:,}"],
    ]
    return table(["measure", "#result"], rows)


def choices() -> str:
    """The choice step against its baselines."""
    data = newest("eval/results", "choices")
    if data is None:
        return ""
    parts = []
    for name, variants in data["tables"][0].items():
        first = next(iter(variants.values()))
        rows = [
            [
                variant,
                f"{row['right']} of {row['value_labels']}",
                row["agency_decisions"],
                row["silent_wrong"],
                f"{row['removed_left_to_agency']} of {row['removed_labels']}",
                row["invalid_values"],
                row["claude_calls"],
                f"{row['dollars']:.3f}",
            ]
            for variant, row in variants.items()
        ]
        heads = [
            f"{name} ({first['cases']} cases)",
            "#right",
            "#left to the agency",
            "#wrong",
            "#removals left to the agency",
            "#values not in the feed",
            "#calls",
            "#dollars",
        ]
        parts.append(table(heads, rows))
    return "\n\n".join(parts)


def load() -> str:
    """The load run, with the fields of LiteLLM's load tests."""
    data = newest("bench/results", "load")
    if data is None:
        return ""
    if "max_concurrency" not in data:
        return f"The last load run ({data['at'][:10]}) predates the current load test."
    rows = [
        [
            row["users"],
            row["warmup_s"],
            row["run_length_s"],
            row["p50_s"],
            row["p95_s"],
            row["p99_s"],
            f"{100 * row['success_rate']:.1f}%",
            row["jobs_per_hour"],
            f"{row['peak_memory_mb']:,}",
            row["claude_calls"],
            row["dollars_per_feed"],
        ]
        for row in data["levels"]
    ]
    heads = [
        "#users",
        "#warmup s",
        "#run length s",
        "#p50 s",
        "#p95 s",
        "#p99 s",
        "#success rate",
        "#jobs per hour",
        "#peak MB",
        "#Claude calls",
        "#dollars per feed",
    ]
    link = f", [run]({data['run']})" if data.get("run") else ""
    return (
        f"{data['host']}, {data['machine']}, workers: {data['levels'][0]['workers']}, "
        f"{data['at'][:10]}, feeds: {data['feed']}{link}. Maximum concurrency with p99 inside "
        f"{data['time_limit_s']:.0f} s: {data['max_concurrency']} jobs at once.\n\n"
        + table(heads, rows)
    )


def slos() -> str:
    """Each SLO in the Kubernetes form, X from the committed load run."""
    data = newest("bench/results", "load")
    if data is None or "max_concurrency" not in data:
        return "Not set yet: the load run of the current code is not committed."
    rows = [
        [
            f"Job to verdict with {row['users']} at once",
            f"99th percentile per day <= {row['p99_s']} s (`p99_s_{row['users']}`)",
        ]
        for row in data["levels"]
        if not row["errors"] and row["p99_s"] <= data["time_limit_s"]
    ]
    rows.append(["Kubernetes, pod startup", "99th percentile per cluster-day <= 5 s"])
    rows.append(["Kubernetes, API call", "99th percentile per cluster-day <= 1 s"])
    return table(["SLO", "value"], rows)


def bench() -> str:
    """The bench over the eval feeds and the national feeds."""
    data = newest("bench/results", "bench")
    if data is None:
        return ""
    s = data["summary"]
    rows = [
        [
            entry["class"],
            entry["inputs"],
            entry["jobs_ended"],
            entry["first_output_p99_s"] or "",
            entry["total_mean_s"],
            entry["total_p99_s"],
            f"{entry['errors_before']:,} to {entry['errors_after']:,}",
        ]
        for entry in s["classes"]
    ]
    heads = [
        "zip size",
        "#inputs",
        "#jobs that ended with a verdict",
        "#first output p99 s",
        "#total mean s",
        "#total p99 s",
        "#errors",
    ]
    each = [
        [
            row["feed_id"],
            row["zip_mb"],
            row.get("total_s", ""),
            " to ".join(f"{n:,}" for n in row.get("errors", [])) or row.get("why", ""),
        ]
        for row in data["rows"]
    ]
    return (
        f"{data['host']}, {data['at'][:10]}.\n\n"
        + table(heads, rows)
        + f"\n\nPeak memory {s['peak_memory_mb']:,} MB, ${s['dollars']:.4f} in all.\n\n"
        + table(["feed", "#zip MB", "#total s", "#errors"], each)
    )


def image() -> str:
    """The server image on the planned shape."""
    data = newest("bench/results", "image")
    if data is None:
        return ""
    rows = [
        [row["runtime"], row["app_memory_mb"], row["verdict_s"], row["verify_s"]]
        for row in data["rows"]
    ]
    heads = ["runtime", "#idle app MB", "#Big Blue Bus to verdict s", "#verify s"]
    return f"{data['machine']}, [run]({data['run']}).\n\n" + table(heads, rows)


def tab() -> str:
    """One job in a browser tab on the published site."""
    data = newest("bench/results", "tab")
    if data is None:
        return ""
    rows = [
        [r["label"], r["job_page_s"], r["errors_before_s"], r["errors_after_s"], r["verified_s"]]
        for r in data["rows"]
    ]
    heads = [
        "in a browser tab, seconds after the click",
        "#job page",
        "#errors before",
        "#errors after",
        "#verified",
    ]
    return f"{data['host']}, {data['at'][:10]}.\n\n" + table(heads, rows)


def key_note() -> str:
    """Say when the committed runs made no Claude call."""
    data = newest("eval/results", "compare-eval")
    if data is None:
        return ""
    paid = sum(row["tools"]["gtfsrepair"].get("dollars", 0) for row in data["results"])
    done = newest("eval/results", "repair") or {}
    if done.get("dollars") is None:
        scan_note = (
            f"The catalog repair run of {done.get('date', '')} was made before the Claude key was "
            "set, so every choice in it was left to the agency and counts as an error left."
        )
    else:
        scan_note = f"Claude cost over the catalog repair run: ${done['dollars']:.2f}."
    return f"Claude cost over the 20 eval feeds: ${paid:.2f}. {scan_note}"


def videos() -> str:
    """The two takes, with their measured length."""
    demo, walk = newest("video", "demo"), newest("video", "walkthrough")
    parts = []
    if demo:
        parts.append(f"Demo, {demo['seconds']} s, one uncut take: [video/demo.mp4](video/demo.mp4)")
    if walk:
        parts.append(
            f"Walkthrough, {walk['seconds']} s, {walk['tasks']} tasks: "
            "[video/walkthrough.mp4](video/walkthrough.mp4)"
        )
    return ". ".join(parts) + "." if parts else ""


# Validator heap each workflow gives the Netherlands job (see the workflow files).
NATIONAL_HOSTS = {
    "compare": "GitHub runner, 16 GB, heap 12g (compare.yml)",
    "bench": "GitHub runner, 16 GB, heap 12g (bench.yml)",
    "record": "GitHub runner, 16 GB, heap 10g (record.yml)",
    "box": "container of 4 CPU and 8 GB, the box's own heap (image.yml)",
}
RECORD_RUN = "https://github.com/drexthealpha/gtfsrepair/actions/runs/46781088332"


def national_runs() -> str:
    """Every committed run of the Netherlands feed: time and errors left."""
    rows = []
    compare = newest("eval/results", "compare-national")
    if compare is not None:
        ours = compare["results"][0]["tools"]["gtfsrepair"]
        rows.append(["compare", compare["run"], ours["seconds"], ours["errors_left"]])
    bench_data = newest("bench/results", "bench")
    if bench_data is not None:
        for row in bench_data["rows"]:
            if row["feed_id"] == "mdb-1077" and row["ok"]:
                rows.append(["bench", bench_data["run"], row["total_s"], row["errors"][1]])
    recorded = json.loads(Path("web/recorded/netherlands/result.json").read_text(encoding="utf-8"))
    rows.append(["record", RECORD_RUN, recorded["seconds"], sum(recorded["errors_after"].values())])
    box = newest("bench/results", "boxnational")
    if box is not None:
        rows.append(["box", box["run"], box["seconds"], box["errors"][1] if box["errors"] else ""])
    body = [
        [
            f"[{NATIONAL_HOSTS[name]}]({run})",
            seconds,
            left,
        ]
        for name, run, seconds, left in rows
    ]
    note = (
        ""
        if box is not None
        else "\n\nThe Netherlands has not been measured with the box's own 3 GB heap yet."
    )
    return table(["run", "#seconds", "#errors left"], body) + note


def architecture() -> str:
    """Our counts beside the Kubernetes Components page, counted the same way."""
    text = Path("docs/ARCHITECTURE.md").read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text.split("<!-- numbers:architecture -->")[0], flags=re.S)
    words = len(re.findall(r"[A-Za-z0-9']+", prose))
    types = len(re.findall(r"^\| \w+(?: \(optional\))? \| .+? \| \[`", text, re.M))
    rows = [
        ["this page", words, types],
        [
            "[Kubernetes Components](https://kubernetes.io/docs/concepts/overview/components/), "
            "read 2026-12-02",
            300,
            7,
        ],
    ]
    return (
        table(["page", "#words outside diagrams", "#component types in the diagram"], rows)
        + "\n\nWords are counted as runs of letters and digits; the Kubernetes count includes its"
        " headings, figure caption and notice."
    )


BLOCKS = {
    "architecture": architecture,
    "slos": slos,
    "national_runs": national_runs,
    "videos": videos,
    "key_note": key_note,
    "image": image,
    "tab": tab,
    "headline": headline,
    "compare_national": compare_national,
    "compare_eval": compare_eval,
    "compare_heldout": compare_heldout,
    "scan": scan,
    "codes": codes,
    "reliability": reliability,
    "choices": choices,
    "lines": lines.page,
    "load": load,
    "bench": bench,
}


def fill(text: str) -> str:
    """Return a page with every block rendered."""

    def one(match: re.Match[str]) -> str:
        body = BLOCKS[match.group(2)]()
        return f"{match.group(1)}{body}\n{match.group(3)}"

    return BLOCK.sub(one, text)


def front() -> str:
    """Return web/results.json."""
    _, tools = national()
    _, data = scan_summary()
    done = newest("eval/results", "repair") or {"codes": {}}
    body = {
        "headline": {
            "text": headline(),
            "rows": [
                {
                    "name": row[0],
                    "trips_lost": row[1],
                    "cited": row[2],
                    "certificate": row[3],
                    "errors_left": row[4],
                    "dollars": row[5],
                }
                for row in compare_rows(tools)
            ],
            "job": {"id": "netherlands", "name": "Open the Netherlands job"},
        },
        "scan": {
            "text": scan(),
            "codes": [
                {
                    "code": code,
                    "feeds": one["feeds"],
                    "trips": one["trips_in_feeds"],
                    "repaired": f"{mine['feeds_cleared']:,} of {mine['feeds']:,}"
                    if (mine := done["codes"].get(code))
                    else "",
                }
                for code, one in data["codes"].items()
                if code in IN_SCOPE
            ],
        },
    }
    return json.dumps(body, indent=1) + "\n"


def main() -> int:
    """Render, or check that everything is rendered."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    wanted = {ROOT / "web" / "results.json": front()}
    for name in PAGES:
        path = ROOT / name
        if path.exists():
            wanted[path] = fill(path.read_text(encoding="utf-8"))
    stale = []
    for path, body in wanted.items():
        if path.exists() and path.read_text(encoding="utf-8") == body:
            continue
        stale.append(path.relative_to(ROOT).as_posix())
        if not check:
            path.write_text(body, encoding="utf-8", newline="\n")
    sys.stdout.write(("stale: " if check else "wrote: ") + (", ".join(stale) or "nothing") + "\n")
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
