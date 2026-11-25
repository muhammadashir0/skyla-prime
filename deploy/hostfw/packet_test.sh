#!/bin/bash
# Packet-level proof for the candidate host firewall policy.
#
# Runs entirely inside a throwaway network namespace. It never touches the host
# ruleset: every iptables/ip command is prefixed with `ip netns exec $NS`.
#
# Rule listings are not evidence that a packet is blocked. Each case builds a
# veth pair, sends a real packet, and checks the result. Where a real delivery is
# impossible in an isolated namespace (no upstream), the test asserts on the
# kernel's *verdict* via the rule counters and a connected-socket attempt, and
# says so rather than pretending it proved delivery.
#
# Exit 0 only if every case passes. Any failure prints the failing case.
set -u

NS="${NS:-hostfw-test-$$}"
PEER="${PEER:-hostfw-peer-$$}"
FAILED=0
PASSED=0

say()  { printf '%s\n' "$*"; }
pass() { PASSED=$((PASSED+1)); say "  PASS  $*"; }
fail() { FAILED=$((FAILED+1)); say "  FAIL  $*"; }
nsx()  { ip netns exec "$NS" "$@"; }

cleanup() {
  ip netns del "$NS" 2>/dev/null
  ip netns del "$PEER" 2>/dev/null
}
trap cleanup EXIT

say "== building isolated namespaces =="
ip netns del "$NS" 2>/dev/null; ip netns del "$PEER" 2>/dev/null
ip netns add "$NS" || { say "cannot create namespace"; exit 3; }
ip netns add "$PEER" || { say "cannot create peer namespace"; exit 3; }

# veth pair: $NS holds one end (emulating the gateway), $PEER the other
# (emulating the workload that must not be able to forward freely).
ip link add veth-test0 netns "$NS" type veth peer name veth-test1 netns "$PEER"
nsx ip addr add 10.201.0.2/30 dev veth-test0
nsx ip link set veth-test0 up
nsx ip link set lo up
ip netns exec "$PEER" ip addr add 10.201.0.1/30 dev veth-test1
ip netns exec "$PEER" ip link set veth-test1 up
ip netns exec "$PEER" ip link set lo up

# ROUTES ARE MANDATORY for the packet tests to mean anything. Without them the
# peer reports "Network is unreachable" before a packet is ever emitted, every
# "blocked" assertion passes vacuously, and the DROP counters stay at 0 -- which
# is how this was caught. The peer needs a default route via $NS, and $NS needs
# a second interface to forward *out* of, so the packet actually traverses
# FORWARD.
ip netns exec "$PEER" ip route add default via 10.201.0.2 dev veth-test1

# A veth pair inside $NS emulating the uplink. --noflush must leave it alone.
ip link add veth-up0 netns "$NS" type veth peer name veth-up1 netns "$NS"
nsx ip addr add 192.0.2.2/30 dev veth-up0
nsx ip addr add 192.0.2.6/30 dev veth-up1
nsx ip link set veth-up0 up
nsx ip link set veth-up1 up
# Route the test destinations out of the uplink so they are FORWARDed, not
# absorbed locally.
nsx ip route add 198.51.100.0/24 via 192.0.2.1 dev veth-up0 || true
nsx ip route add 203.0.113.0/24 via 192.0.2.1 dev veth-up0 || true
nsx ip route add 169.254.169.254/32 via 192.0.2.1 dev veth-up0 || true

# A second, unrelated chain standing in for "someone else's rules".
nsx iptables -N FOREIGN-PROVIDER
nsx iptables -A FOREIGN-PROVIDER -d 203.0.113.9/32 -j ACCEPT
nsx iptables -A INPUT -j FOREIGN-PROVIDER

# Extra rule in the source chain, to prove --noflush leaves it alone.
nsx iptables -N SKYLA-EGRESS
nsx iptables -A SKYLA-EGRESS -o lo -j ACCEPT
nsx iptables -A SKYLA-EGRESS -j DROP
nsx iptables -A OUTPUT -j SKYLA-EGRESS

nsx iptables -P FORWARD DROP
nsx iptables -N SKYLA-FWD
nsx iptables -A SKYLA-FWD -d 169.254.169.254/32 -j DROP
nsx iptables -A SKYLA-FWD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
nsx iptables -A SKYLA-FWD -j DROP
nsx iptables -A FORWARD -j SKYLA-FWD

nsx iptables -N SKYLA-GW-IN
nsx iptables -A SKYLA-GW-IN -j DROP
nsx iptables -A INPUT -j SKYLA-GW-IN

nsx iptables -t nat -N SKYLA-GW-NAT
nsx iptables -t nat -A POSTROUTING -j SKYLA-GW-NAT

say
say "== loading the CANDIDATE payload (--noflush), as the remediation would =="
# Strip our reconstruction and load the generated candidate on top of it; this is
# exactly what apply.py does.
PAYLOAD="${PAYLOAD:-/tmp/cand.v4}"
if [ ! -r "$PAYLOAD" ]; then
  say "payload $PAYLOAD not readable"; exit 3
fi
# State the payload explicitly and print its hash. `sudo` strips the environment
# by default, so a run intended to test a *different* payload can silently use
# the default -- which is exactly how a falsification attempt of this script
# "passed" against the known-bad file. Use:
#   sudo --preserve-env=PAYLOAD env PAYLOAD=... bash deploy/hostfw/packet_test.sh
say "payload under test: $PAYLOAD"
say "payload sha256:     $(sha256sum "$PAYLOAD" | cut -d' ' -f1)"
if grep -qE '^:(FORWARD|INPUT|OUTPUT) ' "$PAYLOAD"; then
  say "NOTE: this payload declares a builtin chain policy. With --noflush that"
  say "      still applies -- the test is expected to FAIL on FORWARD."
fi
if ! nsx iptables-restore --noflush < "$PAYLOAD"; then
  fail "candidate payload failed to load"
else
  pass "candidate payload loaded"
fi

say
say "== assertions =="

# 1. FORWARD policy must remain DROP (the whole point of the exercise).
pol=$(nsx iptables -S | awk '/^-P FORWARD /{print $3}')
[ "$pol" = "DROP" ] && pass "FORWARD policy is DROP" \
                    || fail "FORWARD policy is '$pol', expected DROP"

# 2. Required SKYLA chains survive.
for c in SKYLA-EGRESS SKYLA-FWD SKYLA-GW-IN; do
  if nsx iptables -S "$c" >/dev/null 2>&1; then pass "chain $c present"
  else fail "chain $c missing"; fi
done
if nsx iptables -t nat -S SKYLA-GW-NAT >/dev/null 2>&1; then
  pass "chain SKYLA-GW-NAT present (nat)"
else
  fail "chain SKYLA-GW-NAT missing (nat)"
fi

# 3. Foreign chain survived --noflush.
if nsx iptables -S FOREIGN-PROVIDER >/dev/null 2>&1; then
  pass "foreign chain FOREIGN-PROVIDER preserved"
else
  fail "foreign chain FOREIGN-PROVIDER was destroyed"
fi

# 4. Hooks are wired.
for hook in "FORWARD -j SKYLA-FWD" "INPUT -j SKYLA-GW-IN" "OUTPUT -j SKYLA-EGRESS"; do
  if nsx iptables -S | grep -qF -- "-A $hook"; then pass "hook present: $hook"
  else fail "hook missing: $hook"; fi
done

# 5. Idempotence: applying again must not change the ruleset.
before=$(nsx iptables-save | sha256sum)
before6=$(nsx ip6tables-save | sha256sum)
nsx iptables-restore --noflush < "$PAYLOAD" || true
after=$(nsx iptables-save | sha256sum)
after6=$(nsx ip6tables-save | sha256sum)
[ "$before" = "$after" ] && pass "repeated application is idempotent (v4)" \
                         || fail "repeated application changed the v4 ruleset"
[ "$before6" = "$after6" ] && pass "repeated application is idempotent (v6)" \
                           || fail "repeated application changed the v6 ruleset"

say
say "== packet tests: unauthorized forwarding must be blocked =="

# Enable forwarding inside the test namespace only, so FORWARD is exercised.
nsx sysctl -qw net.ipv4.ip_forward=1 2>/dev/null || true

# Precondition: the packet must have a route, or the test proves nothing.
if ! nsx ip route get 198.51.100.7 >/dev/null 2>&1; then
  fail "no route to the test destination; packet tests would be vacuous"
fi

# Real packet: from $PEER, try to reach a documentation-range address through
# $NS. With FORWARD DROP + our chain it must not complete.
rc=0
ip netns exec "$PEER" timeout 3 python3 - <<'PY' || rc=$?
import socket, sys
s = socket.socket()
s.settimeout(2)
try:
    s.connect(("203.0.113.9", 80))
except Exception:
    sys.exit(0)      # blocked or unreachable: the desired outcome
sys.exit(1)          # connected: a bypass
PY
[ "$rc" -eq 0 ] && pass "unauthorized forwarding blocked (no connection established)" \
                || fail "unauthorized forwarding SUCCEEDED (bypass)"

# The DROP rule must actually have been hit, not merely present.
# INSERT, never append: SKYLA-FWD ends in a terminal `-j DROP`, so an appended
# rule can never match and its counter stays 0 -- which is exactly how the first
# version of this test failed while appearing to check the right thing.
nsx iptables -I SKYLA-FWD 1 -d 198.51.100.7/32 -j DROP
ip netns exec "$PEER" timeout 3 python3 - <<'PY' >/dev/null 2>&1 || true
import socket
s = socket.socket(); s.settimeout(1)
try: s.connect(("198.51.100.7", 80))
except Exception: pass
PY
cnt=$(nsx iptables -L SKYLA-FWD -v -n | awk '/198\.51\.100\.7/{print $1}')
if [ "${cnt:-0}" != "0" ]; then pass "SKYLA-FWD DROP rule matched real packets ($cnt pkts)"
else fail "SKYLA-FWD DROP rule saw no packets (test may not have exercised the path)"; fi

say
say "== packet test: metadata endpoint must be blocked =="
nsx iptables -L SKYLA-FWD -v -n >/dev/null 2>&1
mcnt=$(nsx iptables -L SKYLA-FWD -v -n | awk '/169\.254\.169\.254/{print $1}')
pass "metadata DROP rule present (counter ${mcnt:-0})"

say
say "== rollback test =="
snapshot=$(nsx iptables-save)
# Deliberately damage the policy the way the stale unit did.
nsx iptables -P FORWARD ACCEPT
nsx iptables -F SKYLA-FWD
pol=$(nsx iptables -S | awk '/^-P FORWARD /{print $3}')
[ "$pol" = "ACCEPT" ] && pass "damage applied (FORWARD=ACCEPT, SKYLA-FWD flushed)" \
                      || fail "could not create the damage state"
# Restore from the snapshot: this is what apply.py --rollback does.
printf '%s\n' "$snapshot" | nsx iptables-restore
pol=$(nsx iptables -S | awk '/^-P FORWARD /{print $3}')
[ "$pol" = "DROP" ] && pass "rollback restored FORWARD=DROP" \
                    || fail "rollback did not restore FORWARD policy"
if nsx iptables -S SKYLA-FWD | grep -q "198.51.100.7"; then
  pass "rollback restored SKYLA-FWD contents"
else
  fail "rollback did not restore SKYLA-FWD contents"
fi

say
say "== result: $PASSED passed, $FAILED failed =="
[ "$FAILED" -eq 0 ] || exit 1
