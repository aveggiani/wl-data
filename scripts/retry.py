"""Second and last run of the model, on the texts the check refused (decided on 23 Dec 2026).

Runs the check on what the first run wrote and, when something was refused, prepares the task of the second run:
<work>/retry.md (instructions, with the rules of the main prompt) and <work>/retry-facts.json (for each refused text:
the text, the reasons, the facts it may use). The model writes <work>/retry.json; check.py and check_city.py put its
texts in place of the refused ones only, and check everything again. Texts already accepted are never sent.
National comment only: when the first run left no usable file, or an error is about the whole comment, the second run
gets the original task again and writes comment.json from scratch.

Prints "retry=yes" or "retry=no" and the number of texts: the output goes to $GITHUB_OUTPUT, messages to stderr.
Usage: python scripts/retry.py national --work _work   |   python scripts/retry.py city --work _work/city
"""
import argparse
import json
import sys
from pathlib import Path

import check
import check_city

ROOT = Path(__file__).resolve().parents[1]
MAX_CITY = 250  # more refused texts than this (two areas lost) is a failure of the service, not of the wording

INTRO = """# Secondo giro: testi da riscrivere

Un programma ha scartato alcuni testi del commento automatico. Riscrivi **solo quelli**. Leggi `{out}/retry-facts.json`: è l'unico file da leggere. Non usare altre fonti né ciò che sai del tempo, del clima o dei luoghi.

Ogni elemento di `testi` ha:
- `id`: il testo da riscrivere;
- `testo`: quello scartato (null se mancava);
- `errori`: perché è stato scartato;
- {facts}

Correggi l'errore indicato. Se una frase è difficile da scrivere secondo le regole, toglila: un testo più breve e corretto va bene. Non riportare altri errori e non rispondere al programma.

Scrivi il risultato in `{out}/retry.json`, JSON valido, con tutti gli id ricevuti, e non fare altro:

```json
{shape}
```

"""


def rules(prompt, end):
    """The rules of the main prompt, so that they are written in one place only."""
    s = (ROOT / "prompts" / prompt).read_text(encoding="utf-8")
    return s[s.index("## Regole del testo"):s.index(end)].rstrip() + "\n"


def write(w, items, facts_line, shape, rule_text, extra=None):
    (w / "retry-facts.json").write_text(json.dumps({**(extra or {}), "testi": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (w / "retry.md").write_text(INTRO.format(out=w.as_posix(), facts=facts_line, shape=shape) + rule_text, encoding="utf-8")


def national(w):
    facts = json.loads((w / "facts.json").read_text(encoding="utf-8"))
    draft, errors = check.read_draft(w, facts)
    if not errors:
        return 0
    parts = check.part_errors(facts, errors) if draft else None
    if parts is None:  # nothing to keep: the same task again
        print("first run not usable, the whole comment is written again:\n  " + "\n  ".join(errors[:10]), file=sys.stderr)
        (w / "comment.json").unlink(missing_ok=True)
        (w / "retry.md").write_text((w / "task.md").read_text(encoding="utf-8"), encoding="utf-8")
        return 1
    items = []
    for (k, part), errs in parts.items():
        intense = {a["area"] for a in facts["days"][k]["areas"] if a["intense"]}
        prefix = {"sintesi": [f"D{k}.italia."], "incertezza": [f"D{k}.{a}." for a in ["italia", *check.AREAS] if a not in intense]}.get(part, [f"D{k}.{part}."])
        usable = [f for f in facts["facts"] if any(f["id"].startswith(p) for p in prefix) and (part != "incertezza" or f["id"].endswith(".U"))]
        item = {"id": f"D{k}.{part}", "parte": part, "max_caratteri": check.MAXLEN.get(part, check.MAXLEN["area"]),
                "testo": check.get_part(draft, k, part).get("testo"), "errori": errs, "fatti": usable}
        if part == "sintesi" and facts["days"][k]["intense_places"]:
            item["luoghi_da_non_nominare"] = facts["days"][k]["intense_places"]
        items.append(item)
    write(w, items, "`fatti`: i fatti che puoi citare per quel testo; `max_caratteri`: la lunghezza massima; `luoghi_da_non_nominare`, se c'è: capoluoghi vietati in quel testo.\n\n"
          "`parte` dice che testo è: `sintesi` (1-2 frasi sull'Italia), un'area (1-2 frasi, senza il nome dell'area all'inizio), `incertezza` (1 frase, con un solo fatto `U`: la variabile e la zona dove i modelli concordano meno).",
          '{"testi": {"<id>": {"testo": "...", "fatti": ["<id dei fatti da cui prendi numeri, luoghi e formule>"]}}}',
          rules("comment.md", "### Esempio"))
    return len(items)


def city(w):
    facts = json.loads((w / "facts.json").read_text(encoding="utf-8"))
    out, open_ids = check_city.build(facts, check_city.read_drafts(w, facts), None)
    if not open_ids:
        return 0
    if len(open_ids) > MAX_CITY:
        print(f"::warning::{len(open_ids)} city texts refused or missing: too many for a second run", file=sys.stderr)
        return 0
    refused = {r["id"]: r for r in out["rejected_texts"]}
    by_id = {f["id"]: f for a in facts["areas"].values() for c in a["cities"] for f in c["days"]}
    items = [{"id": i, "testo": refused.get(i, {}).get("testo"), "errori": refused.get(i, {}).get("errors", ["testo mancante"]), "fatto": by_id[i]} for i in open_ids]
    write(w, items, "`fatto`: l'unico fatto che puoi usare per quel testo (un capoluogo e un giorno). Ogni testo: 1 o 2 frasi, al massimo 200 caratteri.",
          '{"testi": {"<id>": "<testo>"}}', rules("comment-city.md", "Scrivi solo `"))
    return len(items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("national", "city"))
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    w = Path(a.work)
    (w / "retry.json").unlink(missing_ok=True)
    n = {"national": national, "city": city}[a.what](w)
    print(f"retry={'yes' if n else 'no'}")
    print(f"texts={n}")


if __name__ == "__main__":
    main()
