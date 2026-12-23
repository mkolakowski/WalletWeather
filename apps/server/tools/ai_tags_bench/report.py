"""The ai-tags benchmark's results as a Markdown table (#417).

    python3 report.py results/            # every <arch>.jsonl in the folder

One row per model, prompt and machine, from run.sh's <arch>.jsonl lines. The
"main found" score is worked out again from the per-row results, so runs made
before it existed still get one.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main_found(results: Path, summary: dict) -> float | None:
    arch = summary["label"].split(",")[0]
    slug = summary["model"].replace(":", "-").replace("/", "-")
    if summary.get("prompt", "v1") != "v1":
        slug += "-" + summary["prompt"]
    f = results / f"{arch}-{slug}.json"
    if not f.exists():
        return None
    rows = json.loads(f.read_text())["rows"]
    return round(sum(MAIN_OF[r["id"]] in r["got"] for r in rows) / len(rows), 3)


# Each row's main tag (rows.json lists it first), filled in by main().
MAIN_OF: dict[int, str] = {}


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.0f}%"


def main() -> int:
    results = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    data = json.loads((Path(__file__).resolve().parent / "rows.json").read_text())
    MAIN_OF.update({r["id"]: r["tags"][0] for r in data["rows"]})
    lines = []
    for jl in sorted(results.glob("*.jsonl")):
        for line in jl.read_text().splitlines():
            s = json.loads(line)
            s["main_found"] = s.get("main_found", main_found(results, s))
            lines.append(s)
    lines.sort(key=lambda s: (s.get("prompt", "v1"), s["label"], -s["main_accuracy"]))
    print("| Model | Prompt | Machine | Main tag right | Main tag among suggestions | Extra tags: precision / recall | Exactly right | Bad replies | Seconds a row (median / p90) | Peak memory | Licence |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for s in lines:
        lic = "MIT" if s["licence"].startswith("Microsoft") else s["licence"].replace(" License", "")
        print(f"| {s['model']} | {s.get('prompt', 'v1')} | {s['label']} | {pct(s['main_accuracy'])} | "
              f"{pct(s['main_found'])} | {pct(s['extra_precision'])} / {pct(s['extra_recall'])} | "
              f"{pct(s['exact'])} | {s['bad_replies']} | {s['seconds_median']} / {s['seconds_p90']} | "
              f"{s['peak_memory_gb']} GB | {lic} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
