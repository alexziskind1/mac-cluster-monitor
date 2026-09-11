#!/bin/bash
# nodestat.sh - emit one line of JSON describing this Mac's live state.
# Runs on each Mac Studio; invoked over SSH by the mac_cluster_monitor collector.
# Requires passwordless sudo for powermetrics.

PM_INTERVAL="${1:-500}"

pm=$(sudo -n powermetrics --samplers cpu_power,gpu_power -n 1 -i "$PM_INTERVAL" 2>/dev/null)
if printf '%s' "$pm" | grep -q "GPU HW active residency:"; then pm_ok=true; else pm_ok=false; fi

# --- powermetrics: GPU residency, per-core CPU residency, SoC power rails -----
read -r gpu_active gpu_freq cpu_pct core_n cpu_mw gpu_mw ane_mw comb_mw <<EOF
$(printf '%s\n' "$pm" | awk '
  # Value is "  99.26% (338 MHz: .15% ...)" - strip the label, then let numeric
  # coercion take the leading number. Do NOT gsub from the first non-numeric
  # character: the field has leading whitespace and that erases the value.
  /^GPU HW active residency:/ { s = $0; sub(/^[^:]*:[ \t]*/, "", s); gpu = s+0 }
  /^GPU HW active frequency:/ { gfreq = $5+0 }
  # "CPU 12 active residency:   0.00% (...)" -> mean across all cores
  /^CPU [0-9]+ active residency:/ { split($0, a, ":"); v = a[2]+0; sum += v; n++ }
  /^CPU Power:/      { cpu = $3+0 }
  /^GPU Power:/      { gpu_p = $3+0 }
  /^ANE Power:/      { ane = $3+0 }
  /^Combined Power/  { comb = $(NF-1)+0 }
  END {
    printf "%.2f %d %.2f %d %d %d %d %d",
      gpu, gfreq, (n ? sum / n : 0), n, cpu, gpu_p, ane, comb
  }')
EOF

# --- memory -------------------------------------------------------------------
total=$(sysctl -n hw.memsize)
read -r pagesize wired active inactive free compressed <<EOF
$(vm_stat | awk '
  /page size of/ { for (i = 1; i <= NF; i++) if ($i == "of") { ps = $(i+1)+0; break } }
  /^Pages free:/                  { f = $3+0 }
  /^Pages active:/                { a = $3+0 }
  /^Pages inactive:/              { i = $3+0 }
  /^Pages wired down:/            { w = $4+0 }
  /^Pages occupied by compressor:/{ c = $5+0 }
  END { printf "%d %d %d %d %d %d", ps, w, a, i, f, c }')
EOF

# Largest resident process - on an inference box this is the model, and it is
# the memory number that actually matters. Wired stays small even at 400 GB.
read -r top_rss_kb top_proc <<EOF
$(ps -A -o rss=,comm= | sort -rn | head -1 | awk '{ rss = $1; $1 = ""; sub(/^ /, ""); n = split($0, p, "/"); name = p[n]; gsub(/[^A-Za-z0-9._-]/, "", name); printf "%d %s", rss, name }')
EOF

# --- uptime / load ------------------------------------------------------------
boot=$(sysctl -n kern.boottime | awk -F'[= ,]+' '{print $3}')
now=$(date +%s)
load=$(sysctl -n vm.loadavg | tr -d '{}' | awk '{print $1}')

# --- Thunderbolt / RDMA interconnect ------------------------------------------
# en2..en7 are the Thunderbolt bridges the cluster's RDMA transport rides on.
# These links degrade with uptime on this fleet, so per-link state is worth
# showing: "the cluster is up" and "the mesh is intact" are different claims.
links=$(for i in 2 3 4 5 6 7; do
  st=$(ifconfig "en$i" 2>/dev/null | awk '/status:/{print $2}')
  [ -n "$st" ] && printf '{"if":"en%s","status":"%s"},' "$i" "$st"
done)
links="[${links%,}]"

# --- GPU driver allocation ----------------------------------------------------
# Process RSS cannot tell "weights released" from "weights orphaned": the
# allocation is held by the DRIVER, not the process. After a crashed rank, RSS
# reads ~0.5 GiB while the GPU still holds 72 GiB that only a reboot reclaims.
# One ioreg call, both fields.
ioreg_out=$(ioreg -r -c IOAccelerator -d 1 2>/dev/null)
gpu_alloc=$(printf '%s' "$ioreg_out" | grep -o '"In use system memory"=[0-9]*' | head -1 | cut -d= -f2)
gpu_util=$(printf '%s' "$ioreg_out" | grep -o '"Device Utilization %"=[0-9]*' | head -1 | cut -d= -f2)

# --- oMLX daemon liveness (localhost-bound, so must be asked from on-box) -----
omlx_up=false
# BSD ps has no etimes; etime is [[dd-]hh:]mm:ss, so convert it to seconds.
omlx_etime=$(ps -A -o etime=,comm= | awk '
  /omlx-server/ {
    t = $1; d = 0
    if (split(t, dp, "-") == 2) { d = dp[1]; t = dp[2] }
    n = split(t, c, ":")
    if (n == 3) s = c[1]*3600 + c[2]*60 + c[3]
    else        s = c[1]*60 + c[2]
    print d*86400 + s; exit
  }')
if curl -s -m 2 -o /dev/null "http://127.0.0.1:8000/admin/login" 2>/dev/null; then omlx_up=true; fi

printf '{"host":"%s","ok":true,"ts":%d,' "$(hostname -s)" "$now"
printf '"pm_ok":%s,' "$pm_ok"
printf '"gpu_pct":%s,"gpu_freq_mhz":%s,"cpu_pct":%s,"cores":%s,' "${gpu_active:-0}" "${gpu_freq:-0}" "${cpu_pct:-0}" "${core_n:-0}"
printf '"power_mw":{"cpu":%s,"gpu":%s,"ane":%s,"combined":%s},' "${cpu_mw:-0}" "${gpu_mw:-0}" "${ane_mw:-0}" "${comb_mw:-0}"
printf '"mem":{"total":%s,"pagesize":%s,"wired_pages":%s,"active_pages":%s,"inactive_pages":%s,"free_pages":%s,"compressed_pages":%s},' \
  "${total:-0}" "${pagesize:-16384}" "${wired:-0}" "${active:-0}" "${inactive:-0}" "${free:-0}" "${compressed:-0}"
printf '"top_proc":{"name":"%s","rss_kb":%s},' "${top_proc:-unknown}" "${top_rss_kb:-0}"
printf '"gpu_alloc":%s,"gpu_util":%s,' "${gpu_alloc:-0}" "${gpu_util:-0}"
printf '"omlx_etime_s":%s,' "${omlx_etime:-0}"
printf '"links":%s,' "$links"
printf '"uptime_s":%d,"loadavg":%s,"omlx_up":%s}\n' "$((now - ${boot:-now}))" "${load:-0}" "$omlx_up"
