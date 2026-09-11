# Mac Studio Cluster — Activity Monitor

A live activity monitor for the four-node Mac Studio M3 Ultra cluster, recreating
the layout of the MLX Server App cluster view: per-node GPU ring gauges, CPU, SoC
power and memory, a 15-minute cluster activity chart, and cluster rollups.

![The dashboard under load: four node cards with GPU ring gauges, an
interconnect panel showing a full 6/6 Thunderbolt mesh, and a 15-minute cluster
activity chart mid-ramp.](docs/dashboard.png)

The primary client is a **web dashboard**: per-node GPU ring gauges, CPU, SoC
power and memory, a 15-minute cluster activity chart, cluster rollups, and live
stall / orphaned-GPU detection. A native macOS menu-bar client exists as a
scaffold (see [Clients](#clients)), but the **web version is the recommended
one** — it runs on anything with a browser (laptop, phone, a second machine),
needs nothing installed, and has the same capabilities, since every detector
lives in the server and both clients would only ever read the same API.

## Quick start (web)

From the repo root, on the machine that can reach the cluster (SSH to the Macs):

```bash
./deploy_agents.sh     # push collector scripts to all four Macs (idempotent, first run only)
./run.sh               # start the server + web dashboard on http://127.0.0.1:8770/
```

Then open **http://127.0.0.1:8770/** in a browser.

**From another machine / off the LAN**, tunnel to it over SSH (the server binds
`127.0.0.1` only, by design — it has no auth):

```bash
ssh -L 8770:localhost:8770 alex@<box>     # then open http://localhost:8770/
```

`Simple` / `Detailed` toggles the deeper panels (or `?simple=1` / `?simple=0` in
the URL); `Stop Monitoring` halts every poll; the `Hosts` header cycles the
sidebar percentage between GPU, CPU and MEM.

## Clients

- **Web** (`clients/web/`) — recommended. Runs anywhere a browser does, install
  nothing, full capabilities. This is what the Quick start above launches.
- **macOS menu-bar** (`clients/macos/`) — **scaffolded, not yet implemented.**
  The Swift is written against the documented `MenuBarExtra` APIs but has never
  been built or run (it was authored on a Linux box that cannot compile macOS
  binaries), so treat the first `swift run` as the real test. Its only reason to
  exist over the web client is a menu-bar dot you glance at without a tab open
  and OS notifications on a stall/orphan — no new data, and it runs only on the
  one Mac it is installed on. See `clients/macos/README.md`.

Note the cluster Macs themselves are **headless** (`who` is empty,
`/dev/console` is owned by `root`), so a native app could never run *on the
cluster* — only on a separate Mac you sit at.

## Deployment (from scratch)

Run the server on one always-on host that can reach the Macs — the Linux box or
any machine with SSH to the fleet. Steps, in order:

**1. Prerequisites.** Python 3.8+ on the host (standard library only, no `pip`
install). On each Mac: SSH reachable, your key in `authorized_keys`, and
**passwordless sudo for `powermetrics`** (`sudo -n true` must succeed — without
it the GPU and power figures read zero).

```bash
# from the host, confirm you can reach every node by key:
for h in macstudio1 macstudio2 macstudio3 macstudio4; do
  ssh -o BatchMode=yes alex@$h.local 'echo $(hostname -s) ok; sudo -n true && echo sudo ok'
done
```

**2. Point it at your fleet.** Defaults match this cluster; override per host
with env vars (full table under [Configuration](#configuration)):

```bash
export MCM_NODES=macstudio1,macstudio2,macstudio3,macstudio4
export MCM_HEAD=macstudio2
export MCM_SSH_KEY=~/.ssh/id_ed25519_shared
export MCM_HEALTH_URL=http://192.168.0.147:8080/health   # the backend's endpoint
```

**3. Deploy the on-Mac agents** (idempotent; only copies scripts into `~/.mcm`,
touches nothing else):

```bash
./deploy_agents.sh
```

**4. Run it, and keep it running.** For a quick session, `./run.sh`. To survive
logout and reboots, install a user service:

```bash
# systemd (Linux host)
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/mac-cluster-monitor.service <<EOF
[Unit]
Description=Mac cluster monitor
[Service]
WorkingDirectory=%h/Code/mac-cluster-monitor
ExecStart=/usr/bin/python3 -m server
Restart=always
Environment=MCM_HEALTH_URL=http://192.168.0.147:8080/health
[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now mac-cluster-monitor
loginctl enable-linger "$USER"   # so it runs without you logged in
```

Then reach it as in [Quick start](#quick-start-web) — locally at
`http://127.0.0.1:8770/`, or over an SSH tunnel from anywhere else.

## Layout

The collector is the shared brain; the clients are thin faces on its JSON API.
Nothing that reads the cluster lives in a client, so a new detector or a new
backend is one change in `server/` that every client gets for free.

```
mac-cluster-monitor/
├── server/            # the brain: SSH polling, backend digests, detectors, JSON API
├── agents/            # on-Mac shell collectors (nodestat.sh, …)
├── clients/
│   ├── web/           # browser dashboard (served by the box)
│   └── macos/         # native SwiftUI menu-bar app (swift run)
├── deploy_agents.sh
└── run.sh
```

Run the server with `python3 -m server` (or `./run.sh`) from the repo root.

## Backends

The dashboard is backend-neutral, which is not theoretical — the backend was
swapped once mid-development. It has driven two:

- **oMLX** — localhost:8000 admin API, per-deployment runtime, a completion
  counter. Distributed only at world_size 1-2 on this fleet.
- **JACCL** (stock `mlx-lm` + `mlx.launch --backend jaccl`) — one LAN-bound
  OpenAI-compatible endpoint on the head, sharding across all four ranks, with
  a `/health` and **no completion counter**. Where the counter is absent, the
  stall detector and completions/min degrade to "unavailable" rather than
  reporting a false zero; GPU residency, `gpu_alloc` and the orphan test carry
  over unchanged and cover all four nodes.

`server/model.py` has one `digest_*` per backend; `server/config.py` selects
which endpoint to poll.

## What it shows

Per node: GPU HW active residency (the ring), CPU, SoC power, memory with the
inference process's resident size called out, Thunderbolt link count, and the
node's role in the *current live deployment*. Cluster-wide: nodes online, average
GPU, total SoC power, total memory and model-resident bytes, a 15-minute GPU and
memory chart, and a per-link interconnect panel.

`Simple` / `Detailed` toggles the deeper panels — or force it per-URL with
`?simple=1` / `?simple=0`. `Stop Monitoring` halts every poll. The `Hosts` header
cycles the sidebar percentage between GPU, CPU and MEM.

## Three things this display is careful about

**Power is SoC-only, and is labelled that way.** `powermetrics` reports the CPU,
GPU and ANE rails and nothing else — no PSU, fans, display or SSD. At idle the
whole fleet reads about 1.5 W total, which is obviously not what four Mac Studios
draw from a wall socket. There is no wall meter on this fleet, so the honest
figure is the SoC one under a label that says SoC. A tile reading "Estimated
Power: 106 W" would be inventing a number nothing here measures.

**Memory shows the model, not just wired.** On an inference box the number that
matters is the resident size of the inference process — 75 GB per node with
DeepSeek-V4-Flash-8bit loaded — while wired memory stays around 5 GB whatever is
running. The bar shows total used with the model process as its own segment, and
the resident figure is printed underneath.

**Coordinator and worker are per-deployment, not per-machine.** The badge is read
from `cluster/runtime` assignments, where rank 0 is the coordinator, and it is
only shown while that job is `live`. When nothing is deployed every node reads
`idle` rather than wearing a role it isn't currently playing. macstudio2 is the
head node — it holds the models and serves the API — but that is a convention,
not a role.

There is deliberately no "Stop Server" button. This fleet is shared with
benchmark runs, and a single click that kills the inference daemon out from under
someone else's measurement is not worth the fidelity to the original screenshot.

## Verification

The gauges were checked against independently sampled ground truth taken on the
Macs during a live `DeepSeek-V4-Flash-8bit` run across macstudio2 + macstudio3
(world_size 2, pipeline, JACCL, back-to-back 512-token completions):

| | independent sample | this dashboard |
|---|---|---|
| ms2 GPU HW active residency | 99.51 % | 99.36 % |
| ms3 GPU HW active residency | 76.20 % | 72.76 % |
| ms2 GPU rail | 19 564 mW | 19.34 W |
| ms3 GPU rail | 17 407 mW | 17.16 W |
| ms2 / ms3 top RSS | 72 / 75 GiB | 71.7 / 74.8 GiB |

Differences are sampling jitter — the two samples are seconds apart on a
fluctuating workload.

The asymmetry between the two nodes is real and is deliberately not smoothed.
Rank 0 also runs the API, tokenizer and sampling, so it is never idle while
rank 1 waits on the layer handoff; a display that rendered them as a matched
pair would be hiding the most informative thing on the screen. Likewise the
7-14 % background residency on the two idle nodes is left as measured rather
than clamped to a tidier 0.00 %.

Also exercised: a node dropping out mid-window (card dims to the real SSH error,
header pill goes red, aggregates exclude it), the load ending, and the
deployment being deleted.

The teardown is the sharpest check, because four independent signals had to move
together across a single 4-second poll while two others stayed put:

```
19:03:14  avg GPU 48.6%  mem 8.63%  SoC 55.5 W   ms1 12.0  ms2 99.5  ms3 70.0  ms4 13.1
19:03:18  avg GPU 12.1%  mem 1.43%  SoC  1.6 W   ms1 14.3  ms2 12.9  ms3 12.2  ms4  9.1
```

ms2 and ms3 collapse; ms1 and ms4 keep wandering around their background. If
these tiles were derived from one shared value the idle nodes would have moved
too. Model RSS fell 71.7 → 0.6 and 74.8 → 0.2 GiB, live jobs went 2 → 0, and the
role badges cleared to `idle` the moment the job stopped being live.

**A caveat on that RSS check**, learned later and the wrong way round: falling
process RSS does *not* prove GPU memory was released. The allocation is held by
the driver, not the process. After a crashed rank, RSS reads ~0.55 GiB while the
GPU still holds 72 GiB — so RSS reports "released" in precisely the case where
the memory is orphaned. That teardown was a clean `DELETE` so the conclusion
holds, but the method cannot separate released from orphaned, which is the
distinction it most needs to make. The driver figure below is the sound one.

What has **not** been proven: the 15-minute chart has only ever observed a single
load event on an otherwise idle fleet. It is real data, but it is not evidence
that the chart behaves correctly across long uptimes or a node dropping
mid-window.

## A plausible value where the honest answer is "nothing"

Every bug found while building this was a version of the same hazard, and it is
worth stating once as a rule: **when data is absent, show absence.** A plausible
substitute gets believed, and screenshotted, and quoted back later.

- A broken `powermetrics` produced `0.00%` GPU — indistinguishable from a
  genuinely idle node. It now reports a sensor fault and the gauge reads `—`.
- With nothing deployed, falling back to the most recent job in `cluster/runtime`
  put a dead deployment on screen as though it were current.
- There is no wall-power meter on this fleet, so no wall-power figure is shown —
  not even a modelled estimate.
- A single trial standing in for a distribution: a tidy 104-token "cliff",
  bisected between single measurements, dissolved when the points were repeated.
  A clean result from an unsound method is more dangerous than a messy one,
  because nothing about it looks like it needs checking.

The runtime job list is the sharpest instance. It retains dead jobs for weeks
(seven of them at the time of writing, oldest 17 days), and **`phase` carries no
liveness information**: a job that died on 2026-09-04 still reports
`phase: "ready"`. Selecting the most recent job and reading its phase yields
"V4-Pro, 2×, ready" on a completely idle cluster — internally consistent,
entirely false, and with nothing on screen to suggest anything is wrong.

Note *why* the fallback was worse than random: ordering by `updated_at` selects
for the most convincing corpse. The newest dead job is by construction the one
that got furthest before dying, so it carries the healthiest-looking phase. A
recency-ordered fallback is biased toward plausibility — picking at random would
at least sometimes surface an obvious `failed` and trip the alarm.

That instance was caught only because the model name did not match the
deployment that had just been running. Nothing about the card looked wrong; an
independent fact happened to contradict it. Remove that coincidence and it ships.

So liveness is read from `live`, never from `phase`, and `phase` is only
meaningful *within* a job already known to be live. Roles, layer ranges and
throughput are derived from the live job or not at all. The most recent dead job
is still exposed on the API, but as `last_job` alongside a `dead_jobs` count —
named so it cannot be mistaken for current state.

## What the GPU ring cannot tell you

The ring shows GPU HW active residency. **Residency is not throughput.** A long-
context prefill can pin both GPUs at 100% and 1380 MHz while the decode stream
is completely starved — zero completions for minutes — and every signal this
dashboard plots reads healthy: weights resident, job live, no errors, gauges
pinned, power high. Saturation and productive work are genuinely different
states that render identically here.

That is a limit of the metric, not a defect in the collector: every number is
correctly measured. But "the GPUs are at 100%" and "the cluster is producing
tokens" are different claims, and the ring only makes the first.

So the display carries a second, independent signal: **completions per minute**,
derived from oMLX's monotonic completion counter, next to a stall test that
fires when the counter is static *and* requests are in flight *and* average GPU
is above 40% *and* there is a full minute of evidence. On a stall the header
reads `engine stalled · N in flight, 0 completed/min` instead of a healthy
node count.

Validated in both directions against the live fleet. It fired on a genuine
wedge — a ~6,100-token prefill the server permanently abandoned (one of
several such hangs; see below) — 53.7 s in,
which is the 45 s threshold plus one poll interval:

```
20:47:02  gpu 58.6%  completed=0  active=0    weights loading, nothing queued
20:47:11  gpu 54.7%  completed=1  active=1    request accepted
   ... 17 consecutive samples, counter never moves ...
20:48:26  gpu 54.8%  completed=1  active=1    75 s, still nothing
```

Server-side confirmation for that window: `SERVER_COMPLETIONS_DELTA=0`,
`VERDICT=WEDGED`. And it has correctly stayed quiet through reboots, staggered
partial boots, weight loading, idle clusters, healthy load at 1-5 concurrent
requests, a counter reset, and a node with orphaned GPU memory.

The 45 s threshold is deliberately far above the healthy range rather than
tuned close to it: the slowest prefill ever observed to complete here took
**9.1 seconds** (5,729 tokens), and the whole healthy range finishes in single
digits. There is no long tail to accommodate, because the failure is not
slowness — a request either completes in under ten seconds or never completes
at all. That threshold rests only on the slowest *healthy* completion, so it is
unaffected by the unresolved question of what triggers the hang.

**Do not use an averaged rate for this.** tok/s cannot detect a stall, because a
rolling average decays *gracefully* through one — measured live during a real
wedge, it read 23.8, 23.4, 23.2 while precisely zero requests completed. A
monotonic slide is not a throughput measurement, it is a half-life. This
generalises past tok/s: any smoothed or averaged rate degrades continuously
toward zero when the underlying process stops, and so cannot distinguish
"slowing" from "stopped". Liveness needs a counter that either moves or does
not.

The four conditions exist because each excludes a state that also has a static
counter, and all four were observed for real:

| state | why it must not alarm |
|---|---|
| reboot | nodes unreachable, so no counter and no in-flight requests |
| model loading | GPU pinned for minutes with zero requests in flight |
| idle cluster | counter static, but nothing is in flight and GPU is low |
| counter reset | oMLX restarts renumber from zero |

That last one is why the delta sums positive increments between consecutive
samples rather than subtracting first from last: a plain subtraction across a
daemon restart reports a large negative throughput.

### Orphaned GPU memory

A crashed rank can leave GPU memory allocated with **no owning process at all**.
Observed on macstudio2: 72.2 GiB held and device utilisation pinned at 100%,
climbing to 73.2 GiB over 100 seconds, while no inference process existed —
`powermetrics --show-process-gpu` attributed 0.00 GPU ms/s to every process and
logged the CPU time under `DEAD_TASKS`. Work with no owner, still allocating.
Only a reboot reclaims it.

Process-level metrics cannot see this. The driver-level ones can, and the agent
now collects both from a single `ioreg` call:

```
ioreg -r -c IOAccelerator -d 1 | grep -o '"In use system memory"=[0-9]*'
ioreg -r -c IOAccelerator -d 1 | grep -o '"Device Utilization %"=[0-9]*'
```

Bytes held with no live deployment is unambiguous — a healthy idle node sits
under a GiB — so the node card flags it directly and the header reads
`orphaned GPU memory on <host>`. `Device Utilization %` also independently
corroborates the powermetrics residency figure.

This is why the fleet's standing rule is to reboot after terminating a process
rather than restarting the daemon: termination can leave tens of GiB and a live
GPU context that nothing short of a reboot releases.

### Two known ways to wedge this deployment

Both were found while building this, both pin two GPUs at 100% indefinitely,
log nothing, keep `phase: "ready"`, and survive the client disconnecting:

- **Long prompts** — a long-prompt request can hang the engine indefinitely:
  it never returns, no error is logged, and the rank stays pinned. The hang is
  **non-deterministic, roughly 1 in 10 requests, with no detectable dependence
  on prompt length** between 4,165 and 5,989 tokens — two unbiased n=10 series
  at those lengths each produced exactly one wedge. 30-token prompts show no
  hangs across several hundred requests; the onset between 30 and 4,165 tokens
  is untested and may be a gradient rather than a boundary.

  Earlier framings of this bug — a hard cliff at 6,144, a total-context limit
  near 6,000, an intermittent hang whose rate rises with length — were each
  supported by the data available and each overturned by the next measurement.
  The bisection that produced the "cliff" kept yielding clean answers because,
  at ~10% per request, single trials land on either side readily and a search
  will manufacture a frontier out of coin flips. Only the two unbiased series
  count toward the rate; the bisection points were selected by walking toward
  failures. Prefill throughput climbs steadily across the healthy range
  (148 → 667 tok/s up to 5,729 tokens) and predicts nothing about the hang.
- **Concurrency / in-flight mix** — clean serial and at 2, 3 and 4 concurrent
  (22.8 / 20.1 / 17.8 tok/s per stream). The one observed wedge was **seven**
  in flight: six short requests arriving against a 512-token generation already
  mid-stream. A later attempt at the same shape did not wedge — it **crashed**
  the deployment outright (`peer_lost`), leaving the orphaned allocation above.
  Note the six requests all returned HTTP 200 in 5.7 s while the server logged
  `500 (unhandled): ... response already started`: headers ship before the
  failure, so **a 200 is not a completion**. Server-side completion counts are
  the only trustworthy measure.

A related trap in test harnesses against this failure mode: "no completion
observed" is true both when a long prompt hangs a healthy engine and when the
deployment never came up at all. A probe that verifies the outcome but not the
starting state collapses those two different failures into one verdict — one of
sixteen probe results in the investigation was exactly that, a deploy failure
wearing a wedge's clothes. Verify live-and-serving (one cheap short request)
before firing the probe that measures anything.

What makes these hard is that **nothing in the metric predicts the cliff**. Both
axes degrade gracefully or improve right up to the failure — prefill throughput
is still climbing at 5.2k tokens and then simply stops completing. There is no
early warning, only a state change.

Neither is visible on a residency gauge. Both are immediately obvious on the
completion counter.

## The checks are not a designed suite

Three independent checks guard what this dashboard claims, and none of them was
planned. Each was forced into existence by a failure that got past everything
already in place:

| check | exists because | blind to |
|---|---|---|
| completion counter / stall test | a screenshot was published of a frozen cluster reading 27.5 tok/s | contaminated history, orphaned GPU |
| chart-window inspection | a capture fired an hour early and passed the health gate while its window was full of reboots | a frozen counter, orphaned GPU |
| driver GPU allocation | 72 GiB stayed allocated with no owning process, invisible to every process-level metric | both of the above |

They are not redundant. In the hour-early capture the health gate passed
*correctly* — the cluster genuinely was healthy at that instant — and only the
chart check could see that the fifteen minutes behind it contained someone
else's wedge and reboots. The gate was not wrong; it was answering a question
that had nothing to do with the defect.

The pattern worth keeping: a check that has never failed has not been tested,
and a check written from a description of a failure is not the same as one
written against the failure itself. Every one of these caught something real
only after something real got past it.

## Interconnect

The Thunderbolt links between these Macs degrade as uptime grows; a reboot has
restored all six every time. Because "the cluster is up" and "the mesh is intact"
are different claims, per-link state is a first-class panel rather than a single
aggregate light. Each node's `en2`–`en7` bridges are shown individually.

## Architecture

```
Linux box                          4× Mac Studio M3 Ultra (512 GB)
┌──────────────────────┐           ┌────────────────────────────┐
│ server/collector.py  │  ssh ────▶│ ~/.mcm/nodestat.sh   ×4    │  every 3.0 s
│   node poll  3.0 s   │  (mux)    │   powermetrics -n1 -i500   │
│   oMLX poll  8.0 s   │           │   vm_stat, ps, ifconfig    │
│ server/model.py      │  ssh ────▶│ ~/.mcm/omlx.sh  (head)     │  every 8.0 s
│ server/server.py:8770│           │   oMLX admin API @ :8000   │
└──────────────────────┘           └────────────────────────────┘
```

SSH connections are multiplexed (`ControlMaster`), so a poll costs no key
exchange. All four nodes are polled in parallel; a full cycle takes about 1.4 s.

Collection is deliberately light — one `powermetrics` sample per node per 3 s is
roughly 0.33 Hz — because this fleet is also used for benchmarking and a heavy
scrape would corrupt someone else's numbers. Polling only runs while the
dashboard is up, and `Stop Monitoring` stops it entirely.

### oMLX specifics

oMLX 0.6.4 binds `127.0.0.1:8000` only, so it is queried by running `curl` on the
head node over SSH rather than from the network. Two credentials are involved and
mixing them returns a confusing 401: `/v1/*` takes `Authorization: Bearer
$(cat ~/.omlx/admin_key)`, while `/admin/api/*` needs the session cookie from
`GET /admin/auto-login?key=…`. There is no `/health` or `/metrics`;
`cluster/runtime` is the closest thing to a live status feed.

oMLX distributed is known to work at world_size 1 and 2 only — 3 and 4 fail
reproducibly. A four-node cluster normally showing two active ranks and two idle
machines is the true state, not a bug in this display.

## Configuration

Environment variables, all optional:

| var | default | meaning |
|---|---|---|
| `MCM_NODES` | `macstudio1,…4` | comma-separated node list |
| `MCM_HEAD` | `macstudio2` | node running the oMLX API |
| `MCM_SSH_USER` / `MCM_SSH_KEY` | `alex` / `~/.ssh/id_ed25519_shared` | SSH identity |
| `MCM_NODE_POLL` / `MCM_OMLX_POLL` | `3.0` / `8.0` | poll intervals, seconds |
| `MCM_HTTP_HOST` / `MCM_HTTP_PORT` | `127.0.0.1` / `8770` | bind address |

Requires passwordless `sudo` for `powermetrics` on each Mac (already configured);
without it the GPU and power figures read zero.

## Endpoints

`GET /api/state` · `GET /api/history` · `GET /api/config` ·
`POST /api/monitoring {"on": bool}`

`/api/state` carries `throughput` (completions in the last 60 s, in-flight
count, `stall_s`, `stalled`) and `orphaned` (hosts holding GPU memory with no
live deployment) alongside the per-node records.

## Verifying a reading is real

The dashboard's completion count is oMLX's own counter read through this
collector — a second *reading* of one source, not a second source. To confirm
a number independently, count completion lines in the engine log on the head
node over the same window. Checked once against a 15-minute window: 52 from
here against 51 from the log, the difference being which side of a 4.5 s
sampling boundary the baseline fell on.

Absolute totals are not comparable — the log is cumulative across every
deployment going back days, this collector counts from its view of the current
one. Compare deltas.
