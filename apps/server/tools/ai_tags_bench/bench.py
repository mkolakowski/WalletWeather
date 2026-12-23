"""Benchmark: how well does a language model tag bank transactions? (#417)

Asks a model for each made-up row in rows.json which of the household's tags
fit, given only the row's description and amount (the plan's decision 8), and
scores the answers against the row's own tags. Standard library only, so it
runs in a stock python image next to the model's container.

    python3 bench.py --base-url http://ollama:11434/v1 --model qwen3:4b \
        --out results/arm64-qwen3-4b.json

--api anthropic talks to Anthropic's Messages API instead (base URL
https://api.anthropic.com/v1); a key, when needed, comes from AI_API_KEY in
the environment and never from a file in the repo.

Scores:
- main: the row's main tag is among the answer and no other main tag is.
- extra precision / recall: over the extra tags (Reimbursable, Vacation, Kids,
  Pets), counted across all rows.
- main found: the row's main tag is among the answer (others may be too):
  with review first, a wrong extra chip is only dismissed.
- exact: the answer is exactly the row's tags.
- bad replies: answers that weren't JSON or named a tag not in the list.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent

SYSTEMS = {
    # v1: the plan's first wording.
    "v1": (
        "You tag bank transactions for a personal finance app. "
        "Pick the tags that fit the transaction from the household's tag list, "
        "using only names from that list, exactly as written. Most transactions "
        "get one or two tags. Reply with JSON only, in the form "
        '{"tags": ["Name", ...]}, and nothing else.'
    ),
    # v2: fewer tags. v1's misses were mostly a second, wrong category added.
    "v2": (
        "You tag bank transactions for a personal finance app. "
        "Pick tags for the transaction from the household's tag list, using only "
        "names from that list, exactly as written. Usually exactly one tag fits: "
        "what the money was for. Add a second tag only when the description "
        "clearly shows it also applies (for example a trip, a pet, a child, or a "
        "work expense). Reply with JSON only, in the form "
        '{"tags": ["Name", ...]}, and nothing else.'
    ),
}


def prompt(row: dict, tags: list[str]) -> str:
    return (
        "Tags: " + ", ".join(tags) + "\n"
        f"Description: {row['description']}\n"
        f"Amount: {row['amount']:.2f} (negative is money out)"
    )


def post(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def ask(args, text: str) -> str:
    key = os.environ.get("AI_API_KEY", "")
    if args.api == "anthropic":
        body = {"model": args.model, "max_tokens": 100, "temperature": 0,
                "system": SYSTEMS[args.prompt], "messages": [{"role": "user", "content": text}]}
        out = post(args.base_url.rstrip("/") + "/messages", body,
                   {"x-api-key": key, "anthropic-version": "2023-06-01"}, args.timeout)
        return "".join(b.get("text", "") for b in out.get("content", []))
    body = {"model": args.model, "temperature": 0, "max_tokens": 100,
            "messages": [{"role": "system", "content": SYSTEMS[args.prompt]},
                         {"role": "user", "content": text}],
            "response_format": {"type": "json_object"}}
    if args.no_think:
        # Ollama's OpenAI-compatible API turns a thinking model's reasoning off this way.
        body["reasoning_effort"] = "none"
    headers = {"authorization": f"Bearer {key}"} if key else {}
    try:
        out = post(args.base_url.rstrip("/") + "/chat/completions", body, headers, args.timeout)
    except urllib.error.HTTPError as e:
        if e.code != 400 or "reasoning_effort" not in body:
            raise
        # A model that doesn't think refuses the setting: ask again without it, and from now on.
        args.no_think = False
        body.pop("reasoning_effort")
        out = post(args.base_url.rstrip("/") + "/chat/completions", body, headers, args.timeout)
    return out["choices"][0]["message"].get("content") or ""


def parse(reply: str, allowed: set[str]) -> tuple[set[str], bool]:
    """The tags named in a reply, and whether the reply was well formed."""
    s = reply.strip()
    if s.startswith("```"):
        s = s.strip("`").removeprefix("json").strip()
    start, end = s.find("{"), s.rfind("}")
    try:
        tags = json.loads(s[start:end + 1])["tags"]
        assert isinstance(tags, list)
    except Exception:
        return set(), False
    named = {t.strip() for t in tags if isinstance(t, str)}
    # Case slips are forgiven (the server will match names the same way); unknown names aren't.
    by_lower = {a.lower(): a for a in allowed}
    got = {by_lower[t.lower()] for t in named if t.lower() in by_lower}
    return got, len(got) == len(named)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base-url", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--api", choices=["openai", "anthropic"], default="openai")
    p.add_argument("--rows", default=str(HERE / "rows.json"))
    p.add_argument("--limit", type=int, default=0, help="only the first N rows (a quick try)")
    p.add_argument("--prompt", choices=sorted(SYSTEMS), default="v1", help="which instructions")
    p.add_argument("--no-think", action="store_true", help="turn a thinking model's reasoning off")
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--label", default="", help="where it ran, e.g. arm64 4 CPUs")
    p.add_argument("--out", required=True)
    args = p.parse_args()

    data = json.loads(Path(args.rows).read_text())
    main_tags, extra_tags = data["main_tags"], data["extra_tags"]
    tags = main_tags + extra_tags
    allowed = set(tags)
    rows = data["rows"][: args.limit or None]

    t0 = time.monotonic()
    ask(args, prompt(rows[0], tags))  # loads the model; not counted
    load_s = time.monotonic() - t0

    seconds, results = [], []
    main_ok = main_found = exact = bad = 0
    tp = fp = fn = 0
    for i, row in enumerate(rows, 1):
        t = time.monotonic()
        try:
            reply = ask(args, prompt(row, tags))
        except (urllib.error.URLError, TimeoutError, KeyError) as e:
            reply = f"(error: {e})"
        took = time.monotonic() - t
        seconds.append(took)
        got, ok = parse(reply, allowed)
        want = set(row["tags"])
        main_want = row["tags"][0]
        main_got = got & set(main_tags)
        is_main = main_got == {main_want}
        main_ok += is_main
        main_found += main_want in got
        exact += got == want
        bad += not ok
        ew, eg = want & set(extra_tags), got & set(extra_tags)
        tp += len(ew & eg); fp += len(eg - ew); fn += len(ew - eg)
        results.append({"id": row["id"], "want": sorted(want), "got": sorted(got),
                        "main": is_main, "reply": reply[:200], "seconds": round(took, 3)})
        print(f"{i:3}/{len(rows)} {'ok ' if is_main else 'MISS'} {took:5.1f}s  {row['description'][:40]:40} "
              f"{sorted(got)}", file=sys.stderr, flush=True)

    n = len(rows)
    q = statistics.quantiles(seconds, n=10) if n >= 10 else [max(seconds)] * 9
    summary = {
        "model": args.model, "api": args.api, "label": args.label, "rows": n,
        "prompt": args.prompt,
        "main_accuracy": round(main_ok / n, 3),
        "main_found": round(main_found / n, 3),
        "extra_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "extra_recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "exact": round(exact / n, 3),
        "bad_replies": bad,
        "seconds_median": round(statistics.median(seconds), 2),
        "seconds_p90": round(q[8], 2),
        "load_seconds": round(load_s, 1),
        "total_minutes": round(sum(seconds) / 60, 1),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": results}, indent=1) + "\n")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
