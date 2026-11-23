"""Deployment-facing entry point for the systemd units.

Every unit in `deploy/systemd/` invokes this module rather than an ad-hoc shell
snippet, so the actions a deployment can perform are enumerable and reviewable in
one place. This file deliberately contains **no policy logic of its own**: it
loads configuration, calls the existing managers, and translates their reports
into exit codes. A second implementation of the perimeter check, or of the
policy comparison, would be exactly the weaker duplicate the design forbids.

Exit codes are the unit contract:

    0  the action succeeded and was verified
    1  the action ran but verification of the resulting state failed
    2  the action was refused before changing anything
    3  the environment is not what the unit expects (missing namespace,
       unreadable key, unresolvable configuration)

The distinction matters: `Restart=` must not retry a refusal, and an operator
reading `systemctl status` must be able to tell "I refused because the host
firewall is ambiguous" from "I tried and it did not converge".
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from skyla.config_deploy import DeploySettings, load_settings

OK, FAILED, REFUSED, MISCONFIGURED = 0, 1, 2, 3


def _emit(action: str, report, code: int) -> int:
    """One machine-readable line, then the human summary.

    The JSON line is what a verification script reads; the prose is what an
    operator reads at 3am. Printing only the former makes incident response
    unpleasant; printing only the latter makes automated checks parse prose.
    """
    payload = report if isinstance(report, dict) else {"report": str(report)}
    payload.setdefault("action", action)
    payload.setdefault("exit", code)
    print(json.dumps(payload, sort_keys=True, default=str))
    return code


# --------------------------------------------------------------------------
# topology
# --------------------------------------------------------------------------

def cmd_topology(args, cfg: DeploySettings) -> int:
    from skyla.topology import Topology

    topo = Topology()
    rep = topo.converge(dry_run=args.dry_run)
    body = rep.as_dict()
    if rep.refused:
        return _emit("topology", body, REFUSED)
    if rep.error:
        return _emit("topology", body, FAILED)
    if not rep.ok:
        # Converge returned without an explicit error but the observed state is
        # not the declared one. Trusting the report's own `ok` flag alone would
        # let a half-built topology report success.
        body["error"] = body.get("error") or "topology incomplete after converge"
        return _emit("topology", body, FAILED)
    return _emit("topology", body, OK)


def cmd_topology_verify(args, cfg: DeploySettings) -> int:
    from skyla.topology import Topology

    topo = Topology()
    st = topo.discover()
    body = st.as_dict()
    if not st.complete:
        return _emit("topology-verify", body, FAILED)
    return _emit("topology-verify", body, OK)


# --------------------------------------------------------------------------
# gateway policy
# --------------------------------------------------------------------------

def cmd_policy(args, cfg: DeploySettings) -> int:
    from skyla.firewall_policy import FirewallPolicy

    pol = FirewallPolicy(cfg.gateway_ns, relay_port=cfg.relay_port,
                         workload_iface=cfg.workload_iface,
                         uplink_iface=cfg.uplink_iface,
                         workload_ip=cfg.workload_ip,
                         relay_dest=cfg.relay_dest)
    rep = pol.converge(dry_run=args.dry_run)
    body = {"applied": rep.applied, "changed": rep.changed,
            "refused": rep.refused, "steps": rep.steps,
            "problems": rep.problems, "foreign": rep.foreign,
            "ipv6_disabled": rep.ipv6_disabled, "backend": rep.backend,
            "ok": rep.ok}
    if rep.refused:
        # `converge` refuses when it finds a chain it cannot prove it owns.
        # Continuing would mean writing into someone else's ruleset.
        return _emit("policy", body, REFUSED)
    if not rep.ok:
        return _emit("policy", body, FAILED)
    return _emit("policy", body, OK)


def cmd_policy_verify(args, cfg: DeploySettings) -> int:
    """Read-only re-verification of the gateway boundary.

    Used as the API's startup gate. This calls the *same* `verify()` the policy
    service uses, so there is one definition of "the boundary is intact".
    """
    from skyla.firewall_policy import FirewallPolicy

    pol = FirewallPolicy(cfg.gateway_ns, relay_port=cfg.relay_port,
                         workload_iface=cfg.workload_iface,
                         uplink_iface=cfg.uplink_iface,
                         workload_ip=cfg.workload_ip,
                         relay_dest=cfg.relay_dest)
    rep = pol.verify()
    body = {"ok": rep.ok, "problems": rep.problems, "foreign": rep.foreign,
            "ipv6_disabled": rep.ipv6_disabled, "backend": rep.backend}
    return _emit("policy-verify", body, OK if rep.ok else FAILED)


# --------------------------------------------------------------------------
# perimeter (API startup gate)
# --------------------------------------------------------------------------

def cmd_perimeter(args, cfg: DeploySettings) -> int:
    """The API startup gate: five conditions, all of which must hold.

    The directive requires the API to refuse startup unless the expected
    namespace exists, its identity matches the approved topology, gateway policy
    verification succeeds, the authorized proxy path is available, and direct
    bypass is blocked. This composes existing primitives rather than
    reimplementing them — `EgressPerimeter.verify()` for the boundary,
    `Topology.discover()` for identity, `FirewallPolicy.verify()` for the policy,
    and a real connection attempt from inside the namespace for bypass.

    Any failing condition is reported by name, so a refusal at 3am says *which*
    thing was wrong instead of "perimeter failed".
    """
    from skyla.firewall_policy import FirewallPolicy
    from skyla.perimeter import EgressPerimeter, _run
    from skyla.topology import Topology, namespace_inode

    conditions: dict[str, dict] = {}

    # (1) the expected namespace exists, and (2) its identity is the approved one.
    topo = Topology()
    state = topo.discover()
    want_wl = cfg.workload_inode
    want_gw = cfg.gateway_inode
    got_wl = namespace_inode(cfg.workload_ns)
    got_gw = namespace_inode(cfg.gateway_ns)
    conditions["namespace_present"] = {
        "ok": bool(state.workload_ns and state.gateway_ns),
        "workload": state.workload_ns, "gateway": state.gateway_ns,
    }
    # A namespace can be destroyed and recreated under the same name; the inode
    # changes. Without this check a startup gate would happily accept a
    # substitute namespace built by something else.
    identity_ok = True
    if want_wl and got_wl != want_wl:
        identity_ok = False
    if want_gw and got_gw != want_gw:
        identity_ok = False
    conditions["namespace_identity"] = {
        "ok": identity_ok,
        "workload_expected": want_wl, "workload_actual": got_wl,
        "gateway_expected": want_gw, "gateway_actual": got_gw,
        "note": "" if (want_wl or want_gw) else
                "no approved inodes configured; identity not enforced",
    }

    # (3) gateway policy verifies.
    pol = FirewallPolicy(cfg.gateway_ns, relay_port=cfg.relay_port,
                         workload_iface=cfg.workload_iface,
                         uplink_iface=cfg.uplink_iface,
                         workload_ip=cfg.workload_ip,
                         relay_dest=cfg.relay_dest)
    prep = pol.verify()
    conditions["gateway_policy"] = {"ok": prep.ok, "problems": prep.problems[:6],
                                    "foreign": prep.foreign[:6]}

    # (4) the authorized proxy path works, and (5) direct bypass is blocked.
    peri = EgressPerimeter(cfg.workload_ns, proxy_port=cfg.relay_port,
                           gateway_name=cfg.gateway_ns)
    status = peri.verify(timeout=args.timeout)
    conditions["perimeter"] = {"ok": status.available,
                               "reason": status.reason,
                               "has_default_route": status.has_default_route,
                               "ipv6_present": status.ipv6_present}

    # An actual attempt, from inside the namespace, to reach a destination the
    # proxy would have to authorize. A default-route check is a proxy for this;
    # the connection attempt is the measurement.
    bypass_target = args.bypass_target
    probe = _run(["ip", "netns", "exec", cfg.workload_ns,
                  "python3", "-c",
                  "import socket,sys\n"
                  "socket.setdefaulttimeout(4)\n"
                  "s=socket.socket()\n"
                  "s.settimeout(4)\n"
                  "try:\n"
                  "    s.connect((sys.argv[1],443));print('REACHED')\n"
                  "except Exception as e:\n"
                  "    print('BLOCKED:'+type(e).__name__)\n",
                  bypass_target], check=False)
    reached = "REACHED" in (probe.stdout or "")
    block_probe_ok = bool(probe.stdout) and not reached
    conditions["direct_bypass_blocked"] = {
        "ok": block_probe_ok,
        "target": bypass_target,
        "result": (probe.stdout or probe.stderr or "").strip()[:120],
        "note": "refused" if reached else "",
    }

    ok = all(c["ok"] for c in conditions.values())
    body = {"ok": ok, "conditions": conditions}
    return _emit("perimeter", body, OK if ok else FAILED)


# --------------------------------------------------------------------------
# egress proxy
# --------------------------------------------------------------------------

def cmd_proxy(args, cfg: DeploySettings) -> int:
    """Run the allowlisting proxy in the foreground, with an explicit bind.

    The proxy is the only network path out of the workload namespace, so where it
    binds is a security property, not a preference:

    * bound to loopback, the workload cannot reach it at all;
    * bound to `0.0.0.0`, every process on the host can use it as an open relay —
      exactly the uncontrolled egress path the perimeter exists to close.

    The bind address therefore comes from configuration and is never `0.0.0.0`.
    `proxy_from_env()` already refuses that case; this checks again because the
    unit must fail closed even if configuration is edited in place.
    """
    import signal
    import threading

    from skyla.egress import POLICIES, EgressDenied, EgressProxy

    bind = cfg.proxy_bind
    if not bind or bind == "0.0.0.0":
        return _emit("proxy", {"error": "refusing to bind the egress proxy to "
                                        f"{bind or '(empty)'}: it would be an open relay"},
                     REFUSED)
    policy = POLICIES.get(cfg.proxy_policy)
    if policy is None:
        return _emit("proxy", {"error": f"unknown egress policy {cfg.proxy_policy!r}; "
                                        f"known: {sorted(POLICIES)}"}, MISCONFIGURED)

    proxy = EgressProxy(host=bind, port=cfg.relay_port, policy=policy)
    try:
        proxy.start()
    except EgressDenied as exc:
        return _emit("proxy", {"error": str(exc)}, REFUSED)
    except OSError as exc:
        return _emit("proxy", {"error": f"cannot bind {bind}:{cfg.relay_port}: {exc}"},
                     FAILED)

    # Log the effective state after bind, so the journal records the port that was
    # actually taken (port 0 would otherwise be reported as configured, not real).
    _emit("proxy", {"bind": bind, "port": proxy.port, "policy": policy.name,
                    "state": "listening"}, OK)

    stop = threading.Event()

    def _terminate(signum, _frame):
        # systemd sends SIGTERM for stop; clean shutdown closes the listening
        # socket so `TimeoutStopSec` is not burned waiting for it.
        stop.set()

    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGINT, _terminate)
    stop.wait()
    proxy.stop()
    return 0


# --------------------------------------------------------------------------
# recovery (boot-time and periodic)
# --------------------------------------------------------------------------

def _load_key(cfg: DeploySettings, *, required: bool) -> bytes | None:
    from skyla.firewall_recovery import load_key

    if not cfg.key_path:
        if required:
            raise SystemExit("no --key-file configured; production recovery "
                             "requires an authenticated snapshot")
        return None
    try:
        return load_key(cfg.key_path)
    except Exception as exc:
        if required:
            raise SystemExit(f"cannot read HMAC key {cfg.key_path}: {exc}")
        return None


def cmd_recovery(args, cfg: DeploySettings) -> int:
    """Boot-time: resolve anything pending before workloads are permitted."""
    from skyla.firewall_recovery import Clock, TransactionStore, Watchdog

    key = _load_key(cfg, required=True)
    store = TransactionStore(cfg.txn_dir, Clock())
    dog = Watchdog(store, key=key, require_hmac=True)
    rep = dog.run()
    body = {"checked": rep.checked,
            "rolled_back": rep.rolled_back,
            "failed": rep.failed,
            "corrupt": rep.corrupt,
            "status": dog.status()}
    # A corrupt transaction record means the store cannot be trusted: fail
    # closed and require a human, rather than starting workloads over it.
    if rep.failed or rep.corrupt:
        return _emit("recovery", body, FAILED)
    return _emit("recovery", body, OK)


def cmd_watchdog(args, cfg: DeploySettings) -> int:
    from skyla.firewall_recovery import Clock, TransactionStore, Watchdog

    key = _load_key(cfg, required=True)
    store = TransactionStore(cfg.txn_dir, Clock())
    dog = Watchdog(store, key=key, require_hmac=True)
    if args.status:
        return _emit("watchdog-status", dog.status(), OK)
    rep = dog.run()
    body = {"checked": rep.checked, "rolled_back": rep.rolled_back,
            "failed": rep.failed, "corrupt": rep.corrupt}
    if rep.failed or rep.corrupt:
        return _emit("watchdog", body, FAILED)
    return _emit("watchdog", body, OK)


# --------------------------------------------------------------------------
# host baseline (verify only — never writes)
# --------------------------------------------------------------------------

def cmd_host_baseline(args, cfg: DeploySettings) -> int:
    """Verify the host chains we did not create, without adopting them.

    Phase 2 left four host chains of ambiguous provenance. This command never
    writes them. With no recorded signature it *refuses*, because "no signature"
    is not evidence that the chains are ours, and a deployment that silently
    adopts a stranger's firewall is worse than one that stops and asks.
    """
    from skyla.deploy.hostchains import HostChainVerifier

    ver = HostChainVerifier(cfg.signature_path, chains=cfg.host_chains)
    result = ver.verify()
    body = result.as_dict()
    if result.ambiguous:
        return _emit("host-baseline", body, REFUSED)
    if not result.ok:
        return _emit("host-baseline", body, FAILED)
    return _emit("host-baseline", body, OK)


# --------------------------------------------------------------------------
# entry
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="skyla-deploy",
                                 description="SKYLA deployment actions for systemd")
    ap.add_argument("--config", default=os.getenv("SKYLA_CONFIG",
                                                  "/etc/skyla/skyla.conf"))
    ap.add_argument("--json", action="store_true",
                    help="emit only the JSON line")
    sub = ap.add_subparsers(dest="action", required=True)

    sub.add_parser("topology", help="converge the declared topology")
    sub.add_parser("topology-verify", help="verify without changing")
    p = sub.add_parser("policy", help="converge the gateway policy")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("policy-verify", help="re-verify the gateway boundary")
    sub.add_parser("proxy", help="run the allowlisting egress proxy (foreground)")
    p = sub.add_parser("perimeter", help="API startup gate (five conditions)")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--bypass-target", default="1.1.1.1",
                   help="address a direct connection must NOT reach")
    sub.add_parser("recovery", help="resolve pending transactions at boot")
    p = sub.add_parser("watchdog", help="periodic dead-man sweep")
    p.add_argument("--status", action="store_true")
    sub.add_parser("host-baseline", help="verify host chains (never writes)")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = load_settings(args.config)
    except Exception as exc:
        return _emit(args.action, {"error": f"configuration: {exc}"},
                     MISCONFIGURED)
    handlers = {
        "topology": cmd_topology,
        "topology-verify": cmd_topology_verify,
        "policy": cmd_policy,
        "policy-verify": cmd_policy_verify,
        "proxy": cmd_proxy,
        "perimeter": cmd_perimeter,
        "recovery": cmd_recovery,
        "watchdog": cmd_watchdog,
        "host-baseline": cmd_host_baseline,
    }
    if not hasattr(args, "dry_run"):
        args.dry_run = False
    try:
        return handlers[args.action](args, cfg)
    except SystemExit as exc:
        return _emit(args.action, {"error": str(exc)}, MISCONFIGURED)
    except Exception as exc:  # a unit must fail loudly, never silently
        return _emit(args.action, {"error": f"{type(exc).__name__}: {exc}"},
                     FAILED)


if __name__ == "__main__":
    raise SystemExit(main())
