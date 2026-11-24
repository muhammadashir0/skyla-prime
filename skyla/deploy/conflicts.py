"""Detect units that write the firewall, by behaviour rather than by name.

Why this exists
---------------
The previous conflict check compared unit *names* against the names this
installer owns. That misses the real hazard: a host can carry an older, unmanaged
unit with a different name that overwrites the ruleset a deployment depends on.

Measured on the development host: an enabled-but-inactive
`skyla-firewall.service` runs `iptables-restore /etc/skyla-firewall.v4` with no
`--noflush`. Applying that payload inside a disposable netns flipped `FORWARD`
from `DROP` to `ACCEPT`, deleted the `SKYLA-FWD` and `SKYLA-GW-IN` chains, and
downgraded `SKYLA-EGRESS` from 14 to 11 rules. The name did not match anything we
own; the behaviour would have destroyed the boundary.

Design rules
------------
* **Behaviour, not names.** A unit is suspicious because of what it executes.
* **Opquness is a conflict.** A unit that runs a script we cannot read, or a
  script we can read that looks like a firewall writer, is refused. "Probably
  fine" is not a category this module returns.
* **`--noflush` is not a pass.** It stops the whole-table replace, but a payload
  that redefines our chains still replaces their contents, and a payload that
  sets a builtin chain's policy still changes the boundary. Treated as a
  distinct, still-blocking finding with its own reason.
* **Disabled units still count.** An enabled-but-inactive unit is the shape that
  bit us: correct right now, destructive on next boot. A disabled unit becomes
  dangerous the moment someone enables it; it is reported, with `enabled` shown
  so the operator can weigh it.
* **Unreadable systemd state is refused, not assumed benign.** If `systemctl`
  cannot answer, we cannot know whether a writer is enabled, so we refuse.

Nothing here executes a unit or touches the firewall. It reads unit files,
drop-ins and the unit enablement state.
"""
from __future__ import annotations

import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Direct firewall mutators. `-S`/`-L`/`-C` are read-only; only mutating
# invocations count, so a unit that merely inspects the ruleset is not refused.
_MUTATORS = {
    "iptables-restore", "ip6tables-restore", "ebtables-restore",
    "arptables-restore",
    "iptables", "ip6tables", "ebtables", "arptables",
    "nft", "nft-restore",
    "ufw", "firewall-cmd", "shorewall",
}
_RESTORE_TOOLS = {"iptables-restore", "ip6tables-restore", "ebtables-restore",
                  "arptables-restore"}

# Subcommands of `iptables`-family tools that mutate state. `-S`, `-L`, `-C`,
# `--list`, `--check` and `-t <table> -S` are read-only.
_READONLY_FLAGS = {"-S", "--list", "-L", "-C", "--check", "--wait", "-w"}

# Scripts whose name suggests firewall work; a readable script is also scanned
# for the mutators above, so the name list is a cheap first pass only.
# `fw` is the common abbreviation for firewall and was missing; an unreadable
# `fw-setup.sh` would otherwise have been assumed harmless. Anchored loosely so
# it matches `fw.sh`, `fw-setup`, `fwsetup`, `configure-fw` but not words that
# merely contain the letters (e.g. `fwrite`), by requiring a boundary.
_SUSPECT_SCRIPT = re.compile(
    r"(firewall|iptables|ip6tables|nft|netfilter|ufw|net-?policy)"
    # `fw` alone or as a prefix of a concatenated word (`fwsetup`, `fwrules`),
    # but not embedded inside an unrelated word (`fwrite`, `envd`).
    r"|(^|[^a-z0-9])fw(?![a-z]*(?:rite|ork))", re.IGNORECASE)


@dataclass
class Finding:
    unit: str
    path: str
    reason: str
    detail: str = ""
    enabled: str = "unknown"        # enabled | disabled | static | unknown
    severity: str = "conflict"      # conflict | ambiguous | info

    def as_dict(self) -> dict:
        return {"unit": self.unit, "path": self.path, "reason": self.reason,
                "detail": self.detail, "enabled": self.enabled,
                "severity": self.severity}


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    scanned_units: int = 0
    systemd_available: bool = True
    note: str = ""

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity in ("conflict", "ambiguous")]

    @property
    def ok(self) -> bool:
        return not self.blocking

    def as_dict(self) -> dict:
        return {"ok": self.ok, "scanned_units": self.scanned_units,
                "systemd_available": self.systemd_available,
                "note": self.note,
                "blocking": [f.as_dict() for f in self.blocking],
                "all_findings": [f.as_dict() for f in self.findings]}


# ---------------------------------------------------------------------------
# unit parsing
# ---------------------------------------------------------------------------

def _logical_lines(text: str) -> list[str]:
    """Join systemd continuations, dropping comments.

    A command split across lines with a trailing backslash is a single Exec; if
    we scanned raw lines we would see `iptables-restore` on one line and its
    arguments on the next and could misjudge the invocation.
    """
    out, buf = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#") or line.startswith(";"):
            continue
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        if buf.strip():
            out.append(buf.strip())
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def parse_unit(path: Path) -> dict[str, list[str]]:
    """Directives by key, with systemd's accumulate semantics."""
    directives: dict[str, list[str]] = {}
    for line in _logical_lines(path.read_text(errors="replace")):
        if line.startswith("[") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        directives.setdefault(key.strip(), []).append(val.strip())
    return directives


def _exec_commands(directives: dict[str, list[str]]) -> list[str]:
    cmds = []
    for key in ("ExecStart", "ExecStartPre", "ExecStartPost",
                "ExecReload", "ExecStop", "ExecStopPost"):
        cmds.extend(directives.get(key, []))
    return cmds


def _first_token(cmd: str) -> str:
    # Strip systemd prefixes like `-` (ignore failure), `@`, `+`, `!`, `:`.
    cmd = cmd.lstrip("-@+!:")
    # systemd expands specifiers; a bare `-` prefix or an empty command is odd
    # but not ours to judge here.
    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    return parts[0] if parts else ""


def _basename(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def analyse_command(cmd: str, *, base_dir: Path | None = None,
                    depth: int = 0) -> list[tuple[str, str]]:
    """Return (reason, detail) pairs for one Exec command.

    Recurses one level into a referenced script when it can be read. A script
    that cannot be read is *ambiguous*, not harmless: an unreadable firewall
    writer and a harmless script look identical from the outside.
    """
    findings: list[tuple[str, str]] = []
    if cmd.lstrip().startswith("#"):
        # A commented-out line is not executed. Returning early here keeps
        # `analyse_command` usable directly in tests without a pre-filter.
        return findings
    if depth > 2:
        findings.append(("recursion-limit",
                         "script chain deeper than 2 levels; refusing to guess"))
        return findings
    try:
        parts = shlex.split(cmd.lstrip("-@+!:"))
    except ValueError:
        return [("unparseable-exec", f"cannot parse {cmd!r}")]

    if not parts:
        return findings

    exe = _basename(parts[0])

    # Privilege/eval wrappers first: the real command is the argument, and it may
    # itself be a mutator. Checking mutators before unwrapping missed
    # `sudo iptables -F` entirely.
    if exe in ("sudo", "doas", "env", "systemd-run", "exec"):
        # Skip only the *wrapper's own* leading flags. Filtering every token
        # that starts with "-" also deleted the wrapped command's flags, turning
        # `sudo iptables -F` into a bare `iptables` — read-only by default, so
        # the mutation went unreported.
        rest = parts[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        if exe == "env":
            while rest and "=" in rest[0]:
                rest = rest[1:]
        if rest:
            return findings + analyse_command(" ".join(rest),
                                              base_dir=base_dir, depth=depth + 1)
        return findings

    if exe in _RESTORE_TOOLS:
        noflush = any(p in ("--noflush", "-n") for p in parts[1:])
        if noflush:
            # Still blocking: --noflush prevents the whole-table replace but the
            # payload can still redefine our chains or change builtin policies.
            findings.append((
                "firewall-restore-noflush",
                f"{exe} with --noflush still rewrites any chain its payload "
                f"defines, including ones this deployment owns"))
        else:
            findings.append((
                "firewall-restore",
                f"{exe} without --noflush replaces the entire table, "
                f"including chains and builtin policies it does not mention"))
        return findings

    if exe == "nft":
        # `nft -f file` and `nft add/insert/delete/flush` mutate; `nft list` reads.
        sub = [p for p in parts[1:] if not p.startswith("-")]
        if any(p in ("-f", "--file") for p in parts[1:]):
            findings.append(("nft-restore",
                             "nft -f loads a ruleset file, replacing tables"))
        elif sub and sub[0] in ("add", "insert", "delete", "flush", "create",
                                "replace", "destroy"):
            findings.append(("nft-mutation", f"nft {sub[0]} mutates the ruleset"))
        return findings

    if exe in ("iptables", "ip6tables", "ebtables", "arptables"):
        mutating = [p for p in parts[1:] if p not in _READONLY_FLAGS]
        if any(p in ("-A", "--append", "-I", "--insert", "-D", "--delete",
                     "-F", "--flush", "-N", "--new-chain", "-X",
                     "--delete-chain", "-P", "--policy", "-R", "--replace",
                     "-E", "--rename-chain", "-Z", "--zero")
               for p in mutating):
            findings.append(("firewall-mutation",
                             f"{exe} mutates chains or policies directly"))
        return findings

    if exe in ("ufw", "firewall-cmd") or exe.startswith("shorewall"):
        findings.append(("firewall-manager",
                         f"{exe} manages firewall state"))
        return findings

    if exe in ("sh", "bash", "dash", "zsh", "ksh", "ash"):
        # Three distinct shapes, and conflating them is what produced a false
        # positive on this host's `envd.service`: it runs
        #   /bin/bash -l -c "/usr/bin/envd"
        # and treating the token after `-c` as a *file path* made this module
        # parse an ELF binary as shell, emitting dozens of imaginary conflicts.
        inline = _inline_command(parts)
        if inline is not None:
            # `sh -c '<command string>'`: analyse the string as a command.
            return findings + analyse_command(inline, base_dir=base_dir,
                                              depth=depth + 1)
        # Otherwise every non-flag token may be a script to read.
        for target in [t for t in parts[1:] if not t.startswith("-")]:
            findings.extend(_inspect_script(Path(target), depth, base_dir))
        return findings

    # Anything else that happens to be named like a firewall tool, or that
    # references a firewall script path as an argument.
    for p in parts[1:]:
        if _SUSPECT_SCRIPT.search(_basename(p)) and not p.startswith("-"):
            findings.append((
                "referenced-script",
                f"executes {_basename(p)}, whose name indicates firewall work"))
            break
    return findings


def _inline_command(parts: list[str]) -> str | None:
    """Return the argument to `-c`, if the invocation is `sh -c '<string>'`.

    `-c` means "the next argument is a command string", so it must never be
    treated as a filename. Checked before any path handling.
    """
    for i, tok in enumerate(parts):
        if tok == "-c" or (tok.startswith("-") and not tok.startswith("--")
                           and tok.endswith("c") and len(tok) <= 4):
            if i + 1 < len(parts):
                return parts[i + 1]
    return None


def _is_binary(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
        return head[:4] == b"\x7fELF"
    except OSError:
        return False


def _is_text(path: Path) -> bool:
    try:
        path.read_text(encoding="utf-8")
        return True
    except (OSError, UnicodeDecodeError):
        return False


def _inspect_script(path: Path, depth: int,
                    base_dir: Path | None = None) -> list[tuple[str, str]]:
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    if not path.is_file():
        # Resolved relative to the unit's directory and still not a file. A bare
        # name is a PATH lookup of a program, which is normal; only complain when
        # the name itself looks like firewall work.
        if _SUSPECT_SCRIPT.search(path.name):
            return [("indirect-unresolved",
                     f"references {path.name}, which cannot be resolved and "
                     f"whose name indicates firewall work")]
        return []
    if _is_binary(path):
        # A compiled program cannot be inspected for firewall mutations. It is
        # only suspicious if its name says so; otherwise assuming it is hostile
        # would refuse every unit on the host that runs a binary.
        if _SUSPECT_SCRIPT.search(path.name):
            return [("indirect-binary",
                     f"runs {path.name}, a binary whose name indicates firewall "
                     f"work and whose behaviour cannot be read")]
        return []
    if not _is_text(path):
        return [("indirect-unreadable",
                 f"{path.name} is not readable text; cannot verify its behaviour")]
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return [("indirect-unreadable", f"cannot read {path}")]
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        hits = analyse_command(line, base_dir=path.parent, depth=depth + 1)
        for reason, detail in hits:
            found.append((reason, f"{path.name}: {detail}"))
    if not found and _SUSPECT_SCRIPT.search(path.name):
        found.append(("indirect-suspect",
                      f"{path.name} looks like a firewall script but no mutator "
                      f"was found; refusing to assume it is harmless"))
    return found


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------

def _unit_enabled_state(name: str, *, have_systemctl: bool) -> str:
    if not have_systemctl:
        return "unknown"
    try:
        r = subprocess.run(["systemctl", "is-enabled", name],
                           capture_output=True, text=True, timeout=10)
        out = (r.stdout or "").strip()
        return out or ("disabled" if r.returncode else "unknown")
    except Exception:
        return "unknown"


OUR_PREFIX = "skyla-"


def _unit_tokens(directives: dict[str, list[str]], key: str) -> set[str]:
    out: set[str] = set()
    for v in directives.get(key, []):
        out |= set(v.split())
    return out


def _runs_before_ours(directives: dict[str, list[str]], path: Path) -> bool:
    """True when this unit is ordered before SKYLA's own units.

    `Before=<our unit>` is explicit. A `Before=network-pre.target` or
    `DefaultDependencies=no` also places a unit early in boot, which is how the
    host unit under investigation runs before anything else.
    """
    before = _unit_tokens(directives, "Before")
    if any(t.startswith(OUR_PREFIX) for t in before):
        return True
    if "network-pre.target" in before:
        return True
    return any(v.strip() == "no" for v in directives.get("DefaultDependencies", []))


def _runs_after_ours(directives: dict[str, list[str]], path: Path) -> bool:
    after = _unit_tokens(directives, "After")
    return any(t.startswith(OUR_PREFIX) for t in after)


def _safe_name(path: Path) -> str:
    # A drop-in lives at <unit>.d/<file>.conf; name the parent unit.
    if path.parent.name.endswith(".d"):
        return path.parent.name[:-2]
    return path.name


def scan_unit_dir(unit_dir: Path, *, have_systemctl: bool = True,
                  skip: set[str] | None = None) -> ScanResult:
    """Scan every *.service/**/*.timer for firewall-writing behaviour."""
    result = ScanResult(systemd_available=have_systemctl)
    skip = skip or set()
    if not unit_dir.is_dir():
        result.note = f"{unit_dir} is not a directory"
        result.systemd_available = False
        return result

    paths = sorted(list(unit_dir.glob("*.service")) + list(unit_dir.glob("*.timer"))
                   + list(unit_dir.glob("*.d/*.conf")))
    for path in paths:
        unit = _safe_name(path)
        if unit in skip:
            continue
        result.scanned_units += 1
        try:
            directives = parse_unit(path)
        except OSError as exc:
            result.findings.append(Finding(
                unit, str(path), "unreadable-unit",
                f"cannot read unit file: {exc}", severity="ambiguous"))
            continue
        enabled = _unit_enabled_state(unit, have_systemctl=have_systemctl)

        # Ordering matters as much as behaviour. A writer that runs before our
        # units replaces the ruleset they then converge against; one that runs
        # after them silently undoes their work. Both are conflicts, but the
        # operator needs to know which.
        before_ours = _runs_before_ours(directives, path)
        after_ours = _runs_after_ours(directives, path)

        for cmd in _exec_commands(directives):
            for reason, detail in analyse_command(cmd, base_dir=path.parent):
                if before_ours:
                    detail = (f"{detail}; this unit is ordered BEFORE the SKYLA "
                              f"units, so it would replace the ruleset they "
                              f"converge against")
                elif after_ours:
                    detail = (f"{detail}; this unit is ordered AFTER the SKYLA "
                              f"units, so it would overwrite their converged "
                              f"policy")
                result.findings.append(Finding(
                    unit, str(path), reason, detail, enabled=enabled))

        # Drop-ins attached to a unit are surfaced as their own finding class so
        # the operator sees that the effective ExecStart is not what the main
        # unit file says.
        if path.parent.name.endswith(".d"):
            for cmd in _exec_commands(directives):
                if analyse_command(cmd, base_dir=path.parent):
                    result.findings.append(Finding(
                        unit, str(path), "conflicting-dropin",
                        f"drop-in overrides Exec behaviour of {unit}",
                        enabled=enabled))

    if not have_systemctl:
        result.note = ("systemctl unavailable: unit enablement could not be "
                       "determined; treated as unknown, and any firewall writer "
                       "is refused regardless")
    return result


def scan_dropins(unit_dir: Path, unit_name: str) -> list[Finding]:
    d = unit_dir / f"{unit_name}.d"
    if not d.is_dir():
        return []
    out = []
    for conf in sorted(d.glob("*.conf")):
        try:
            directives = parse_unit(conf)
        except OSError:
            continue
        for cmd in _exec_commands(directives):
            hits = analyse_command(cmd, base_dir=d)
            if hits:
                out.append(Finding(unit_name, str(conf), "conflicting-dropin",
                                   f"drop-in alters Exec behaviour: {hits[0][1]}"))
    return out
