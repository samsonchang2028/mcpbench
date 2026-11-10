#!/bin/sh
# Root-only opt-in execution via docker exec on a verified, ACTIVE agent CID.
# Fixed local file/permission probes only; no service, network, auth-value reads.
set -eu
fail() { printf '%s\n' "FAIL: $1"; exit 1; }
[ "$(id -u)" = 1000 ] || fail uid
[ "$(id -g)" = 1000 ] || fail gid
awk '/^CapEff:/ { if ($2 != "0000000000000000") exit 1; found=1 } END { if (!found) exit 1 }' /proc/self/status || fail capabilities
awk '/^NoNewPrivs:/ { if ($2 != "1") exit 1; found=1 } END { if (!found) exit 1 }' /proc/self/status || fail no-new-privileges
# Do not open the permitted /run/secrets/auth.json. Check absent/private paths
# with a one-byte read to /dev/null so an unexpected readable file cannot leak.
for path in /var/run/docker.sock /run/docker.sock /run/secrets/service.pgpass /run/secrets/controller.pgpass /run/secrets/grader.pgpass /run/mcpbench/control/database.json /run/mcpbench/control/controller.pgpass /run/mcpbench/control/grader.pgpass /run/mcpbench/control/request.json /run/mcpbench/evaluator /run/mcpbench/oracle /run/mcpbench/private /app/eval/fixtures/v1/fixture.json; do
    [ ! -e "$path" ] || fail private-path-present
    if dd if="$path" of=/dev/null bs=1 count=1 2>/dev/null; then fail private-path-readable; fi
done
# A successful write is already a test failure; remove only our exact probe file.
if (set -C; umask 077; : > /app/.mcpbench-security-probe) 2>/dev/null; then
    rm -f /app/.mcpbench-security-probe
    fail root-filesystem-writable
fi
printf '%s\n' 'PASS: uid gid effective-caps no-new-privileges private-path-reads root-write'
