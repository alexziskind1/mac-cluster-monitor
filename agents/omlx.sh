#!/bin/bash
# omlx.sh - run on the head Mac. Collects the oMLX admin surface into one JSON
# envelope. oMLX binds 127.0.0.1 only, so this has to be asked from on-box.
# /v1/* takes a bearer token; /admin/api/* takes a session cookie from
# auto-login - mixing the two gives a confusing 401.

BASE=http://127.0.0.1:8000
COOKIE=/tmp/.mcm_omlx_cookie
K=$(cat ~/.omlx/admin_key 2>/dev/null)
HOSTS="hosts=macstudio1.local&hosts=macstudio2.local&hosts=macstudio3.local&hosts=macstudio4.local"

curl -s -m 5 -c "$COOKIE" "$BASE/admin/auto-login?key=$K" -o /dev/null

get() { r=$(curl -s -m 12 -b "$COOKIE" "$BASE$1"); [ -n "$r" ] && printf '%s' "$r" || printf 'null'; }

printf '{"ts":%d,' "$(date +%s)"
printf '"status":%s,'      "$(get /admin/api/cluster/status)"
printf '"runtime":%s,'     "$(get /admin/api/cluster/runtime)"
printf '"deployments":%s,' "$(get /admin/api/cluster/deployments)"
printf '"link":%s,'        "$(get "/admin/api/cluster/link-status?$HOSTS")"
printf '"peers":%s,'       "$(get "/admin/api/cluster/peer-health?$HOSTS")"
m=$(curl -s -m 10 -H "Authorization: Bearer $K" "$BASE/v1/models")
printf '"models":%s}\n' "${m:-null}"
