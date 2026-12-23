"""Check the comment written by the model against the facts, then assemble the stored comment.

Rules (prompts/comment.md is the model's side of the same contract):
  structure    one entry per day of the facts, the five macro-areas in order; intense areas left empty (null, no facts)
  facts        every cited id exists and belongs to that day and area (summary: Italy; uncertainty: a U fact)
  numbers      every number in a text appears in one of its cited facts
  names        every capital, area or model named in a text appears in one of its cited facts; the summary names no
               capital of an intense area
  lexicon      no forbidden word (config/lessico.json)
  agreement    a formula only with the variable it is about, named in the same sentence, and with the class that
               variable has in the cited facts; "all the variables" only when every class is high; never on minima
  rain         no count of models; the class ("asciutto", "quasi asciutto", "piogge deboli"...) is the one of the cited
               fact; "solo/più estese secondo" is kept, with exactly the models of the fact
  roles        a temperature written after "massima" is a maximum of the facts, after "minima" a minimum
  length       summary 350, area 280, uncertainty 220 characters
  form         no "1 modelli"; an area text does not start with the area's name (the site already shows it)
Any failure rejects the whole comment: the site then shows the data without a comment (never a partial one).

Output: data/comments/<edition>.json with status "ok" (texts assembled, fixed texts in place) or "rejected" (errors
listed; the drafts are kept for review but are never published).
Usage: python scripts/check.py --work _work [--model NAME] [--write]   exit code 1 when rejected
"""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AREAS = ["nord-ovest", "nord-est", "centro", "sud", "isole"]
MAXLEN = {"sintesi": 350, "area": 280, "incertezza": 220}
MODEL_NAMES = ["ECMWF", "GFS", "ICON-EU"]
NUM = re.compile(r"(?<![\w,.])-?\d+(?:,\d+)?(?![\w])")


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def values(obj):
    """All numbers and strings inside a fact (nested)."""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from values(v)
    else:
        yield obj


def allowed_numbers(facts):
    out = set()
    for f in facts:
        for v in values(f):
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                out.add(round(float(v), 1))
            elif isinstance(v, str):
                out.update(round(float(x.replace(",", ".")), 1) for x in NUM.findall(v))
    return out


VARIABLES = {"tmax": r"massim[ae]", "tmin": r"minim[ae]", "prec": r"piogg\w*", "wind": r"vent[oi]", "cloud": r"nuvolosità"}
FACT_VAR = {"tmax": "tmax", "prec": "prec", "wind": "wind", "cloud": "cloud",  # names used in the facts
            "temperatura massima": "tmax", "pioggia": "prec", "vento": "wind", "nuvolosità": "cloud"}
ON = r"\bsu(?:l|llo|lla|i|gli|lle|ll')?\s+(?:(?:temperatur[ae]|valori?)\s+)?"
SENTENCE = re.compile(r"(?<=[.;!?])\s+")


def classes_by_variable(facts):
    """{variable: classes the cited facts give it}, and whether the cited facts say that every variable is high."""
    out, complete = {}, False
    for f in facts:
        acc = {FACT_VAR[v]: (a["classe"] if isinstance(a, dict) else a) for v, a in f.get("accordo", {}).items()}
        for v, c in acc.items():
            out.setdefault(v, set()).add(c)
        least = f.get("variabile_meno_concorde") or (f.get("meno_concorde") or {}).get("variabile")
        cls = f.get("classe") or (f.get("meno_concorde") or {}).get("classe")
        if least:
            out.setdefault(FACT_VAR[least], set()).add(cls)
        # the least agreed variable is high, or the whole table is: then all of them are
        complete = complete or bool(least and cls == "high") or bool(acc and set(acc.values()) == {"high"})
    return out, complete


def check_agreement(low, facts, lex, where, errors):
    """Every formula must be about a variable, named in its sentence, that has that class in the cited facts."""
    classes, all_high = classes_by_variable(facts)
    formulas = sorted(((t.lower(), c) for c, t in lex["agreement"].items()), key=lambda x: -len(x[0]))  # longer first
    pattern = re.compile("|".join(re.escape(t) for t, _ in formulas))
    of = dict(formulas)
    for s in SENTENCE.split(low):
        found = list(pattern.finditer(s))
        if re.search(r"(?<!\w)(concord|diverg)", pattern.sub(" ", s)):
            errors.append(f"{where}: parole sull'accordo fuori dalle formule fisse")
        for i, m in enumerate(found):
            c, formula = of[m.group(0)], m.group(0)
            # the piece of the sentence of this formula: from the previous formula to the next one
            piece = s[found[i - 1].end() if i else 0: found[i + 1].start() if i + 1 < len(found) else len(s)]
            if re.search(r"variabili", piece):
                if c != "high" or not all_high:
                    errors.append(f"{where}: '{formula}' su tutte le variabili, ma non sono tutte di classe {c}")
                continue
            named = [v for v, p in VARIABLES.items() if re.search(ON + p + r"(?!\w)", piece)]
            if named:  # "su X e Y": the second one has no preposition of its own
                named += [v for v, p in VARIABLES.items() if v not in named
                          and re.search(ON + r"(?:\w+\s+)?\w+(?:,\s*\w+)*\s+e\s+(?:sul(?:la)?\s+)?" + p + r"(?!\w)", piece)]
            else:
                named = [v for v, p in VARIABLES.items() if re.search(r"(?<!\w)" + p + r"(?!\w)", piece)]
                if len(named) > 1:
                    errors.append(f"{where}: '{formula}': non è chiaro su quale variabile")
                    continue
            if not named:
                errors.append(f"{where}: '{formula}' senza dire su quale variabile")
            for v in named:
                if v == "tmin":
                    errors.append(f"{where}: formula di accordo sulle minime")
                elif c not in classes.get(v, set()):
                    errors.append(f"{where}: '{formula}' ma nei fatti citati la classe di {v} è {', '.join(sorted(classes.get(v, {'assente'})))}")


def check_rain(text, facts, where, errors):
    low = text.lower()
    if re.search(r"\d+ modell[oi]\b|\b(un|due|tre|nessun|entrambi i|tutti(?: e (?:\d|tre|due))? i) modell[oi]\b", low):
        errors.append(f"{where}: conteggio dei modelli (si nominano i modelli, come nel campo 'pioggia')")
    rain = [f["pioggia"] for f in facts if "pioggia" in f]
    for m in re.finditer(r"(in prevalenza |quasi )?(?<!\w)asciutt[oaie]", low):  # the qualifier of the fact must stay
        how = (m.group(1) or "") + "asciutto"
        if not any(r.startswith(how) for r in rain):
            errors.append(f"{where}: '{how}' non è nel fatto della pioggia ({'; '.join(rain) or 'non citato'})")
    if re.search(r"\b(senza|nessuna|assenza di|niente) (piogg|precipit)|\bnon piov", low) and "asciutto" not in rain:
        errors.append(f"{where}: 'senza piogge' ma il fatto della pioggia è: {'; '.join(rain) or 'non citato'}")
    kinds = set(re.findall(r"piogge (deboli|moderate|abbondanti|locali)", low))
    for k in sorted(kinds):
        if not any(f"piogge {k}" in r or (k == "locali" and r.startswith("in prevalenza asciutto")) for r in rain):
            errors.append(f"{where}: 'piogge {k}' non è nel fatto della pioggia ({'; '.join(rain) or 'non citato'})")
    if kinds and any(" secondo " in r for r in rain) and " secondo " not in low:
        errors.append(f"{where}: mancano i modelli che prevedono la pioggia ('secondo ...')")
    for kind, tail in re.findall(r"\b(solo|più estes[ae])\s+secondo\s+([^.;:]*)", text):
        # the models named right after "secondo", up to the first word that is not one of them
        lead = re.match(r"(?:(?:ECMWF|GFS|ICON-EU)(?:\s*,\s*|\s+e\s+)?)+", tail)
        models = sorted(names_in(lead.group(0), MODEL_NAMES)) if lead else []
        want = [sorted(names_in(r, MODEL_NAMES)) for r in rain if ("solo secondo" if kind == "solo" else "più estese secondo") in r]
        if not models or models not in want:
            errors.append(f"{where}: '{kind} secondo {', '.join(models) or '?'}' non è nel fatto della pioggia")


def check_roles(low, facts, where, errors):
    """A number in °C belongs to the nearest "massima" or "minima" before it in the sentence."""
    ok = {"tmax": set(), "tmin": set()}
    for f in facts:
        for k, v in f.items():
            role = "tmax" if k.startswith("tmax") else "tmin" if k.startswith("tmin") else None
            if role:
                ok[role].update(x for x in values(v) if isinstance(x, (int, float)) and not isinstance(x, bool))
        least = f.get("meno_concorde") or {}
        if "temperatura massima" in (f.get("variabile_meno_concorde"), least.get("variabile")):
            ok["tmax"].update(x for x in [f.get("scarto_massimo"), least.get("scarto"), *(f.get("per_modello") or {}).values()] if x is not None)
    for s in SENTENCE.split(low):
        for m in re.finditer(r"(?<![\w,.])(-?\d+)(?=\s*°c|\s+(?:e|a)\s+-?\d+\s*°c)", s):
            before = list(re.finditer(r"(?<!\w)(massim|minim)[aei]", s[:m.start()]))
            if before:
                role = "tmax" if before[-1].group(1) == "massim" else "tmin"
                if int(m.group(1)) not in ok[role]:
                    errors.append(f"{where}: {m.group(1)} °C non è una {'massima' if role == 'tmax' else 'minima'} dei fatti citati")


def names_in(text, known):
    return {n for n in known if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text)}


def check_text(text, cited, ctx, where, errors, extra_banned_names=()):
    lex, known, by_id = ctx["lex"], ctx["known"], ctx["by_id"]
    facts = [by_id[i] for i in cited if i in by_id]
    low = text.lower()
    for w in lex["forbidden"]:
        if re.search(r"(?<!\w)" + re.escape(w), low):
            errors.append(f"{where}: parola non ammessa '{w}'")
    nums = allowed_numbers(facts)
    for tok in NUM.findall(text):
        if round(float(tok.replace(",", ".")), 1) not in nums:
            errors.append(f"{where}: il numero {tok} non è nei fatti citati")
    strings = {v for f in facts for v in values(f) if isinstance(v, str)}
    strings |= {k for f in facts for k in f.get("tmin_per_modello", {})} | {k for f in facts for k in f.get("per_modello", {})}
    for n in names_in(text, known):
        if not any(n == s or re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", s) for s in strings):
            errors.append(f"{where}: '{n}' non compare nei fatti citati")
    for n in names_in(text, extra_banned_names):
        errors.append(f"{where}: '{n}' è in un'area con testo fisso")
    check_agreement(low, facts, lex, where, errors)
    check_rain(text, facts, where, errors)
    check_roles(low, facts, where, errors)
    if re.search(r"(?<![\w,.])1 modelli(?!\w)", text):
        errors.append(f"{where}: '1 modelli' (si scrive '1 modello')")


def check(facts, draft):
    lex = load("config/lessico.json")
    punti = load("config/punti.json")["points"]
    area_names = {a["id"]: a["name"] for a in load("config/aree.json")["areas"]}
    by_id = {f["id"]: f for f in facts["facts"]}
    ctx = {"lex": lex, "by_id": by_id, "known": [p["name"] for p in punti] + list(area_names.values()) + ["Italia"] + MODEL_NAMES}
    errors = []
    if draft.get("edition") != facts["edition"]:
        errors.append("edition diversa da quella dei fatti")
    ddays = draft.get("days") or []
    if [d.get("day") for d in ddays] != [d["day"] for d in facts["days"]]:
        errors.append("i giorni non corrispondono a quelli dei fatti")
        return errors
    for k, (fd, dd) in enumerate(zip(facts["days"], ddays)):
        intense = {a["area"] for a in fd["areas"] if a["intense"]}

        def ids_ok(ids, prefix, where, suffix=None):
            for i in ids:
                if i not in by_id:
                    errors.append(f"{where}: fatto inesistente {i}")
                elif not any(i.startswith(p) for p in prefix) or (suffix and not i.endswith(suffix)):
                    errors.append(f"{where}: fatto {i} non ammesso qui")

        s = dd.get("sintesi") or {}
        where = f"{fd['day']} sintesi"
        if not s.get("testo") or not s.get("fatti"):
            errors.append(f"{where}: testo o fatti mancanti")
        else:
            ids_ok(s["fatti"], [f"D{k}.italia."], where)
            if len(s["testo"]) > MAXLEN["sintesi"]:
                errors.append(f"{where}: oltre {MAXLEN['sintesi']} caratteri")
            check_text(s["testo"], s["fatti"], ctx, where, errors, extra_banned_names=fd.get("intense_places", []))
        aree = dd.get("aree") or []
        if [a.get("area") for a in aree] != AREAS:
            errors.append(f"{fd['day']}: le aree devono essere {', '.join(AREAS)} in quest'ordine")
            continue
        for a in aree:
            where = f"{fd['day']} {a['area']}"
            if a["area"] in intense:
                if a.get("testo") is not None or a.get("fatti"):
                    errors.append(f"{where}: area con testo fisso, il testo deve essere vuoto")
                continue
            if not a.get("testo") or not a.get("fatti"):
                errors.append(f"{where}: testo o fatti mancanti")
                continue
            ids_ok(a["fatti"], [f"D{k}.{a['area']}."], where)
            if a["testo"].strip().lower().startswith(area_names[a["area"]].lower()):
                errors.append(f"{where}: il testo inizia con il nome dell'area, che il sito mostra già")
            if len(a["testo"]) > MAXLEN["area"]:
                errors.append(f"{where}: oltre {MAXLEN['area']} caratteri")
            check_text(a["testo"], a["fatti"], ctx, where, errors)
        u = dd.get("incertezza") or {}
        where = f"{fd['day']} incertezza"
        if not u.get("testo") or not u.get("fatti"):
            errors.append(f"{where}: testo o fatti mancanti")
        else:
            ids_ok(u["fatti"], [f"D{k}.{x}." for x in ["italia"] + [x for x in AREAS if x not in intense]], where, suffix=".U")
            if len(u["testo"]) > MAXLEN["incertezza"]:
                errors.append(f"{where}: oltre {MAXLEN['incertezza']} caratteri")
            check_text(u["testo"], u["fatti"], ctx, where, errors)
    return errors


def assemble(facts, draft, errors, model, usage=None):
    soglie = load("config/soglie.json")
    ok = not errors
    days = []
    for fd, dd in zip(facts["days"], draft.get("days") or [{}] * len(facts["days"])):
        names = {a["area"]: a["name"] for a in fd["areas"]}
        intense = {a["area"] for a in fd["areas"] if a["intense"]}
        aree = []
        for i, aid in enumerate(AREAS):
            drafted = dd.get("aree") or []
            src = drafted[i] if i < len(drafted) else {}
            fixed = aid in intense
            aree.append({"area": aid, "name": names[aid], "fixed": fixed,
                         "testo": soglie["fixed_text"] if fixed else src.get("testo"), "fatti": [] if fixed else src.get("fatti", [])})
        note = None
        if fd["intense_areas"]:
            note = f"Testo fisso per {', '.join(fd['intense_areas'])}: almeno un modello prevede valori elevati di pioggia o vento."
        days.append({"day": fd["day"], "label": fd["label"], "sintesi": dd.get("sintesi"), "nota_fissa": note, "aree": aree,
                     "incertezza": dd.get("incertezza")})
    return {"schema_version": 1, "edition": facts["edition"], "status": "ok" if ok else "rejected",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": model,
            "lexicon_version": facts["lexicon_version"], "thresholds_version": facts["thresholds_version"],
            "facts_sha256": hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "prompt_sha256": hashlib.sha256((ROOT / "prompts/comment.md").read_bytes()).hexdigest(),
            "links": soglie["links"], "errors": errors, "days": days, **({"usage": usage} if usage else {})}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="_work")
    ap.add_argument("--model", default=None)
    ap.add_argument("--write", action="store_true", help="write data/comments/<edition>.json")
    a = ap.parse_args()
    w = Path(a.work)
    facts = json.loads((w / "facts.json").read_text(encoding="utf-8"))
    try:
        draft = json.loads((w / "comment.json").read_text(encoding="utf-8"))
        errors = check(facts, draft)
    except FileNotFoundError:
        draft, errors = {}, ["il modello non ha scritto comment.json"]
    except json.JSONDecodeError as e:
        draft, errors = {}, [f"comment.json non è JSON valido: {e}"]
    try:  # token use of the run (scripts/usage.py), when the workflow measured it
        usage = json.loads((w / "usage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        usage = None
    out = assemble(facts, draft, errors, a.model, usage)
    if a.write:
        p = ROOT / "data/comments" / f"{facts['edition']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{facts['edition']}: {out['status']}" + "".join(f"\n  {e}" for e in errors))
    raise SystemExit(0 if not errors else 1)


if __name__ == "__main__":
    main()
