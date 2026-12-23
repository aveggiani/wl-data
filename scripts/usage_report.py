"""Token use of the automatic comments, edition by edition, from what each run stored with its output.

Reads data/comments/<edition>.json (national comment, field "usage") and data/city_comments/<edition>.json (texts of
the capitals, one entry per macro-area in "usage"), both written by scripts/usage.py from the execution file of
claude-code-action. Editions written before 15 Dec 2026 have no usage and are skipped.
The cost is the list-price equivalent the tool declares: with the subscription token nothing is billed, it is use of
the subscription limits. Projection: mean per edition times two editions a day.
Usage: python scripts/usage_report.py [--since AAAAMMGG_HH] [--json]
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOK = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def total(entries):
    entries = [u for u in entries if u and u.get("available")]
    if not entries:
        return None
    return {**{k: sum(u.get(k, 0) for u in entries) for k in TOK},
            "cost_usd": round(sum(u.get("total_cost_usd", 0) for u in entries), 4),
            "seconds": round(sum(u.get("duration_ms", 0) for u in entries) / 1000)}


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rows(since=None):
    out = []
    for ed in sorted(p.stem for p in (ROOT / "data/editions").glob("*.json")):
        if since and ed < since:
            continue
        nat, city = load(ROOT / "data/comments" / f"{ed}.json"), load(ROOT / "data/city_comments" / f"{ed}.json")
        n, c = total([nat.get("usage"), nat.get("usage_retry")] if nat else []), total(city.get("usage", []) if city else [])
        if not n and not c:
            continue
        out.append({"edition": ed, "days": len(load(ROOT / "data/editions" / f"{ed}.json")["days"]),
                    "national": n, "national_status": nat["status"] if nat else None,
                    "city": c, "city_counts": city["counts"] if city else None})
    return out


def inp(u):
    return u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = rows(a.since)
    if a.json:
        print(json.dumps(r, indent=1))
        return
    if not r:
        print("nessuna edizione con il consumo registrato")
        return
    print("| Edizione | Giorni | Nazionale: esito | uscita | ingresso | USD eq. | Città: accettati/scartati/fisso | uscita | ingresso | USD eq. | Totale USD eq. |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    tot = []
    for x in r:
        n, c, k = x["national"], x["city"], x["city_counts"]
        cost = (n["cost_usd"] if n else 0) + (c["cost_usd"] if c else 0)
        tot.append((x, cost))
        print(f"| {x['edition']} | {x['days']} | {x['national_status'] or '-'} | " +
              (f"{n['output_tokens']:,} | {inp(n):,} | {n['cost_usd']:.2f}" if n else "- | - | -") + " | " +
              (f"{k['ok']}/{k['rejected'] + k['missing']}/{k['fixed']}" if k else "-") + " | " +
              (f"{c['output_tokens']:,} | {inp(c):,} | {c['cost_usd']:.2f}" if c else "- | - | -") + f" | {cost:.2f} |")
    both = [(x, cost) for x, cost in tot if x["national"] and x["city"]]
    if both:
        m = sum(c for _, c in both) / len(both)
        out = sum(x["national"]["output_tokens"] + x["city"]["output_tokens"] for x, _ in both) / len(both)
        print(f"\nMedia su {len(both)} edizioni con entrambi i commenti: {m:.2f} USD equivalenti e {out:,.0f} token in uscita per edizione;"
              f" a due edizioni al giorno circa {m * 2 * 30:.0f} USD equivalenti al mese.")
    rej = [x["edition"] for x in r if x["national_status"] == "rejected"]
    if rej:
        print(f"Commento nazionale scartato in {len(rej)} edizioni su {len(r)}: {', '.join(rej)}.")


if __name__ == "__main__":
    main()
