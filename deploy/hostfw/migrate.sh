#!/bin/bash
# Migration: retire the stale boot restore, install the ownership-scoped one.
#
# DRY RUN BY DEFAULT. Nothing changes without --apply.
#
# This performs Option A (retire) followed by Option B (replace with a versioned,
# reviewed payload). It is written as one procedure because retiring without
# replacing would leave the firewall unpersisted, and replacing without retiring
# leaves two units fighting over the ruleset.
#
# Refuses ambiguous ownership at every step and stops before the first change if
# anything is unclear.
#
# DO NOT RUN THIS WITHOUT EXPLICIT AUTHORISATION. It modifies
# /etc/systemd/system and the live persistence payload.
set -u

APPLY=0
for a in "$@"; do
  case "$a" in
    --apply) APPLY=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $a" >&2; exit 3 ;;
  esac
done

UNIT=/etc/systemd/system/skyla-firewall.service
WANTS=/etc/systemd/system/multi-user.target.wants/skyla-firewall.service
V4=/etc/skyla-firewall.v4
V6=/etc/skyla-firewall.v6
NEW_DIR=/etc/skyla/hostfw
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP=/var/backups/skyla-hostfw-$STAMP
FAILED=0

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s ==\n' "$*"; }
warn() { printf '  !! %s\n' "$*"; FAILED=1; }
ok()   { printf '  ok %s\n' "$*"; }
plan() { printf '  .. would %s\n' "$*"; }

if [ "$APPLY" -eq 0 ]; then
  say "DRY RUN — no changes will be made. Re-run with --apply to proceed."
fi

step "preconditions"

# 1. Must be root.
[ "$(id -u)" -eq 0 ] || { echo "must run as root" >&2; exit 3; }
ok "running as root"

# 2. The unit must be the one we investigated, byte for byte. A different file
#    means someone changed it since the audit and this procedure no longer
#    describes reality.
EXPECTED_UNIT_SHA=ad760df53c485102dabc79116b82fdc500652acdf494307cf21045ac318e3584
if [ -f "$UNIT" ]; then
  got=$(sha256sum "$UNIT" | cut -d' ' -f1)
  if [ "$got" = "$EXPECTED_UNIT_SHA" ]; then
    ok "unit matches the audited content ($got)"
  else
    warn "unit has changed since the audit: $got != $EXPECTED_UNIT_SHA"
    warn "re-audit before migrating; this procedure may no longer apply"
  fi
else
  ok "unit already absent"
fi

# 3. Refuse if any OTHER unit writes the firewall (the installer's detector).
#    Exit 3 means "could not check", which must not be confused with "clean".
if command -v python3 >/dev/null 2>&1; then
  python3 "$(dirname "$0")/_check_writers.py"
  rc=$?
  if [ "$rc" -eq 3 ]; then
    warn "cannot determine whether other firewall writers exist; refusing"
  elif [ "$rc" -ne 0 ]; then
    warn "another unit also writes the firewall; resolve it first"
  fi
else
  warn "python3 unavailable; cannot check for other firewall writers"
fi

# 4. FORWARD must currently be DROP. If it is already ACCEPT, something else
#    changed the host and this procedure should not proceed blindly.
fwd=$(iptables -S 2>/dev/null | awk '/^-P FORWARD /{print $3}')
if [ "$fwd" = "DROP" ]; then
  ok "FORWARD policy is DROP"
else
  warn "FORWARD policy is '${fwd:-unknown}', expected DROP before migrating"
fi

# 5. Our chains must exist; if they do not, this is not the host we audited.
for c in SKYLA-EGRESS SKYLA-FWD SKYLA-GW-IN; do
  if iptables -S "$c" >/dev/null 2>&1; then ok "chain $c present"
  else warn "chain $c missing — this host does not match the audit"; fi
done

if [ "$FAILED" -ne 0 ]; then
  say ""
  say "ABORT: preconditions not met. Nothing was changed."
  exit 2
fi

step "backup"

if [ "$APPLY" -eq 1 ]; then
  mkdir -p "$BACKUP" || { echo "cannot create $BACKUP" >&2; exit 3; }
  iptables-save      > "$BACKUP/filter.v4"
  iptables-save -t nat > "$BACKUP/nat.v4"
  ip6tables-save     > "$BACKUP/filter.v6"
  cp -a "$UNIT"      "$BACKUP/skyla-firewall.service" 2>/dev/null
  cp -a "$V4"        "$BACKUP/skyla-firewall.v4"      2>/dev/null
  cp -a "$V6"        "$BACKUP/skyla-firewall.v6"      2>/dev/null
  readlink -f "$WANTS" > "$BACKUP/enablement.txt" 2>/dev/null
  say "  backup written to $BACKUP"
  ls -1 "$BACKUP" | sed 's/^/    /'
else
  plan "write a full backup (rulesets, unit, restore files, enablement) to $BACKUP"
fi

step "generate the replacement payload"

GEN="$(dirname "$0")/gen_rules.py"
if [ "$APPLY" -eq 1 ]; then
  mkdir -p "$NEW_DIR"
  python3 "$GEN" --out "$NEW_DIR/rules.v4" || { echo "generation failed" >&2; exit 3; }
  python3 "$GEN" --ipv6 --out "$NEW_DIR/rules.v6" || true
  say "  wrote $NEW_DIR/rules.v4"
  # Refuse a payload that claims a builtin policy: that is the whole defect.
  if grep -qE '^:(FORWARD|INPUT|OUTPUT) ' "$NEW_DIR/rules.v4"; then
    echo "FATAL: generated payload declares a builtin policy" >&2
    exit 1
  fi
  say "  payload contains no builtin policy declarations (verified)"
else
  plan "generate $NEW_DIR/rules.v4 from live state (no builtin policy lines)"
fi

step "install the replacement unit"

if [ "$APPLY" -eq 1 ]; then
  cat > "$NEW_DIR/skyla-hostfw.service" <<'UNIT'
[Unit]
Description=SKYLA PRIME host firewall (ownership-scoped, no table replacement)
Documentation=file:///etc/skyla/hostfw/README
# Runs after the network exists, not before it: the payload references interface
# names that must already be resolvable.
After=network-pre.target
Wants=network-pre.target
ConditionPathExists=/etc/skyla/hostfw/rules.v4

[Service]
Type=oneshot
RemainAfterExit=yes
# Set the boundary FIRST. Loading permits while FORWARD is ACCEPT would open
# everything for the duration of the load.
ExecStartPre=-/usr/sbin/iptables -P FORWARD DROP
# --noflush so unrelated chains, rules and policies survive. The payload itself
# declares no builtin policy, so this cannot change FORWARD.
ExecStart=/usr/sbin/iptables-restore --noflush /etc/skyla/hostfw/rules.v4
# Hooks are installed idempotently by apply.py, which is not run at boot; the
# payload's chains are inert without them, so the verification below fails loudly
# if the wiring is absent rather than silently doing nothing.
ExecStartPost=/usr/sbin/iptables -C FORWARD -j SKYLA-FWD
ExecStartPost=/usr/sbin/iptables -C OUTPUT -j SKYLA-EGRESS
ExecStartPost=/usr/sbin/iptables -C INPUT -j SKYLA-GW-IN
TimeoutStartSec=60s

# No capabilities beyond the two needed, and no new privileges.
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW
AmbientCapabilities=CAP_NET_ADMIN
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryMax=128M
TasksMax=32
ReadWritePaths=/run
ReadOnlyPaths=/etc/skyla

[Install]
WantedBy=multi-user.target
UNIT
  say "  wrote $NEW_DIR/skyla-hostfw.service"
else
  plan "write $NEW_DIR/skyla-hostfw.service"
fi

step "retire the stale unit and payload"

if [ "$APPLY" -eq 1 ]; then
  # Disable first, so a crash mid-procedure does not leave it enabled.
  systemctl disable skyla-firewall.service 2>/dev/null || true
  rm -f "$WANTS"
  say "  disabled and removed the enablement symlink"
  # Move, do not delete: the files are evidence and may be needed for rollback.
  mkdir -p "$BACKUP/retired"
  [ -f "$UNIT" ] && mv "$UNIT" "$BACKUP/retired/skyla-firewall.service"
  [ -f "$V4" ]   && mv "$V4"   "$BACKUP/retired/skyla-firewall.v4"
  [ -f "$V6" ]   && mv "$V6"   "$BACKUP/retired/skyla-firewall.v6"
  say "  moved unit and restore files to $BACKUP/retired"
  # Enable the replacement.
  cp "$NEW_DIR/skyla-hostfw.service" /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable skyla-hostfw.service
  say "  installed and enabled skyla-hostfw.service"
else
  plan "disable skyla-firewall.service and remove its enablement symlink"
  plan "move $UNIT, $V4, $V6 into \$BACKUP/retired (not deleted)"
  plan "install and enable skyla-hostfw.service"
fi

step "verify"

if [ "$APPLY" -eq 1 ]; then
  fwd=$(iptables -S | awk '/^-P FORWARD /{print $3}')
  [ "$fwd" = "DROP" ] && ok "FORWARD policy is DROP" || warn "FORWARD is $fwd"
  for c in SKYLA-EGRESS SKYLA-FWD SKYLA-GW-IN; do
    iptables -S "$c" >/dev/null 2>&1 && ok "chain $c present" || warn "chain $c missing"
  done
  systemctl is-enabled skyla-hostfw.service >/dev/null 2>&1 \
    && ok "skyla-hostfw.service enabled" || warn "replacement not enabled"
  systemctl is-enabled skyla-firewall.service >/dev/null 2>&1 \
    && warn "OLD unit still enabled" || ok "old unit no longer enabled"
else
  plan "assert FORWARD=DROP, all four chains present, old unit disabled"
fi

say ""
if [ "$FAILED" -ne 0 ]; then
  say "COMPLETED WITH PROBLEMS — review the !! lines above."
  say "Rollback: deploy/hostfw/rollback.sh --backup $BACKUP --apply"
  exit 1
fi
if [ "$APPLY" -eq 0 ]; then
  say "DRY RUN complete — nothing was changed."
else
  say "Migration complete. Backup: $BACKUP"
fi
