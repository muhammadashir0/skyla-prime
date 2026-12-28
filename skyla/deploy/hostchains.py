"""Host-chain verification without adoption.

Phase 2 left four host chains whose provenance could not be proven: they were
found, not created, and their contents include rules this project would not have
written (a `--dport 22` ACCEPT, an ACCEPT to the cloud metadata address). They may
be ours from an earlier script, or they may be someone else's. Either way the
deployment must not silently adopt or overwrite them.

This module therefore has exactly one job: decide, from recorded signatures,
whether each chain is (a) provably the one that was recorded, (b) absent, or
(c) present but *different from anything recorded* — which is reported as
ambiguous and refused.

It reuses `firewall_recovery.capture()` for reading the kernel and computing
chain state. A separate implementation here would drift from the one the recovery
path trusts, and two definitions of "what this chain is" is how a restore comes
to disagree with a verifier.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from skyla.firewall_recovery import capture


@dataclass
class ChainCheck:
    name: str
    present: bool
    state: str          # "verified" | "absent" | "ambiguous"
    detail: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "present": self.present,
                "state": self.state, "detail": self.detail}


@dataclass
class BaselineResult:
    chains: list[ChainCheck] = field(default_factory=list)
    signature_source: str = ""
    note: str = ""

    @property
    def ambiguous(self) -> bool:
        return any(c.state == "ambiguous" for c in self.chains)

    @property
    def ok(self) -> bool:
        # Every chain must be either verifiably ours, or absent. "Ambiguous"
        # is handled separately so the exit code can distinguish refusal from
        # failure: a refusal needs an administrator, a failure needs a fix.
        return bool(self.chains) and not self.ambiguous

    def as_dict(self) -> dict:
        return {"ok": self.ok, "ambiguous": self.ambiguous,
                "signature_source": self.signature_source,
                "note": self.note,
                "chains": [c.as_dict() for c in self.chains]}


class HostChainVerifier:
    """Compares live host chains against deliberately recorded signatures."""

    def __init__(self, signature_path: str | Path, *, chains: list[str],
                 scope: str = "host", ns: str = "",
                 tables: tuple[str, ...] = ("filter", "nat")) -> None:
        self.signature_path = Path(signature_path)
        self.chains = list(chains)
        self.scope = scope
        self.ns = ns
        # Both tables by default. `SKYLA-GW-NAT` lives in the nat table, so a
        # filter-only read reports it "absent" and a chain that is present but
        # modified would silently pass. Measured on the host: GW-NAT is in nat,
        # the other three are in filter.
        self.tables = tuple(tables)

    def _load_signatures(self) -> dict[str, dict]:
        if not self.signature_path.exists():
            return {}
        try:
            data = json.loads(self.signature_path.read_text(encoding="utf-8"))
        except Exception:
            # A corrupt signature file must not be read as "no signatures", which
            # would make every chain ambiguous; and it must not be read as
            # "matches". Either way it is unusable — signal it as empty values so
            # each chain is reported ambiguous.
            return {}
        if not isinstance(data, dict):
            return {}
        return data

    def _capture(self):
        """Read current state using the same code path recovery trusts."""
        return capture(scope=self.scope, ns=self.ns,
                       tables=self.tables,
                       managed_chains=(), owner_marker="",
                       note="host baseline verification")

    def verify(self) -> BaselineResult:
        sigs = self._load_signatures()
        result = BaselineResult(signature_source=str(self.signature_path))

        try:
            snap = self._capture()
        except Exception as exc:
            result.note = f"cannot read host firewall state: {exc}"
            for name in self.chains:
                result.chains.append(
                    ChainCheck(name, False, "ambiguous",
                               "kernel state unreadable — cannot verify"))
            return result

        live = {c.name: c for c in snap.chains}

        for name in self.chains:
            chain = live.get(name)
            if chain is None:
                result.chains.append(
                    ChainCheck(name, False, "absent",
                               f"not present in tables {list(self.tables)}"))
                continue

            # Reconstruct the exact content the signature covers, so the
            # comparison is on the same canonical form recovery would restore.
            # `ChainRecord` carries the ordered canonical rule text. Built-in
            # chain policies live on the snapshot, not per chain; these are user
            # chains, so content is exactly the rule list.
            content = {"name": chain.name, "rules": list(chain.rules)}
            recorded = sigs.get(name)
            if not recorded:
                result.chains.append(ChainCheck(
                    name, True, "ambiguous",
                    "chain exists but no signature is recorded for it; "
                    "refusing to adopt rules this deployment did not author"))
                continue

            if recorded.get("content") == content:
                result.chains.append(ChainCheck(
                    name, True, "verified",
                    f"matches recorded signature ({recorded.get('recorded_at', 'no date')})"))
            else:
                result.chains.append(ChainCheck(
                    name, True, "ambiguous",
                    "chain content differs from the recorded signature; "
                    "something else has modified it"))
        return result


def record_signatures(path: str | Path, *, chains: list[str],
                      note: str = "") -> BaselineResult:
    """Write signatures for the current chain contents.

    This is the explicit migration step. It is deliberately a separate function
    from `verify()` and is never called by a unit: a deployment cannot adopt a
    chain it merely happened to find while starting.
    """
    import time

    ver = HostChainVerifier(path, chains=chains)
    snap = ver._capture()
    live = {c.name: c for c in snap.chains}
    data: dict[str, dict] = {}
    if Path(path).exists():
        try:
            loaded = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    result = BaselineResult(signature_source=str(path))
    for name in chains:
        chain = live.get(name)
        if chain is None:
            result.chains.append(ChainCheck(name, False, "absent", "nothing to record"))
            continue
        data[name] = {
            "content": {"name": chain.name, "rules": list(chain.rules)},
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "note": note,
        }
        result.chains.append(ChainCheck(name, True, "verified", "recorded"))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
    return result
