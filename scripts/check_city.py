"""Check the texts the model wrote for the capitals, one by one, then assemble data/city_comments/<edition>.json.

Each text is checked against the single fact of its capital and day (scripts/facts_city.py), with the rules of
check.py (check_text): every number is in the fact, no forbidden word, agreement formulas only with a class the fact
has, model names only when the fact has them; and no place name at all, since the fact holds none (the page is the
capital's own). Maximum 200 characters.
Unlike the national comment, a failure drops only that text: the page of that capital then shows that day without a
text. A whole area is dropped only when its file is missing or unreadable. Intense days carry no text: the site shows
the fixed text of config/soglie.json.

A text refused or missing gets one second run of the model (scripts/retry.py), on those texts only; what is refused
twice stays out. Every refused text is stored in "rejected_texts" with its reasons.

Output: status "ok" when at least one text was accepted, otherwise "rejected". The counts and the token use of each
run (scripts/usage.py) are stored with the texts: they are what the trial of 15 Dec 2026 is meant to measure.
Usage: python scripts/check_city.py --work _work/city [--model NAME] [--write]   (exit code always 0)
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import check

ROOT = Path(__file__).resolve().parents[1]
MAXLEN = 200
MAX_ERRORS = 200  # stored errors: enough to see what goes wrong without filling the repository


def as_check_fact(f):
    """The compact fact in the form check.check_text reads (classes under "classe", model names as keys)."""
    models = {m for k, v in f.items() if k.endswith("_per_modello") or k.endswith("_per_modello_mm") for m in v}
    return {**f, "accordo": {v: {"classe": c} for v, c in f.get("accordo", {}).items()},
            "classe": f.get("meno_concorde", {}).get("classe"), "per_modello": {m: None for m in models}}


def city_ctx(facts):
    lex = check.load("config/lessico.json")
    punti = check.load("config/punti.json")["points"]
    area_names = [a["name"] for a in check.load("config/aree.json")["areas"]]
    regions = sorted({p["region"] for p in punti})
    # every capital, region and area is a known name; none is in a fact, so none may appear in a text
    return {"lex": lex, "known": [p["name"] for p in punti] + regions + area_names + ["Italia"] + check.MODEL_NAMES}


def check_one(f, t, ctx):
    """(text or None, errors or None): errors None = the model gave no text."""
    if not isinstance(t, str) or not t.strip():
        return None, None
    t, errs = t.strip(), []
    if len(t) > MAXLEN:
        errs.append(f"{f['id']}: oltre {MAXLEN} caratteri")
    check.check_text(t, [f["id"]], {**ctx, "by_id": {f["id"]: as_check_fact(f)}}, f["id"], errs)
    return t, errs


def check_area(facts, area, draft, ctx, retry=None):
    """({city: [{"testo", "fixed"}]}, errors, counts, rejected texts, ids still without a text) for one area.
    draft None = nothing usable from the model. retry: {fact id: text} of the second run, used only where the first
    text was refused or missing. errors: those of the texts that stay out."""
    errors, out, rejected, open_ids = [], {}, [], []
    n = {"ok": 0, "rejected": 0, "fixed": 0, "missing": 0}
    texts = (draft or {}).get("cities") if isinstance(draft, dict) else None
    if draft is not None and (not isinstance(draft, dict) or draft.get("edition") != facts["edition"] or not isinstance(texts, dict)):
        errors.append(f"{area['area']}: edition diversa o forma non valida")
        texts = None
    for c in area["cities"]:
        row = texts.get(c["id"]) if isinstance(texts, dict) else None
        days = []
        for k, f in enumerate(c["days"]):
            if f.get("intense"):
                n["fixed"] += 1
                days.append({"testo": None, "fixed": True})
                continue
            good, last = None, None
            for attempt, t in ((1, row[k] if isinstance(row, list) and k < len(row) else None), (2, (retry or {}).get(f["id"]))):
                t, errs = check_one(f, t, ctx)
                if errs is None:
                    continue
                if not errs:
                    good = t
                    n["retried_ok"] = n.get("retried_ok", 0) + (attempt == 2)
                    break
                last = errs
                rejected.append({"id": f["id"], "attempt": attempt, "testo": t[:300], "errors": [e.split(": ", 1)[1] for e in errs]})
            if good is None:
                n["missing" if last is None else "rejected"] += 1
                errors.extend(last or [])
                open_ids.append(f["id"])
            else:
                n["ok"] += 1
            days.append({"testo": good, "fixed": False})
        out[c["id"]] = days
    return out, errors, n, rejected, open_ids


def build(facts, drafts, model, usage=None, retry=None):
    ctx = city_ctx(facts)
    retry = retry.get("testi") if isinstance(retry, dict) else None
    retry = retry if isinstance(retry, dict) else None
    cities, errors, rejected, open_ids = {}, [], [], []
    counts = {"ok": 0, "rejected": 0, "fixed": 0, "missing": 0}
    retried_ok, by_area = 0, {}
    for aid, area in facts["areas"].items():
        d, reason = drafts.get(aid), None
        if isinstance(d, str):  # a reason instead of a draft
            d, reason = None, f"{aid}: {d}"
        out, errs, n, rej, left = check_area(facts, area, d, ctx, retry)
        retried_ok += n.pop("retried_ok", 0)
        if reason and left:  # not when the second run has written every text of the area
            errors.append(reason)
        cities.update(out); errors.extend(errs); by_area[aid] = n; rejected.extend(rej); open_ids.extend(left)
        for k in counts:
            counts[k] += n[k]
    return {"schema_version": 1, "edition": facts["edition"], "status": "ok" if counts["ok"] else "rejected",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": model,
            "lexicon_version": facts["lexicon_version"], "thresholds_version": facts["thresholds_version"],
            "facts_sha256": hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "prompt_sha256": hashlib.sha256((ROOT / "prompts/comment-city.md").read_bytes()).hexdigest(),
            "days": [d["day"] for d in facts["days"]], "counts": {"texts": sum(counts.values()), **counts, "retried_ok": retried_ok},
            "counts_by_area": by_area, "usage": usage or [], "errors_total": len(errors), "errors": errors[:MAX_ERRORS],
            "rejected_texts": rejected[:MAX_ERRORS], "cities": cities}, open_ids


def read_drafts(w, facts):
    drafts = {}
    for aid in facts["areas"]:
        try:
            drafts[aid] = json.loads((w / f"comment-{aid}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            drafts[aid] = "il modello non ha scritto il file"
        except json.JSONDecodeError as e:
            drafts[aid] = f"JSON non valido: {e}"
    return drafts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="_work/city")
    ap.add_argument("--model", default=None)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    w = Path(a.work)
    facts = json.loads((w / "facts.json").read_text(encoding="utf-8"))
    usage = [check.read_json(w / f"usage-{aid}.json") or {"label": aid, "available": False} for aid in facts["areas"]]
    second = check.read_json(w / "usage-retry.json")
    if second:
        usage.append(second)
    out, _ = build(facts, read_drafts(w, facts), a.model, usage, check.read_json(w / "retry.json"))
    if a.write:
        p = ROOT / "data/city_comments" / f"{facts['edition']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    c = out["counts"]
    tok = {k: sum(u.get(k, 0) for u in usage) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")}
    print(f"{facts['edition']}: {out['status']} - {c['ok']} ok, {c['rejected']} scartati, {c['missing']} mancanti, {c['fixed']} con testo fisso su {c['texts']}; {c['retried_ok']} recuperati dal secondo giro")
    print("tokens: " + ", ".join(f"{k}={v}" for k, v in tok.items()))
    for e in out["errors"][:40]:
        print("  " + e)


if __name__ == "__main__":
    main()
