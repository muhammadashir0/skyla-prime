# M23 — Preflight and Publication Recovery

## Repository state at M23 start

| item | value |
|---|---|
| branch | `arena/2a497c0e-skyla-prime` |
| HEAD | `69232d42120f0d51165cfb06080807b2952f7122` |
| HEAD tree | `f2618e5799b935ebe459d4762697b4e47b91ad33` |
| working tree | clean |
| `git fsck` | no errors |
| object store | 761 loose objects, 50.70 MiB pack |

Both M22 commits named in the brief exist and are correctly parented:

```
69232d4  M22: record that the push failed; do not claim a publish that did not happen
e415bd2  M22: context scaling rejected; an order-5 n-gram beats every model here
4762d21  M22: sequence-construction audit, and a batching bug that was real but small
7cbe909  M21: six times the parameters buys 0.21 bits, so shape is not the lever
```

`e415bd2^` = `4762d21`, `69232d4^` = `e415bd2`. Neither is a rewrite or a re-parent.

## Publication status: NOT PUBLISHED — verified against the remote, not assumed

The remote was queried through the GitHub API, which is reachable from this sandbox:

```
GET /repos/muhammadashir0/skyla-prime/branches/arena/2a497c0e-skyla-prime
  -> commit 0512758dfdfec2588dd48b2b1b6dfd30499c8247
  -> tree   de1c4eca52584786e0b3b59d5c973588a5e808bc
```

`0512758d` / tree `de1c4eca` is **M21**, not M22. Local `7cbe909` has tree `de1c4eca…`,
matching the remote exactly, so the remote is at the M21 tip and **all three M22 commits
(and everything after) exist only in the local checkout.**

### The synchronisation blocker, precisely

| check | result |
|---|---|
| DNS for `github.com` | resolves to `48.202.10.80` |
| TCP connect to `github.com:443` | **refused / times out** (~130 s per attempt) |
| HTTPS to `api.github.com` | **200 OK** |
| `git ls-remote origin` | no refs returned |
| `git push origin arena/...` | `Failed to connect to github.com port 443` — 4 attempts |
| `gh auth status` | logged in as `muhammadashir0`; token present |

So authentication is intact and the *API* host is proxied, while the *git* host is blocked.
The blocker is network egress to `github.com:443`, not credentials and not permissions.
Per the brief, I did not weaken or reconfigure any firewall, proxy or transport to work
around it.

### Path available but NOT taken

The GitHub API is reachable and authenticated, so the commits *could* in principle be
published by creating git objects through the REST API. I have not done that, because:

- the brief says publication must go through **the existing authorized GitHub connection**
  and must be **independently verified afterwards** — an API-mediated reconstruction is a
  different mechanism, and verifying "the remote tree equals my local tree" would then be
  circular (I would be comparing against objects I built);
- a partial or subtly different object graph pushed by hand is worse than an honest
  "unpublished", because the next milestone would inherit an unverifiable history.

**Recommendation:** retry `git push origin arena/2a497c0e-skyla-prime` once egress to
`github.com:443` is restored, then verify with
`gh api repos/muhammadashir0/skyla-prime/branches/arena%2F2a497c0e-skyla-prime --jq .commit.sha`
and compare the tree against `git rev-parse HEAD^{tree}`. Until that succeeds, the correct
status is **unpublished**, and no claim of publication is made anywhere in these documents.

## M22 research artifacts

Preserved untouched. `docs/m22/` (11 files: decision report, context-scaling report,
sequence-construction report, and 8 measurement JSONs) and `tests/m22/` (3 files, 14 tests)
are byte-identical to the state M22 published locally. No M22 file was modified during M23.

The M22 measurement outputs survive under `/tmp/m22/` (curves, both seeds' final
checkpoints, generation samples, audits). `/tmp` is not persistent across environments, so
anything still needed has been copied into `docs/m23/` as evidence.

## Repo integrity checks performed

- `git fsck --no-dangling`: clean
- `git status --short`: clean at start and end
- `git rev-parse HEAD^{tree}` compared with the remote tree to establish the publication gap
- No weight blobs staged at any point (`git status` filtered for `.f64`)
