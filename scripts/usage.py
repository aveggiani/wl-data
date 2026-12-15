"""Token use of one run of claude-code-action, read from its execution file (the JSON log of the run).

The last entry of type "result" carries the totals of the run. Nothing here is a secret. When the file is missing or
has another shape the output says so instead of failing: measuring must never stop the pipeline.
Usage: python scripts/usage.py --exec <execution file> --out <usage json> [--label NAME]
"""
import argparse
import json
from pathlib import Path

TOKENS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def read(path):
    try:
        log = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"available": False}
    entries = log if isinstance(log, list) else [log]
    res = next((x for x in reversed(entries) if isinstance(x, dict) and x.get("type") == "result"), None)
    if not res:
        return {"available": False}
    u = res.get("usage") or {}
    out = {"available": True, **{k: int(u.get(k) or 0) for k in TOKENS}}
    for k in ("total_cost_usd", "duration_ms", "num_turns"):
        if isinstance(res.get(k), (int, float)):
            out[k] = res[k]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exec", dest="exec_file", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default=None)
    a = ap.parse_args()
    u = read(a.exec_file) if a.exec_file else {"available": False}
    if a.label:
        u = {"label": a.label, **u}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(u), encoding="utf-8")
    print(json.dumps(u))


if __name__ == "__main__":
    main()
