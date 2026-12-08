#!/bin/bash
# Roll back the host firewall migration to a recorded backup.
#
# DRY RUN BY DEFAULT.
#
# Restores, in this order:
#   1. the previous unit files and enablement,
#   2. the previous restore payloads,
#   3. the live rulesets.
#
# Rulesets are restored last and with plain `iptables-restore` (no --noflush),
# because the goal here is to return to exactly the recorded state, not to merge.
#
# DO NOT RUN WITHOUT EXPLICIT AUTHORISATION.
set -u

APPLY=0
BACKUP=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --backup) BACKUP="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 3 ;;
  esac
done

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s ==\n' "$*"; }
ok()   { printf '  ok %s\n' "$*"; }
warn() { printf '  !! %s\n' "$*"; }
plan() { printf '  .. would %s\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "must run as root" >&2; exit 3; }
if [ "$APPLY" -eq 0 ]; then
  say "DRY RUN — nothing will be changed. Re-run with --apply."
fi

if [ -z "$BACKUP" ] || [ ! -d "$BACKUP" ]; then
  echo "error: --backup must name an existing backup directory" >&2
  echo "available:" >&2
  ls -1d /var/backups/skyla-hostfw-* 2>/dev/null | sed 's/^/  /' >&2
  exit 3
fi
say "backup: $BACKUP"

step "restore unit files"
if [ -f "$BACKUP/retired/skyla-firewall.service" ]; then
  if [ "$APPLY" -eq 1 ]; then
    cp -a "$BACKUP/retired/skyla-firewall.service" /etc/systemd/system/
    cp -a "$BACKUP/retired/skyla-firewall.v4" /etc/skyla-firewall.v4 2>/dev/null || true
    cp -a "$BACKUP/retired/skyla-firewall.v6" /etc/skyla-firewall.v6 2>/dev/null || true
    systemctl disable skyla-hostfw.service 2>/dev/null || true
    rm -f /etc/systemd/system/skyla-hostfw.service
    systemctl daemon-reload
    systemctl enable skyla-firewall.service
    ok "restored the original unit and enablement"
  else
    plan "restore skyla-firewall.service and its restore files; re-enable it"
    plan "disable and remove the replacement unit"
  fi
elif [ -f "$BACKUP/skyla-firewall.service" ]; then
  if [ "$APPLY" -eq 1 ]; then
    cp -a "$BACKUP/skyla-firewall.service" /etc/systemd/system/
    cp -a "$BACKUP/skyla-firewall.v4" /etc/skyla-firewall.v4 2>/dev/null || true
    ok "restored unit from pre-migration backup"
  else
    plan "restore skyla-firewall.service from the pre-migration backup"
  fi
else
  warn "no unit file in $BACKUP; skipping unit restoration"
fi

step "restore live rulesets"
if [ "$APPLY" -eq 1 ]; then
  if [ -f "$BACKUP/filter.v4" ]; then
    iptables-restore < "$BACKUP/filter.v4" && ok "restored IPv4 filter"
  else
    warn "no filter.v4 in backup"
  fi
  if [ -f "$BACKUP/nat.v4" ]; then
    iptables-restore < "$BACKUP/nat.v4" && ok "restored IPv4 nat"
  else
    warn "no nat.v4 in backup"
  fi
  if [ -f "$BACKUP/filter.v6" ]; then
    ip6tables-restore < "$BACKUP/filter.v6" && ok "restored IPv6 filter"
  fi
else
  plan "iptables-restore the recorded IPv4 filter, nat and IPv6 rulesets"
fi

step "verify"
if [ "$APPLY" -eq 1 ]; then
  fwd=$(iptables -S 2>/dev/null | awk '/^-P FORWARD /{print $3}')
  ok "FORWARD policy is now ${fwd:-unknown}"
  for c in SKYLA-EGRESS SKYLA-FWD SKYLA-GW-IN; do
    iptables -S "$c" >/dev/null 2>&1 && ok "chain $c present" || warn "chain $c missing"
  done
  systemctl is-enabled skyla-firewall.service >/dev/null 2>&1 \
    && ok "original unit enabled" || warn "original unit NOT enabled"
else
  plan "report the resulting FORWARD policy and chain presence"
fi

say ""
[ "$APPLY" -eq 0 ] && say "DRY RUN complete — nothing was changed." || say "Rollback complete."
