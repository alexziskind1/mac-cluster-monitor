#!/usr/bin/env bash
# Push the collector scripts to every Mac. Safe to re-run; it only copies files
# into ~/.mcm and never touches oMLX, models or anything else on the box.
set -euo pipefail
cd "$(dirname "$0")"

NODES="${MCM_NODES:-macstudio1 macstudio2 macstudio3 macstudio4}"
HEAD="${MCM_HEAD:-macstudio2}"
USER_="${MCM_SSH_USER:-alex}"
KEY="${MCM_SSH_KEY:-$HOME/.ssh/id_ed25519_shared}"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=8 -i $KEY"
SCP="scp -q -o BatchMode=yes -i $KEY"

for h in $NODES; do
  $SSH "$USER_@$h.local" 'mkdir -p ~/.mcm'
  $SCP agents/nodestat.sh "$USER_@$h.local:~/.mcm/nodestat.sh"
  $SSH "$USER_@$h.local" 'chmod +x ~/.mcm/nodestat.sh'
  # powermetrics needs passwordless sudo; say so plainly rather than failing at
  # poll time with an empty gauge.
  if $SSH "$USER_@$h.local" 'sudo -n true' 2>/dev/null; then s="sudo ok"; else s="NO PASSWORDLESS SUDO - gauges will read 0"; fi
  echo "$h: agent deployed, $s"
done

$SCP agents/omlx.sh "$USER_@$HEAD.local:~/.mcm/omlx.sh"
$SSH "$USER_@$HEAD.local" 'chmod +x ~/.mcm/omlx.sh'
echo "$HEAD: oMLX collector deployed (head node)"

$SCP agents/collect_all.sh "$USER_@$HEAD.local:~/.mcm/collect_all.sh" 2>/dev/null || true
$SSH "$USER_@$HEAD.local" 'chmod +x ~/.mcm/collect_all.sh' 2>/dev/null || true
echo "done"
