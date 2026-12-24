"""Grid files live in a Cloudflare R2 bucket, not in git (decision 2026-12-03). Same path as in the raw store:
forecasts/<source>/<YYYYMMDD_HH>/grids.i16.gz
The fingerprint in run.json (kept in git) is the reference: every upload and download is checked against it.

Environment: R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET; optional R2_ENDPOINT (EU jurisdiction, tests).
Usage: python scripts/store.py push --raw <wl-raw>      # upload grids still only on disk (also migrates the runs kept in git)
       python scripts/store.py pull --raw <wl-raw> [--source <id>] [--run YYYYMMDD_HH]
       python scripts/store.py check                    # can the bucket be reached and written?
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

GRIDS = "grids.i16.gz"
NEEDED = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")


class StoreError(RuntimeError):
    pass


class DamagedError(StoreError):
    """The stored object is not the one that was archived."""


def client():
    missing = [k for k in NEEDED if not os.environ.get(k)]
    if missing:
        raise StoreError(f"R2 is not configured: missing {', '.join(missing)}")
    import boto3  # imported here: scripts that never touch the bucket do not need it
    from botocore.config import Config
    endpoint = os.environ.get("R2_ENDPOINT") or f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
    c = boto3.client("s3", endpoint_url=endpoint, region_name="auto",
                     aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
                     config=Config(retries={"max_attempts": 4, "mode": "standard"}, signature_version="s3v4"))
    return c, os.environ["R2_BUCKET"]


def key_for(source, run):
    return f"forecasts/{source}/{run}/{GRIDS}"


def remote_sha(c, bucket, key):
    """Fingerprint of the stored object, or None when it does not exist."""
    from botocore.exceptions import ClientError
    try:
        return c.head_object(Bucket=bucket, Key=key).get("Metadata", {}).get("sha256", "unknown")
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def upload(path, source, run, replace_orphan=False, key=None, content_type="application/gzip"):
    """Upload one grid file. Returns 'uploaded', 'already there' or 'replaced'. `key` replaces the run path
    (used for the grids of an edition: editions/<edition>/grids.i16.gz).
    An object that already exists with a different content is never replaced, unless replace_orphan is set:
    that is allowed only while the run is not yet in the archive (no run.json committed), i.e. a leftover of a failed job."""
    c, bucket = client()
    blob = Path(path).read_bytes()
    sha = hashlib.sha256(blob).hexdigest()
    key = key or key_for(source, run)
    existing = remote_sha(c, bucket, key)
    if existing == sha:
        return "already there"
    if existing is not None and not replace_orphan:
        raise StoreError(f"{key}: the bucket holds a different file; refusing to overwrite an archived run")
    c.put_object(Bucket=bucket, Key=key, Body=blob, ContentType=content_type, Metadata={"sha256": sha})
    if remote_sha(c, bucket, key) != sha:
        raise StoreError(f"{key}: upload not confirmed by the bucket")
    return "replaced" if existing else "uploaded"


def download(path, source, run, expected_sha, key=None):
    """Download one grid file and check it against its fingerprint. `key` replaces the run path, as in upload."""
    c, bucket = client()
    key = key or key_for(source, run)
    blob = c.get_object(Bucket=bucket, Key=key)["Body"].read()
    if hashlib.sha256(blob).hexdigest() != expected_sha:
        raise DamagedError(f"{key}: content differs from the fingerprint in the manifest")
    Path(path).write_bytes(blob)


def runs(raw, source=None, run=None):
    for f in sorted((raw / "forecasts").glob("*/*/run.json")):
        d = f.parent
        if (source and d.parent.name != source) or (run and d.name != run):
            continue
        yield d, json.loads(f.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("push", "pull", "check"))
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--source")
    ap.add_argument("--run")
    a = ap.parse_args()
    try:
        if a.action == "check":
            c, bucket = client()
            c.put_object(Bucket=bucket, Key="_checks/write-test.txt", Body=b"ok")
            body = c.get_object(Bucket=bucket, Key="_checks/write-test.txt")["Body"].read()
            print(f"bucket {bucket}: {'write and read ok' if body == b'ok' else 'UNEXPECTED CONTENT'}")
            sys.exit(0 if body == b"ok" else 1)
        if not a.raw or not a.raw.is_dir():
            sys.exit("--raw <path to wl-raw> is required")
        failed = 0
        for d, meta in runs(a.raw, a.source, a.run):
            name, sha, local = f"{d.parent.name} {d.name}", meta["files"][GRIDS]["sha256"], d / GRIDS
            try:
                if a.action == "push":
                    if not local.exists():
                        continue
                    if hashlib.sha256(local.read_bytes()).hexdigest() != sha:
                        raise StoreError("local grid file differs from run.json")
                    print(f"{name}: {upload(local, d.parent.name, d.name)}")
                elif not local.exists():
                    download(local, d.parent.name, d.name, sha)
                    print(f"{name}: downloaded")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"{name}: FAILED: {e}")
        sys.exit(1 if failed else 0)
    except StoreError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
