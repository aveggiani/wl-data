"""Is the pipeline still delivering? Last job of every fetch: ends red, and GitHub emails the owner, when it is not.

Why here: GitHub notifies the user who started a run. fetch is started with the owner's token (cron-job.org), while
process and obs are started by fetch as github-actions[bot]: their failures reach nobody. A download that fails also
leaves the job green, on purpose, because the next fetch usually recovers it. So this looks at results, not at runs:

  edition_missing   the edition of a run is not in main 12 hours after the run (it may come out as partial after 11)
  edition_partial   the newest edition lacks a model
  site_behind       the public site shows an older edition than main, an hour after it was built, or does not answer
  comment_missing   no accepted national comment in the last two editions (for example, the Claude token expired)
  verification_old  the newest verified day is 4 or more days ago (normally 2)
  rain_map_old      the newest rain map is 4 or more days old, that is 3 days are missing (normally 1 or 2)
  silent_failure    the last run of a workflow started by the bot failed
  trigger_stopped   no fetch started from outside in the last 10 hours (cron-job.org; the longest normal gap is 6)

One alert, not one per fetch: when this job already failed in the last 11 hours it only prints the problems.
Usage: python scripts/watch.py [--site URL] [--now ISO time] [--dry-run]     (needs GH_TOKEN and gh for the runs)
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = os.environ.get("GITHUB_REPOSITORY", "aveggiani/wl-data")
SITE = "https://wl-site.andrea-b40.workers.dev/"
JOB = "watch"
BOT = "github-actions[bot]"


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def expected_edition(now, hours=12):
    """The newest run (00 or 12 UTC) that is at least `hours` old."""
    t = now - timedelta(hours=hours)
    return t.replace(hour=t.hour // 12 * 12).strftime("%Y%m%d_%H")


def days_since(now, day):
    return (now.date() - datetime.strptime(day, "%Y-%m-%d").date()).days


def problems(now, editions, comments, verified, rained, online, runs):
    """[(code, message)]. editions: manifests, oldest first; comments: {edition: status}; verified: newest day or None;
    rained: newest day of the observed rain map, or None; online: edition shown by the site, or None;
    runs: workflow runs of GitHub, newest first."""
    out = []
    names = [e["edition"] for e in editions]
    want = expected_edition(now)
    if want not in names:
        out.append(("edition_missing", f"l'edizione {want} non è uscita a 12 ore dalla run; l'ultima è {names[-1] if names else 'nessuna'}"))
    settled = [e for e in editions if now - when(e["created_at"]) > timedelta(hours=1)]  # the others may be on their way
    if editions and editions[-1]["status"] == "partial":
        out.append(("edition_partial", f"l'edizione {names[-1]} è parziale: manca {', '.join(editions[-1]['missing_models']) or 'un modello'}"))
    if online is None:
        out.append(("site_behind", "il sito non risponde o non dice quale edizione mostra"))
    elif settled and online < settled[-1]["edition"]:
        out.append(("site_behind", f"il sito mostra l'edizione {online}, ma in main c'è {settled[-1]['edition']}: controllare publish e la build di Cloudflare"))
    last = [e["edition"] for e in settled[-2:]]
    if len(last) == 2 and all(comments.get(e) != "ok" for e in last):
        out.append(("comment_missing", f"nessun commento nazionale accettato per {last[0]} e {last[1]}: controllare il token di Claude e il giro comment"))
    if verified is None or days_since(now, verified) >= 4:
        out.append(("verification_old", f"l'ultimo giorno verificato è {verified}: controllare obs"))
    if rained is None or days_since(now, rained) >= 4:
        out.append(("rain_map_old", f"l'ultima mappa della pioggia osservata è del {rained}: controllare il servizio Radar-DPC della Protezione Civile e il giro obs"))
    seen = set()
    for r in runs:
        if r["actor"] != BOT or r["conclusion"] is None or r["path"] in seen:
            continue
        seen.add(r["path"])
        if r["conclusion"] not in ("success", "skipped", "cancelled"):
            out.append(("silent_failure", f"l'ultimo giro di {Path(r['path']).stem} è fallito: {r['url']}"))
    outside = [r for r in runs if Path(r["path"]).stem == "fetch" and r["event"] == "workflow_dispatch" and r["actor"] != BOT]
    if not outside or now - when(outside[0]["started"]) > timedelta(hours=10):
        out.append(("trigger_stopped", "nessun fetch avviato da cron-job.org nelle ultime 10 ore: controllare il servizio e la scadenza del token"))
    return out


def gh(path, jq):
    r = subprocess.run(["gh", "api", path, "--jq", jq], capture_output=True, text=True, check=True, timeout=60)
    return [json.loads(line) for line in r.stdout.splitlines() if line.strip()]


def recent_runs(now):
    since = (now - timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")
    jq = ".workflow_runs[]|{path,event,conclusion,actor:.actor.login,started:.run_started_at,url:.html_url,id}"
    out = []
    for page in (1, 2, 3):
        got = gh(f"repos/{REPO}/actions/runs?per_page=100&page={page}&created=%3E{since}", jq)
        out += got
        if len(got) < 100:
            break
    return [{**r, "path": r["path"].split("@")[0]} for r in out]


def already_alerted(now, runs):
    """True when this job ended red in the last 11 hours."""
    for r in runs:
        if Path(r["path"]).stem == "fetch" and r["conclusion"] == "failure" and now - when(r["started"]) < timedelta(hours=11):
            if any(j["conclusion"] == "failure" for j in gh(f"repos/{REPO}/actions/runs/{r['id']}/jobs", f'.jobs[]|select(.name=="{JOB}")|{{conclusion}}')):
                return True
    return False


def online_edition(site):
    for attempt in range(3):
        try:
            req = urllib.request.Request(site, headers={"User-Agent": "weatherledger-watch/1", "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=30) as r:
                m = re.search(r'data-edition="?(\d{8}_\d{2})', r.read().decode("utf-8", "replace"))
                return m.group(1) if m else None
        except OSError as e:
            print(f"site: {e}")
            time.sleep(5 * (attempt + 1))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=SITE)
    ap.add_argument("--now", help="ISO time, for tests")
    ap.add_argument("--dry-run", action="store_true", help="print the problems, always exit 0")
    a = ap.parse_args()
    now = when(a.now) if a.now else datetime.now(timezone.utc)
    editions = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data/editions").glob("*.json"))[-4:]]
    comments = {p.stem: json.loads(p.read_text(encoding="utf-8"))["status"] for p in sorted((ROOT / "data/comments").glob("*.json"))[-6:]}
    days = sorted(p.stem for p in (ROOT / "data/verification").glob("*.json"))
    maps = sorted(p.stem for p in (ROOT / "data/observed_rain").glob("*.json"))
    runs = recent_runs(now)
    found = problems(now, editions, comments, days[-1] if days else None, maps[-1] if maps else None, online_edition(a.site), runs)
    if not found:
        print("ok: edition, site, comment, verification, rain map and trigger are up to date")
        return
    repeated = already_alerted(now, runs)
    for code, text in found:
        print(f"::{'warning' if repeated or a.dry_run else 'error'} title={code}::{text}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("### Da controllare\n\n" + "".join(f"- **{c}**: {t}\n" for c, t in found))
    if repeated:
        print("already alerted in the last 11 hours: no new email")
    sys.exit(0 if repeated or a.dry_run else 1)


if __name__ == "__main__":
    main()
