"""Polling loops and in-memory state."""
import json
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from . import config, model, transport


class Collector:
    def __init__(self):
        self._lock = threading.Lock()
        self._nodes = {h: {"host": h, "online": False, "error": "not yet polled"}
                       for h in config.NODES}
        self._omlx = {"ok": False}
        self._history = deque()
        self._monitoring = True
        self._last_poll = {"nodes": 0.0, "omlx": 0.0}
        self._poll_ms = {"nodes": 0, "omlx": 0}
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=len(config.NODES) + 2,
                                        thread_name_prefix="mcm-ssh")
        self._threads = []

    # ---------------------------------------------------------------- polling

    def _fetch_node(self, host):
        cmd = "%s/nodestat.sh %d" % (config.AGENT_DIR, config.PM_INTERVAL_MS)
        ok, out, err = transport.run(host, cmd)
        if not ok:
            return host, {"host": host, "ok": False, "error": err or "ssh failed"}
        out = out.strip()
        if not out.startswith("{"):
            return host, {"host": host, "ok": False,
                          "error": (out or "empty response")[:180]}
        try:
            return host, json.loads(out)
        except json.JSONDecodeError as exc:
            return host, {"host": host, "ok": False, "error": "bad JSON: %s" % exc}

    def _poll_nodes(self):
        t0 = time.time()
        results = dict(self._pool.map(self._fetch_node, config.NODES))
        normalized = [model.normalize_node(results[h], h) for h in config.NODES]
        with self._lock:
            for n in normalized:
                self._nodes[n["host"]] = n
            self._last_poll["nodes"] = time.time()
            self._poll_ms["nodes"] = int((time.time() - t0) * 1000)
            self._append_history(normalized)

    def _poll_omlx(self):
        t0 = time.time()
        import urllib.request
        health, err = None, None
        try:
            with urllib.request.urlopen(config.CLUSTER_HEALTH_URL, timeout=6) as r:
                health = json.loads(r.read())
        except Exception as exc:
            err = "%s: %s" % (type(exc).__name__, exc)
        with self._lock:
            if health is None:
                self._omlx = {"ok": False, "error": err or "no /health response"}
            else:
                self._omlx = model.digest_cluster(health)
            self._last_poll["omlx"] = time.time()
            self._poll_ms["omlx"] = int((time.time() - t0) * 1000)

    def _append_history(self, nodes):
        agg = model.aggregate(nodes)
        now = int(time.time())
        cutoff = now - config.HISTORY_S
        while self._history and self._history[0]["t"] < cutoff:
            self._history.popleft()
        met = (self._omlx.get("metrics") or {}) if self._omlx.get("ok") else {}
        self._history.append({
            "t": now,
            "completed": met.get("requests_completed"),
            "active": met.get("active_requests"),
            "gpu": round(agg["avg_gpu"], 2),
            "cpu": round(agg["avg_cpu"], 2),
            "mem": round(agg["mem_pct"], 3),
            "soc_w": round(agg["soc_w"], 3),
            "per_node": {n["host"]: round(n["gpu_pct"], 1)
                         for n in nodes if n.get("online")},
        })

    # ----------------------------------------------------------------- loops

    def _loop(self, fn, interval_name, interval):
        while not self._stop.is_set():
            if self._monitoring:
                try:
                    fn()
                except Exception as exc:                # never kill the loop
                    print("[mcm] %s poll error: %r" % (interval_name, exc))
            self._stop.wait(interval)

    def start(self):
        specs = [(self._poll_nodes, "nodes", config.NODE_POLL_S),
                 (self._poll_omlx, "omlx", config.OMLX_POLL_S)]
        for fn, name, iv in specs:
            t = threading.Thread(target=self._loop, args=(fn, name, iv),
                                 name="mcm-%s" % name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self):
        self._stop.set()
        self._pool.shutdown(wait=False)
        transport.shutdown()

    # ------------------------------------------------------------------ api

    def set_monitoring(self, on):
        with self._lock:
            self._monitoring = bool(on)
        return self._monitoring

    def state(self):
        with self._lock:
            nodes = [self._nodes[h] for h in config.NODES]
            omlx = dict(self._omlx)
            roles = omlx.get("roles", {}) if omlx.get("ok") else {}
            ranks = omlx.get("ranks", {}) if omlx.get("ok") else {}
            layers = omlx.get("layers", {}) if omlx.get("ok") else {}
            live = bool((omlx.get("job") or {}).get("live"))
            for n in nodes:
                # A node only carries a coordinator/worker badge while the
                # deployment that assigned it is actually live; otherwise it is
                # idle and the badge would be a lie.
                assigned = roles.get(n["host"])
                n["role"] = assigned if (assigned and live) else "idle"
                n["planned_role"] = assigned
                n["rank"] = ranks.get(n["host"])
                n["ports_expected"] = config.MESH_PORTS_PER_NODE
                # Driver holding real memory with nothing deployed to hold it.
                n["gpu_orphaned"] = bool(
                    n.get("online")
                    and not live
                    and n.get("gpu_alloc", 0) > config.ORPHAN_GPU_BYTES
                )
                n["layers"] = layers.get(n["host"])
            # Completions over the last minute, and the stall test: engine
            # saturated, requests in flight, nothing finishing.
            cluster = model.aggregate(nodes)
            done_now = ((omlx.get("metrics") or {}).get("requests_completed")
                        if omlx.get("ok") else None)
            active_now = ((omlx.get("metrics") or {}).get("active_requests") or 0
                          if omlx.get("ok") else 0)
            recent = [s for s in self._history
                      if s.get("completed") is not None and s["t"] >= time.time() - 60]
            # Sum positive increments rather than (last - first): oMLX restarts
            # reset this counter to zero, and a plain subtraction across a
            # reboot yields a large negative "throughput".
            completions_60s = None
            if recent and done_now is not None:
                series = [s["completed"] for s in recent] + [done_now]
                completions_60s = sum(max(0, b - a)
                                      for a, b in zip(series, series[1:]))
            # How long have requests been in flight with NOTHING completing?
            # Walk back to the last sample that showed progress (a completion),
            # an empty queue, or no data. Anything more recent than that is the
            # current no-progress episode.
            #
            # An earlier version required only "5 samples exist with a static
            # counter", which idle and model-load periods satisfy - so it fired
            # the instant any request went in flight. A healthy 6-second prefill
            # tripped it. The counter being static is not evidence of a stall
            # unless work was actually queued for that whole time.
            stall_since = None
            hist = list(self._history)
            for i in range(len(hist) - 1, -1, -1):
                s = hist[i]
                prev = hist[i - 1] if i else None
                progressed = (prev is not None
                              and s.get("completed") is not None
                              and prev.get("completed") is not None
                              and s["completed"] > prev["completed"])
                if s.get("completed") is None or not s.get("active") or progressed:
                    break
                stall_since = s["t"]
            stall_s = (time.time() - stall_since) if stall_since else 0.0

            stalled = bool(
                done_now is not None
                and completions_60s == 0
                and active_now > 0
                and cluster["avg_gpu"] > 40
                and stall_s >= config.STALL_MIN_S
            )
            head_node = next((n for n in nodes if n["host"] == config.HEAD), None)
            return {
                "ts": time.time(),
                "monitoring": self._monitoring,
                "nodes": nodes,
                "cluster": cluster,
                "orphaned": [n["host"] for n in nodes if n.get("gpu_orphaned")],
                "throughput": {"completions_60s": completions_60s,
                               "active": active_now,
                               "completed_total": done_now,
                               "stall_s": round(stall_s, 1),
                               "stalled": stalled},
                "omlx": omlx,
                "head": config.HEAD,
                "port": config.OMLX_PORT,
                "server_uptime_s": (head_node or {}).get("omlx_uptime_s", 0),
                "poll": {"nodes_ms": self._poll_ms["nodes"],
                         "omlx_ms": self._poll_ms["omlx"],
                         "nodes_age_s": time.time() - self._last_poll["nodes"]
                                        if self._last_poll["nodes"] else None,
                         "omlx_age_s": time.time() - self._last_poll["omlx"]
                                       if self._last_poll["omlx"] else None,
                         "interval_s": config.NODE_POLL_S},
                "version": config.VERSION,
            }

    def history(self):
        with self._lock:
            return {"window_s": config.HISTORY_S, "samples": list(self._history)}
