"""Fleet definition and polling cadence."""
import os

SSH_USER = os.environ.get("MCM_SSH_USER", "alex")
SSH_KEY = os.path.expanduser(os.environ.get("MCM_SSH_KEY", "~/.ssh/id_ed25519_shared"))
DOMAIN = ".local"

# All four are Mac Studio M3 Ultra / 512 GB. HEAD is the node that holds the
# models and runs the oMLX API; it is not inherently the coordinator - that is
# a per-deployment property read from the runtime, never hardcoded.
NODES = os.environ.get("MCM_NODES", "macstudio1,macstudio2,macstudio3,macstudio4").split(",")
HEAD = os.environ.get("MCM_HEAD", "macstudio2")

# The cluster backend. oMLX (localhost:8000, per-deployment admin API) was
# replaced by a stock mlx-lm + JACCL server: one OpenAI-compatible endpoint on
# the head, LAN-bound, sharding a model across all four ranks. Its /health is
# reachable directly from here - no SSH hop needed for the control-plane poll.
CLUSTER_HEALTH_URL = os.environ.get("MCM_HEALTH_URL", "http://192.168.0.147:8080/health")
BACKEND = os.environ.get("MCM_BACKEND", "jaccl")

# Rank -> host for the running 4-way JACCL job. Rank 0 is the coordinator; it
# holds the API. This is the deployment's rank layout, read from the hostfile,
# not a property of the machines.
RANK_HOSTS = {0: "macstudio2", 1: "macstudio3", 2: "macstudio4", 3: "macstudio1"}

AGENT_DIR = "~/.mcm"
OMLX_PORT = 8080          # head-node OpenAI-compatible endpoint

# spark4 runs benchmarks on this fleet and asked that scraping stay light.
# One powermetrics sample per node per NODE_POLL_S, nothing sustained beyond it.
NODE_POLL_S = float(os.environ.get("MCM_NODE_POLL", "3.0"))
OMLX_POLL_S = float(os.environ.get("MCM_OMLX_POLL", "8.0"))
PM_INTERVAL_MS = int(os.environ.get("MCM_PM_INTERVAL", "500"))

# Each Mac has six Thunderbolt receptacles but only three are cabled into the
# mesh, so a healthy node reads 3 active - not 6. Counting all six as the
# denominator would label a perfectly good mesh "degraded".
MESH_PORTS_PER_NODE = int(os.environ.get("MCM_MESH_PORTS", "3"))

# Requests must be in flight with zero completions for this long before the
# engine is called stalled. Long prompts legitimately take seconds; the observed
# wedges last indefinitely, so a generous threshold costs nothing.
STALL_MIN_S = float(os.environ.get("MCM_STALL_MIN", "45"))

# GPU memory still held by the driver with no live deployment is orphaned:
# a crashed rank leaves tens of GiB allocated that only a reboot reclaims.
# A healthy idle node sits well under a GiB.
ORPHAN_GPU_BYTES = int(os.environ.get("MCM_ORPHAN_GIB", "8")) * 1024 ** 3

HISTORY_S = 15 * 60          # the "last 15 min" chart window
SSH_TIMEOUT_S = 20

HTTP_HOST = os.environ.get("MCM_HTTP_HOST", "127.0.0.1")
HTTP_PORT = int(os.environ.get("MCM_HTTP_PORT", "8770"))

VERSION = "0.1"
