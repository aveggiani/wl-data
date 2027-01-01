"""Check the comment written by the model against the facts, then assemble the stored comment.

Rules (prompts/comment.md is the model's side of the same contract):
  structure    one entry per day of the facts, the five macro-areas in order; intense areas left empty (null, no facts)
  facts        every cited id exists and belongs to that day and area (summary: Italy; uncertainty: the one U
               fact chosen by facts.py, the area where the models agree least, named in the text)
  numbers      every number in a text appears in one of its cited facts
  names        every capital, area or model named in a text appears in one of its cited facts; the summary names no
               capital of an intense area
  lexicon      no forbidden word (config/lessico.json)
  agreement    a formula only with the variable it is about, named in the same sentence, and with the class that
               variable has in the cited facts; "all the variables" only when every class is high, that of the minima
               included (field tutte_concordi); never on minima
  rain         no count of models; the class ("asciutto", "quasi asciutto", "piogge deboli"...) is the one of the cited
               fact; "solo/più estese secondo" is kept, with exactly the models of the fact
  sky          the words for the sky are those of the cited fact, the same as the icon next to the text
  roles        a temperature written after "massima" is a maximum of the facts, after "minima" a minimum
  lowest       "minime fino a N" is the lowest minimum of the cited facts, not the highest: "minime fino a 12 °C a Salerno"
               with -4 °C at Aosta says the opposite of the data. A range that starts from the lowest one is fine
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
    """{variable: classes the cited facts give it}, and whether the cited facts say that every variable is high.
    The minima count too: their class is on the page, next to the text (until 24 Dec 2026 they did not, and 280 texts of
    capitals said "all the variables" beside minima of medium or low agreement)."""
    out, complete = {}, False
    for f in facts:
        acc = {FACT_VAR[v]: (a["classe"] if isinstance(a, dict) else a) for v, a in f.get("accordo", {}).items()}
        for v, c in acc.items():
            out.setdefault(v, set()).add(c)
        least = f.get("variabile_meno_concorde") or (f.get("meno_concorde") or {}).get("variabile")
        cls = f.get("classe") or (f.get("meno_concorde") or {}).get("classe")
        if least:
            out.setdefault(FACT_VAR[least], set()).add(cls)
        complete = complete or f.get("tutte_concordi") is True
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


SKY = re.compile(r"(?<!\w)(?:((?:molto |poco |parzialmente |abbastanza )?)nuvolos|(seren|copert))[oaie](?!\w)")


def check_sky(low, facts, where, errors):
    of = {SKY.search(f["cielo"]).group(0) for f in facts if "cielo" in f}
    for m in SKY.finditer(low):
        w = re.sub(r"[oaie]$", "o", m.group(0))  # "giornata serena", "cieli coperti"
        if w not in of:
            errors.append(f"{where}: cielo '{w}', ma nel fatto è: {', '.join(sorted(of)) or 'non citato'}")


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
    for w in sorted(set(re.findall(r"piogge (legger|liev|scars|modest|fort|intens|copios|diffus|spars|isolat)", low))):
        errors.append(f"{where}: 'piogge {w}...' non è una classe della pioggia (si copiano le parole del campo 'pioggia')")
    # "piogge" alone (facts.heavy_somewhere): there is no class for the check above to find, the models are still due
    if (kinds or ("piogge" in low and any(re.match(r"piogge\b(?! (deboli|moderate|abbondanti|locali))", r) for r in rain))) and any(" secondo " in r for r in rain) and " secondo " not in low:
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
            ok["tmax"].update(x for x in [f.get("scarto_massimo"), least.get("scarto"), *(f.get("per_modello_in_quel_luogo") or {}).values()] if x is not None)
    for s in SENTENCE.split(low):
        for m in re.finditer(r"(?<![\w,.])(-?\d+)(?=\s*°c|\s+(?:e|a)\s+-?\d+\s*°c)", s):
            before = list(re.finditer(r"(?<!\w)(massim|minim)[aei]", s[:m.start()]))
            if before:
                role = "tmax" if before[-1].group(1) == "massim" else "tmin"
                if int(m.group(1)) not in ok[role]:
                    errors.append(f"{where}: {m.group(1)} °C non è una {'massima' if role == 'tmax' else 'minima'} dei fatti citati")


def check_lowest(low, facts, where, errors):
    """"Minime fino a N" reads as the lowest value reached: N must be tmin_piu_bassa. (Until 1 Jan 2027 any minimum passed:
    3 texts since 15 Dec 2026 gave the highest.) Facts of one capital have no lowest value: nothing to check there."""
    lowest = {f["tmin_piu_bassa"] for f in facts if "tmin_piu_bassa" in f}
    if not lowest:
        return
    for s in SENTENCE.split(low):
        for m in re.finditer(r"(?<!\w)fino a\w*\s+(-?\d+)\s*°c", s):
            before = list(re.finditer(r"(?<!\w)(massim|minim)[aei]", s[:m.start()]))
            if before and before[-1].group(1) == "minim" and int(m.group(1)) not in lowest:
                # "minime da -4 °C ad Aosta fino a 12 °C a Salerno": the lowest one is already there
                said = {int(x) for x in re.findall(r"(?<![\w,.])-?\d+(?=\s*°c)", s[before[-1].end():m.start()])}
                if not said & lowest:
                    errors.append(f"{where}: 'minime fino a {m.group(1)} °C' ma la minima più bassa dei fatti citati è {min(lowest)} °C")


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
    strings |= {k for f in facts for k in f.get("tmin_per_modello", {})} | {k for f in facts for name in ("per_modello", "per_modello_in_quel_luogo") for k in f.get(name, {})}
    for n in names_in(text, known):
        if not any(n == s or re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", s) for s in strings):
            errors.append(f"{where}: '{n}' non compare nei fatti citati")
    for n in names_in(text, extra_banned_names):
        errors.append(f"{where}: '{n}' è in un'area con testo fisso")
    check_agreement(low, facts, lex, where, errors)
    check_rain(text, facts, where, errors)
    check_sky(low, facts, where, errors)
    check_roles(low, facts, where, errors)
    check_lowest(low, facts, where, errors)
    for f in facts:  # the values of the models in a U fact are those of one capital: its name must be there
        if "per_modello_in_quel_luogo" in f and where.endswith("incertezza") and names_in(text, MODEL_NAMES) and f["scarto_massimo_dove"] not in text:
            errors.append(f"{where}: i valori dei modelli sono di {f['scarto_massimo_dove']}, che va nominato")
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
            want = fd["fatto_incertezza"]
            area = want.split(".")[1]
            if u["fatti"] != [want]:
                errors.append(f"{where}: il fatto da citare è {want} e nessun altro (è l'area dove i modelli concordano meno)")
            elif area != "italia" and area_names[area] not in u["testo"]:
                errors.append(f"{where}: manca il nome dell'area ({area_names[area]})")
            if len(u["testo"]) > MAXLEN["incertezza"]:
                errors.append(f"{where}: oltre {MAXLEN['incertezza']} caratteri")
            check_text(u["testo"], u["fatti"], ctx, where, errors)
    return errors


def excluded_note(fd):
    """Fixed words after the uncertainty sentence when some areas have the fixed text: they are not in the comparison, and
    one day in seven they were the ones where the models agreed least."""
    names = fd["intense_areas"]
    if not names or fd["fatto_incertezza"].split(".")[1] == "italia":
        return ""
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " e " + names[-1]
    return f" Confronto senza {joined}, dove c'è la nota del sito."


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
        unc = dd.get("incertezza")
        if ok and unc and unc.get("testo"):
            unc = {**unc, "testo": unc["testo"].rstrip() + excluded_note(fd)}
        days.append({"day": fd["day"], "label": fd["label"], "sintesi": dd.get("sintesi"), "nota_fissa": note, "aree": aree,
                     "incertezza": unc})
    return {"schema_version": 1, "edition": facts["edition"], "status": "ok" if ok else "rejected",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "model": model,
            "lexicon_version": facts["lexicon_version"], "thresholds_version": facts["thresholds_version"],
            "facts_sha256": hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "prompt_sha256": hashlib.sha256((ROOT / "prompts/comment.md").read_bytes()).hexdigest(),
            "links": soglie["links"], "errors": errors, "days": days, **({"usage": usage} if usage else {})}


def normalize(facts, draft):
    """An area with the fixed text carries none of its own, whatever the model wrote: assemble() would replace it anyway."""
    for fd, dd in zip(facts["days"], draft.get("days") or []):
        intense = {a["area"] for a in fd["areas"] if a["intense"]}
        for a in dd.get("aree") or []:
            if a.get("area") in intense:
                a.update(testo=None, fatti=[])
    return draft


def read_draft(w, facts):
    """(draft, errors) of the first run of the model."""
    try:
        draft = normalize(facts, json.loads((w / "comment.json").read_text(encoding="utf-8")))
        return draft, check(facts, draft)
    except FileNotFoundError:
        return {}, ["il modello non ha scritto comment.json"]
    except json.JSONDecodeError as e:
        return {}, [f"comment.json non è JSON valido: {e}"]
    except (AttributeError, TypeError, KeyError) as e:  # JSON of another shape
        return {}, [f"comment.json ha una forma non valida: {type(e).__name__}"]


PARTS = ("sintesi", "incertezza", *AREAS)


def part_errors(facts, errors):
    """{(day index, part): its errors}, or None when an error is not about one text (the comment has to be written again)."""
    index = {d["day"]: k for k, d in enumerate(facts["days"])}
    out = {}
    for e in errors:
        m = re.match(r"(\d{4}-\d\d-\d\d) (\S+): (.*)", e, re.S)
        if not m or m.group(1) not in index or m.group(2) not in PARTS:
            return None
        out.setdefault((index[m.group(1)], m.group(2)), []).append(m.group(3))
    return out


def get_part(draft, k, part):
    d = draft["days"][k]
    return (d.get(part) if part in ("sintesi", "incertezza") else d["aree"][AREAS.index(part)]) or {}


def apply_retry(facts, draft, errors, retry):
    """The draft with the texts of the second run in place of the rejected ones only: (draft, errors, rejected texts).
    rejected: every text a check refused, with its reasons and the run (1 or 2) that wrote it."""
    parts = part_errors(facts, errors) if draft else None
    if not errors or parts is None:
        return draft, errors, []

    def refused(d, found, attempt):
        return [{"id": f"D{k}.{p}", "attempt": attempt, "testo": get_part(d, k, p).get("testo"), "errors": e} for (k, p), e in found.items()]

    rejected = refused(draft, parts, 1)
    texts = retry.get("testi") if isinstance(retry, dict) else None
    if not isinstance(texts, dict):
        return draft, errors, rejected
    new = json.loads(json.dumps(draft))
    replaced = set()
    for k, p in parts:
        t = texts.get(f"D{k}.{p}")
        if isinstance(t, dict) and isinstance(t.get("testo"), str) and isinstance(t.get("fatti"), list) and all(isinstance(i, str) for i in t["fatti"]):
            x = {"testo": t["testo"].strip(), "fatti": t["fatti"]}
            if p in AREAS:
                new["days"][k]["aree"][AREAS.index(p)].update(x)
            else:
                new["days"][k][p] = x
            replaced.add((k, p))
    after = check(facts, new)
    left = part_errors(facts, after) or {}
    return new, after, rejected + refused(new, {key: e for key, e in left.items() if key in replaced}, 2)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="_work")
    ap.add_argument("--model", default=None)
    ap.add_argument("--write", action="store_true", help="write data/comments/<edition>.json")
    a = ap.parse_args()
    w = Path(a.work)
    facts = json.loads((w / "facts.json").read_text(encoding="utf-8"))
    draft, errors = read_draft(w, facts)
    draft, errors, rejected = apply_retry(facts, draft, errors, read_json(w / "retry.json"))
    # token use of the runs (scripts/usage.py), when the workflow measured it
    out = assemble(facts, draft, errors, a.model, read_json(w / "usage.json"))
    second = read_json(w / "usage-retry.json")
    if second:
        out["usage_retry"] = second
    if rejected:
        out["rejected_texts"] = rejected
    if a.write:
        p = ROOT / "data/comments" / f"{facts['edition']}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{facts['edition']}: {out['status']}" + "".join(f"\n  {e}" for e in errors))
    raise SystemExit(0 if not errors else 1)


if __name__ == "__main__":
    main()
