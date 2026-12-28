"""Deployment configuration: one file, no environment variables.

The previous deployment assembled its configuration from `/tmp/env4`, a shell
profile and an interactive session. None of those exist for a systemd unit, and
a unit that silently runs with different settings than the operator tested is a
deployment defect. This module reads a single root-owned file and validates it
strictly.

The file format is deliberately boring: `key = value`, `#` comments. No
interpolation, no includes, no environment expansion — each of those is a way for
a unit to end up configured by something other than the file on disk.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# Paths here are the persistent layout. They are defaults so a disposable VM can
# override them for a test install, but a production unit uses them unchanged.
# Interface and address defaults are imported from the modules that own them
# rather than restated as literals. A copy would drift, and a deployment
# configured from a stale copy is the class of bug this file exists to prevent.
def _topology_defaults() -> dict[str, str]:
    from skyla import perimeter, topology
    return {
        "workload_namespace": perimeter._DEFAULT_NS,
        "gateway_namespace": perimeter._GATEWAY_NS,
        "relay_port": str(topology.__dict__.get("DEFAULT_RELAY_PORT", 8155)),
        # In the gateway namespace the policy sees the workload-side link as its
        # input and the host-side link as its uplink.
        "workload_iface": topology.WL_PEER,
        "uplink_iface": topology.GW_PEER,
        "workload_ip": perimeter._WL_IP,
        # The relay is reached at the host's end of the gateway link (10.201.0.1),
        # which is inside private space; the policy must permit it before its
        # private-destination DROP.
        "relay_dest": perimeter._HOST_SIDE_OF_GW,
        # The proxy must bind the gateway's host-side address. Loopback is
        # unreachable from the workload namespace; 0.0.0.0 is an open relay.
        "proxy_bind": perimeter._GW_SIDE_OF_HOST,
        "proxy_policy": "deny-all",
        # Approved namespace identities, recorded at converge time. Empty means
        # "not yet recorded" -- the gate reports that identity was not enforced
        # rather than silently passing.
        "workload_inode": "",
        "gateway_inode": "",
    }


DEFAULTS = {**_topology_defaults(),
    "snapshot_key_path": "/etc/skyla/secrets/snapshot.key",
    "transaction_dir": "/var/lib/skyla/firewall-transactions",
    "snapshot_dir": "/var/lib/skyla/firewall-snapshots",
    "lock_dir": "/run/skyla/locks",
    "host_chain_signatures": "/etc/skyla/host-chains.sig",
    "host_chains": "SKYLA-EGRESS,SKYLA-FWD,SKYLA-GW-IN,SKYLA-GW-NAT",
}

_REQUIRED = {"workload_namespace", "gateway_namespace", "relay_port"}


@dataclass
class DeploySettings:
    workload_ns: str
    gateway_ns: str
    relay_port: int
    workload_iface: str
    uplink_iface: str
    workload_ip: str
    relay_dest: str
    key_path: str
    txn_dir: str
    snapshot_dir: str
    lock_dir: str
    signature_path: str
    proxy_bind: str = ""
    proxy_policy: str = "deny-all"
    workload_inode: int = 0
    gateway_inode: int = 0
    host_chains: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "workload_namespace": self.workload_ns,
            "gateway_namespace": self.gateway_ns,
            "relay_port": self.relay_port,
            # The key *path* is reported; the key itself is never read here and
            # never printed. Reporting the path lets an operator confirm the unit
            # loaded the file they expect.
            "snapshot_key_path": self.key_path,
            "transaction_dir": self.txn_dir,
            "lock_dir": self.lock_dir,
        }


def _int_or_zero(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse(text: str) -> dict[str, str]:
    values = dict(DEFAULTS)
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"line {lineno}: expected 'key = value', got {raw!r}")
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if not key:
            raise ValueError(f"line {lineno}: empty key")
        if key not in DEFAULTS:
            # An unknown key is a typo or a stale file, and silently ignoring it
            # means the operator believes a setting took effect when it did not.
            raise ValueError(f"line {lineno}: unknown setting {key!r}")
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        values[key] = val
    return values


def load_settings(path: str | Path) -> DeploySettings:
    p = Path(path)
    if not p.exists():
        # Units must not invent configuration. A missing file is a refusal, not
        # a prompt to fall back to defaults that were never reviewed.
        raise FileNotFoundError(f"configuration file {p} does not exist")
    text = p.read_text(encoding="utf-8")
    v = parse(text)

    missing = [k for k in _REQUIRED if not v.get(k)]
    if missing:
        raise ValueError(f"missing required settings: {', '.join(sorted(missing))}")

    try:
        port = int(v["relay_port"])
    except ValueError:
        raise ValueError(f"relay_port must be an integer, got {v['relay_port']!r}")
    if not (1 <= port <= 65535):
        raise ValueError(f"relay_port {port} out of range")

    chains = [c.strip() for c in v["host_chains"].split(",") if c.strip()]
    if not chains:
        raise ValueError("host_chains must name at least one chain")

    key_path = v["snapshot_key_path"]
    if key_path and not Path(key_path).is_absolute():
        # A relative key path resolves against the unit's WorkingDirectory, which
        # differs per unit. That is how the key "disappears" in production.
        raise ValueError(f"snapshot_key_path must be absolute, got {key_path!r}")

    return DeploySettings(
        workload_ns=v["workload_namespace"],
        gateway_ns=v["gateway_namespace"],
        relay_port=port,
        workload_iface=v["workload_iface"],
        uplink_iface=v["uplink_iface"],
        workload_ip=v["workload_ip"],
        relay_dest=v["relay_dest"],
        key_path=key_path,
        txn_dir=v["transaction_dir"],
        snapshot_dir=v["snapshot_dir"],
        lock_dir=v["lock_dir"],
        signature_path=v["host_chain_signatures"],
        proxy_bind=v["proxy_bind"],
        proxy_policy=v["proxy_policy"],
        workload_inode=_int_or_zero(v["workload_inode"]),
        gateway_inode=_int_or_zero(v["gateway_inode"]),
        host_chains=chains,
    )
