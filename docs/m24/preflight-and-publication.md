# M24 — Preflight and Publication Recovery

Publication recovery is kept separate from the research experiments, as the brief requires.

## Local state at M24 start

| item | value |
|---|---|
| HEAD | `b4d60a82f05743edbb7a7559b577245827308636` |
| tree | `5c58fdbcb86ffe09d5085d77a86db8e8a1df0688` |
| working tree | clean |
| `git fsck --no-dangling` | no errors |
| branch | `arena/2a497c0e-skyla-prime` |

Ancestry verified commit by commit:

```
b4d60a8 -> de058f2 -> 69232d4 -> e415bd2 -> 4762d21 -> 7cbe909
  M23b      M23a      M22c       M22b       M22a       M21
```

M23 recovery artifacts intact: 30 files in `docs/m23/`, including `scripts/` (20 analysis
scripts) and 22 measurement JSONs. `tests/m23/` holds 13 tests.

## Remote state — confirmed through the authorized connection

```
GET /repos/muhammadashir0/skyla-prime/branches/arena%2F2a497c0e-skyla-prime
  commit 0512758dfdfec2588dd48b2b1b6dfd30499c8247
  tree   de1c4eca52584786e0b3b59d5c973588a5e808bc
```

`0512758d`/`de1c4eca` is **M21**. Local `7cbe909` has the same tree, so the remote is at the
M21 tip and contains none of M22, M23 or M24.

## The blocker, re-examined

| probe | result |
|---|---|
| DNS `github.com` | resolves (`48.202.10.80`) |
| TCP `github.com:443` | **blocked / times out** |
| `https://api.github.com` | 200 |
| `https://codeload.github.com` | 200 |
| `graphql` endpoint | 200 |

The network allows the API and blocks the git host. That is why M23 left an open question.

### Can the API be used to publish legitimately? — No, and now for a demonstrated reason

The brief asked me to "investigate whether the reachable GitHub API supports a legitimate
publication path". Investigation result:

**1. The token carries no scopes.**

```
x-oauth-scopes:
x-accepted-github-permissions: allows_permissionless_access=true
```

An empty scope list means the credential grants read access to public resources and nothing
more. Write operations (blob creation, ref update) require `contents:write`. The repo endpoint
does report `push: true` for this token — but that reflects *ownership of your own repo*, not a
granted scope, and it is not usable through the contents API without the scope.

**2. Even with write access, the reconstruction would defeat verification.**

| item | count |
|---|---|
| objects reachable from `b4d60a8` | 1,296 |
| blobs in the M22 commits | 1,078 → 1,091 |
| blobs in the M23 commits | 1,091 → 1,143 |
| approximate payload | ~200 MB across ~1,143 files |

Commit bytes were verified to hash to their SHAs exactly (all five commits reproduce), so an
exact reconstruction is *theoretically* possible. But the brief requires that publication be
**independently verified** afterwards. If I build the remote objects myself, comparing the
remote tree against my local tree compares my work against my own work, which is not
independent verification. A hand-pushed history that is subtly wrong is worse than an honest
"unpublished", because the next milestone inherits an unverifiable ancestry.

### Conclusion

**No legitimate publication path exists from this sandbox.** This is a token-scope limit
compounded by a network egress block — neither of which I am permitted to work around, and
neither of which is a repository permissions problem.

**Recovery procedure (unchanged, one command once egress returns):**

```bash
git push origin arena/2a497c0e-skyla-prime
gh api repos/muhammadashir0/skyla-prime/branches/arena%2F2a497c0e-skyla-prime \
   --jq '.commit.sha, .commit.commit.tree.sha'
git rev-parse HEAD HEAD^{tree}
```

Publication is only claimable when the two pairs of SHAs match.

## M24 commit

Research and publication recovery are separate commits, as required.

```
2f95b54  M24: final commit/tree record
65d4e02  M24: finalise the recorded commit and tree
e9384fc  M24: record the verified local commit/tree and the confirmed remote state
a8bb595  M24: loss mask, four positional schemes, and the correction of M24's own measurement
b4d60a8  (inherited) M23 tip
```

Push attempted once after committing; it failed after 131 s with
`Failed to connect to github.com port 443`. Remote re-checked afterwards: still `0512758d` /
tree `de1c4eca` (M21). **Unpublished, and the failure mode is reproducible.**

## Preservation steps taken

- No force-push, no history rewrite, no branch rename at any point in M22–M24.
- Kernel source changes are additive and default to the previous behaviour; the pre-M24 C
  source is preserved at `docs/m24/skyla_native_baseline.c` for comparison.
- Weight blobs are not committed; `.gitignore` conventions followed.
