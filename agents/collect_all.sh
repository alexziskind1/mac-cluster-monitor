#!/bin/bash
# collect_all.sh - run on the head Mac (macstudio2). Fans out to every node in
# parallel and emits a JSON array of nodestat results, one per node.
# Nodes that fail to answer still get an entry, with ok:false and the reason.

NODES="${NODES:-macstudio1 macstudio2 macstudio3 macstudio4}"
PM_INTERVAL="${PM_INTERVAL:-500}"
SELF="$(hostname -s)"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

for h in $NODES; do
  (
    if [ "$h" = "$SELF" ]; then
      out=$(~/.mcm/nodestat.sh "$PM_INTERVAL" 2>&1)
    else
      out=$(ssh -o BatchMode=yes -o ConnectTimeout=4 -o StrictHostKeyChecking=accept-new \
              "$h.local" "~/.mcm/nodestat.sh $PM_INTERVAL" 2>&1)
    fi
    if [ -n "$out" ] && [ "${out:0:1}" = "{" ]; then
      printf '%s' "$out" > "$TMP/$h"
    else
      err=$(printf '%s' "$out" | tr -d '"\\' | tr '\n' ' ' | cut -c1-160)
      printf '{"host":"%s","ok":false,"error":"%s"}' "$h" "${err:-unreachable}" > "$TMP/$h"
    fi
  ) &
done
wait

printf '['
first=1
for h in $NODES; do
  [ -s "$TMP/$h" ] || printf '{"host":"%s","ok":false,"error":"no output"}' "$h" > "$TMP/$h"
  [ $first -eq 1 ] || printf ','
  first=0
  cat "$TMP/$h"
done
printf ']\n'
