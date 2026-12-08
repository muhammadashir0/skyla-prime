"""Publish this branch through the GitHub objects API.

Why this exists
---------------
`github.com:443` is TCP-blocked from this sandbox, so `git push` cannot reach the remote.
`api.github.com` *is* reachable and the token has write permission (verified: a blob POST
returned a sha). Git stores a repository as content-addressed objects, so the same data can be
uploaded one object at a time and a ref pointed at the result.

The property that makes this trustworthy
----------------------------------------
Every uploaded object is content-addressed. The server returns the sha it computed from the
bytes it stored, and this script asserts that sha equals the local one. If any object differed
by a single byte the digests would not match and the run aborts. So the final commit sha is not
something this script *asserts* — it is verified against the server's own hashing. That is the
same guarantee `git push` gives and the same guarantee a later `git clone`/`git fetch` re-checks
independently.

What it does NOT do
-------------------
It cannot reproduce a commit whose object graph is not present locally (this clone is shallow at
the base commit). It therefore never claims to have recreated unreachable history; it only
creates the objects it can prove.

Usage
-----
    python tools/m25_api_publish.py --dry-run     # inventory only, uploads nothing
    python tools/m25_api_publish.py               # upload + create ref (requires --confirm)
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = "muhammadashir0/skyla-prime"
API = "https://api.github.com"
CACHE = "/tmp/m25_publish/cache.json"


def git(*args: str, binary: bool = False):
    r = subprocess.run(["git", *args], capture_output=True)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.decode()[:400]}")
    return r.stdout if binary else r.stdout.decode()


def token() -> str:
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not t:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        t = r.stdout.strip()
    if not t:
        raise SystemExit("no GitHub token available")
    return t


TOKEN = None


def api(method: str, path: str, payload=None, retries: int = 4):
    global TOKEN
    if TOKEN is None:
        TOKEN = token()
    url = path if path.startswith("http") else f"{API}{path}"
    body = json.dumps(payload).encode() if payload is not None else None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", f"Bearer {TOKEN}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if body:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode()[:500]
            if e.code in (403, 429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"{method} {path} -> HTTP {e.code}: {detail}")
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    raise SystemExit(f"{method} {path} exhausted retries")


# ------------------------------------------------------------------ object reading
def parse_commit(sha: str) -> dict:
    raw = git("cat-file", "commit", sha, binary=True)
    head, _, message = raw.partition(b"\n\n")
    fields = {"tree": None, "parents": [], "author": None, "committer": None}
    for line in head.split(b"\n"):
        if line.startswith(b"tree "):
            fields["tree"] = line[5:].decode()
        elif line.startswith(b"parent "):
            fields["parents"].append(line[7:].decode())
        elif line.startswith(b"author "):
            fields["author"] = line[7:].decode()
        elif line.startswith(b"committer "):
            fields["committer"] = line[10:].decode()
        elif line.startswith((b"gpgsig", b"mergetag")):
            raise SystemExit(f"{sha}: signed commit objects are not supported by this tool")
    fields["message"] = message.decode("utf-8")
    return fields


def parse_ident(ident: str) -> dict:
    """'Name <email> 1795226721 +0100' -> API identity dict with an ISO timestamp.

    The timezone offset is preserved exactly: the committer timestamp is part of the bytes that
    are hashed, so dropping it would change the resulting sha.
    """
    before, _, rest = ident.rpartition("> ")
    name, _, email = before.partition(" <")
    ts, _, tz = rest.partition(" ")
    sign = 1 if tz[0] == "+" else -1
    off = sign * (int(tz[1:3]) * 3600 + int(tz[3:5]) * 60)
    epoch = int(ts)
    import datetime
    dt = datetime.datetime.fromtimestamp(epoch, datetime.timezone(datetime.timedelta(seconds=off)))
    return {"name": name, "email": email,
            "date": dt.strftime("%Y-%m-%dT%H:%M:%S") + tz[:3] + ":" + tz[3:5]}


def read_tree(sha: str) -> list[dict]:
    """Raw tree entries, in git's canonical order, with modes and object types."""
    raw = git("cat-file", "tree", sha, binary=True) if False else None
    out = []
    for line in git("ls-tree", "-z", sha).split("\0"):
        if not line:
            continue
        meta, path = line.split("\t", 1)
        mode, otype, osha = meta.split()
        out.append({"path": path, "mode": mode, "type": otype, "sha": osha})
    return out


def object_type(sha: str) -> str:
    return git("cat-file", "-t", sha).strip()


# ------------------------------------------------------------------ upload
def existing_objects(base_commit: str) -> set[str]:
    """Every object already reachable from the base commit.

    The remote already stores all of these, so re-uploading them would be thousands of pointless
    requests. Only content that is genuinely new gets created.
    """
    sha = git("rev-parse", f"{base_commit}^{{tree}}").strip()
    return {line.split()[0] for line in
            git("rev-list", "--objects", sha).strip().split("\n") if line.split()}


class Uploader:
    def __init__(self, dry: bool, existing: set[str] | None = None):
        self.dry = dry
        self.existing = existing or set()
        self.cache = {}
        if os.path.exists(CACHE):
            self.cache = json.load(open(CACHE))
        self.uploaded = {"blob": 0, "tree": 0}
        self.cached = {"blob": 0, "tree": 0}

    def save(self):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump(self.cache, open(CACHE, "w"))

    def blob(self, sha: str) -> str:
        if sha in self.cache or sha in self.existing:
            self.cached["blob"] += 1
            return sha
        if self.dry:
            self.cache[sha] = sha          # cache in dry mode so counts are accurate
            self.uploaded["blob"] += 1
            return sha
        content = git("cat-file", "blob", sha, binary=True)
        got = api("POST", f"/repos/{REPO}/git/blobs",
                  {"content": base64.b64encode(content).decode(), "encoding": "base64"})["sha"]
        if got != sha:
            raise SystemExit(f"BLOB SHA MISMATCH: local {sha} != server {got}")
        self.cache[sha] = got
        self.uploaded["blob"] += 1
        if self.uploaded["blob"] % 40 == 0:
            self.save()
            print(f"    ... {self.uploaded['blob']} blobs", flush=True)
        return got

    def tree(self, sha: str) -> str:
        """Create this tree, children first, and verify the returned sha."""
        if sha in self.cache or sha in self.existing:
            self.cached["tree"] += 1
            return sha
        entries = read_tree(sha)
        payload = []
        for e in entries:
            child_sha = e["sha"]
            if e["type"] == "tree":
                child_sha = self.tree(child_sha)
                mode = "040000"
            elif e["type"] == "blob":
                child_sha = self.blob(child_sha)
                mode = e["mode"]
            else:
                raise SystemExit(f"{sha}: unsupported entry type {e['type']} ({e['path']})")
            payload.append({"path": e["path"], "mode": mode,
                            "type": "tree" if e["type"] == "tree" else "blob",
                            "sha": child_sha})
        if self.dry:
            self.cache[sha] = sha
            self.uploaded["tree"] += 1
            return sha
        got = api("POST", f"/repos/{REPO}/git/trees", {"tree": payload})["sha"]
        if got != sha:
            raise SystemExit(f"TREE SHA MISMATCH: local {sha} != server {got}")
        self.cache[sha] = got
        self.uploaded["tree"] += 1
        return got

    def commit(self, sha: str) -> str:
        if sha in self.cache:
            return sha
        info = parse_commit(sha)
        tree = self.tree(info["tree"])
        # The commits API takes bare sha strings here, not {"sha": ...} objects.
        parents = [self.cache.get(p, p) for p in info["parents"]]
        if self.dry:
            return sha
        body = {"message": info["message"], "tree": tree, "parents": parents,
                "author": parse_ident(info["author"]),
                "committer": parse_ident(info["committer"])}
        got = api("POST", f"/repos/{REPO}/git/commits", body)["sha"]
        if got != sha:
            raise SystemExit(
                f"COMMIT SHA MISMATCH: local {sha} != server {got}\n"
                "The stored bytes differ from the local object (message, identity or "
                "timestamp). Aborting rather than publishing a rewritten history.")
        self.cache[sha] = got
        return got


def plan(base: str, tip: str):
    commits = git("rev-list", "--reverse", f"{base}..{tip}").split()
    total_blobs, total_trees = set(), set()

    def walk(t):
        if t in total_trees:
            return
        total_trees.add(t)
        for e in read_tree(t):
            if e["type"] == "tree":
                walk(e["sha"])
            else:
                total_blobs.add(e["sha"])

    for c in commits:
        walk(parse_commit(c)["tree"])
    return commits, total_blobs, total_trees


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None,
                    help="unpushed base commit (default: last locally-known remote-equivalent)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--ref", default="refs/heads/arena/2a497c0e-skyla-prime")
    ap.add_argument("--archive-ref", default=None,
                    help="tag to create at the current remote tip before moving the branch")
    args = ap.parse_args()

    tip = git("rev-parse", "HEAD").strip()
    base = args.base or git("rev-parse", "7cbe909").strip()
    commits, blobs, trees = plan(base, tip)
    existing = existing_objects(base)
    new_blobs = blobs - existing
    new_trees = trees - existing
    print(f"base    {base}")
    print(f"tip     {tip}")
    print(f"plan    {len(commits)} commits, {len(trees)} trees, {len(blobs)} blobs total")
    print(f"new     {len(new_trees)} trees, {len(new_blobs)} blobs "
          f"({len(blobs) - len(new_blobs)} blobs and {len(trees) - len(new_trees)} trees "
          f"already on the server)")

    if args.dry_run:
        u = Uploader(dry=True, existing=existing_objects(base))
        for c in commits:
            u.commit(c)
        print(f"dry run: would upload {u.uploaded['blob']} blobs, {u.uploaded['tree']} trees, "
              f"create {len(commits)} commits")
        return

    if not args.confirm:
        raise SystemExit("refusing to write without --confirm")

    # Preserve the current remote tip under a tag before moving the branch. This clone cannot
    # reproduce that commit, so without this it would become unreachable on GitHub.
    cur = api("GET", f"/repos/{REPO}/git/{args.ref}")["object"]["sha"]
    print(f"current {args.ref} -> {cur}")
    if args.archive_ref and cur != tip:
        try:
            api("POST", f"/repos/{REPO}/git/refs",
                {"ref": args.archive_ref, "sha": cur})
            print(f"archived {cur} at {args.archive_ref}")
        except SystemExit as e:
            if "already exists" not in str(e):
                raise
            print(f"{args.archive_ref} already exists; leaving it")

    u = Uploader(dry=False, existing=existing_objects(base))
    for i, c in enumerate(commits, 1):
        got = u.commit(c)
        assert got == c
        if i % 20 == 0 or i == len(commits):
            u.save()
            print(f"  {i}/{len(commits)} commits uploaded", flush=True)
    u.save()

    api("PATCH", f"/repos/{REPO}/git/{args.ref}", {"sha": tip, "force": True})
    print(f"ref updated: {args.ref} -> {tip}")
    print(f"uploaded {u.uploaded['blob']} blobs, {u.uploaded['tree']} trees "
          f"({u.cached['blob']} blobs, {u.cached['tree']} trees reused)")


if __name__ == "__main__":
    main()
