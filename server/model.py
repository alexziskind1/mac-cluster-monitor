"""Turn raw agent / oMLX output into the shape the dashboard renders."""

from . import config

GIB = 1024 ** 3


def normalize_node(raw, host):
    """One node's nodestat.sh output -> display record."""
    if not raw or not raw.get("ok"):
        return {"host": host, "online": False,
                "error": (raw or {}).get("error", "no response")}

    mem = raw["mem"]
    ps = mem["pagesize"]                       # 16384 on Apple silicon, not 4096
    wired = mem["wired_pages"] * ps
    active = mem["active_pages"] * ps
    inactive = mem["inactive_pages"] * ps
    compressed = mem["compressed_pages"] * ps
    free = mem["free_pages"] * ps
    total = mem["total"]
    used = active + wired + compressed
    model_rss = raw["top_proc"]["rss_kb"] * 1024

    pw = raw["power_mw"]
    links = raw.get("links", [])

    return {
        "host": host,
        "online": True,
        # False when powermetrics did not return a sample. The gauges then read
        # "no sensor" rather than a confident 0.00%, which is indistinguishable
        # from a genuinely idle node.
        "sensors_ok": raw.get("pm_ok", True),
        "ts": raw["ts"],
        "gpu_pct": raw["gpu_pct"],
        "gpu_freq_mhz": raw["gpu_freq_mhz"],
        "cpu_pct": raw["cpu_pct"],
        "cores": raw["cores"],
        # powermetrics reports SoC rails only - CPU + GPU + ANE. This is not
        # wall power: no PSU, fans, display or SSD. At idle it reads ~0.16 W,
        # which is why every label for it says "SoC", never just "power".
        "soc_w": {"cpu": pw["cpu"] / 1000.0, "gpu": pw["gpu"] / 1000.0,
                  "ane": pw["ane"] / 1000.0, "total": pw["combined"] / 1000.0},
        "mem": {
            "total": total, "wired": wired, "active": active,
            "inactive": inactive, "compressed": compressed, "free": free,
            "used": used, "used_pct": 100.0 * used / total if total else 0,
            # On an inference box the number that matters is the resident size
            # of the model process, not wired - wired stays small at 400 GB.
            "model_rss": model_rss,
            "model_rss_pct": 100.0 * model_rss / total if total else 0,
            "top_proc": raw["top_proc"]["name"],
        },
        "links": {
            "ifaces": links,
            "active": sum(1 for l in links if l["status"] == "active"),
            "total": len(links),
        },
        # Driver-held GPU allocation. Distinguishes released from orphaned,
        # which process RSS cannot.
        "gpu_alloc": raw.get("gpu_alloc", 0),
        "gpu_util": raw.get("gpu_util", 0),
        "uptime_s": raw["uptime_s"],
        "omlx_up": raw.get("omlx_up", False),
        "omlx_uptime_s": raw.get("omlx_etime_s", 0),
        "loadavg": raw.get("loadavg", 0),
    }


def _job_sort_key(job):
    return (bool(job.get("live")), job.get("updated_at") or "")


def digest_cluster(health):
    """The JACCL server's /health -> the shape the dashboard renders.

    Unlike oMLX there is no per-deployment admin API, no completion counter and
    no per-rank layer map. What /health does give: liveness, world_size, the
    model, and a queue depth. Everything it cannot report stays None."""
    if not health or not health.get("ok"):
        return {"ok": False, "error": "health not ok"}

    ws = health.get("world_size")
    model_name = health.get("model")
    # A model is being served, so every assigned rank has a role. Rank 0 is the
    # coordinator; the rest are workers. Read from the deployment's rank layout.
    roles, ranks = {}, {}
    for rank, host in config.RANK_HOSTS.items():
        if ws is None or rank < ws:
            roles[host] = "coordinator" if rank == 0 else "worker"
            ranks[host] = rank

    return {
        "ok": True,
        "backend": config.BACKEND,
        "versions": {"omlx": None, "mlx": None, "mlx_lm": None,
                     "python": None, "macos": None},
        "chip": "Apple M3 Ultra",
        "deployments": [{
            "id": model_name or "cluster",
            "model": model_name,
            "backend": config.BACKEND,
            "hosts": [config.RANK_HOSTS[r] for r in sorted(config.RANK_HOSTS)
                      if ws is None or r < ws],
            "world_size": ws,
        }] if model_name else [],
        "job": None if not model_name else {
            "deployment_id": model_name,
            "model": model_name,
            "backend": config.BACKEND,
            "phase": "serving",
            "live": True,
            "world_size": ws,
            "load_stage": "ready",
            "error": None,
            "updated_at": None,
        },
        "roles": roles, "ranks": ranks, "layers": {},
        # No completion counter on this backend; queue depth is the only live
        # work signal it exposes. completions/min and the stall test have no
        # source here and degrade to "unavailable" rather than a false zero.
        "metrics": {
            "active_requests": health.get("queue_size", 0),
            "requests_completed": None,
            "requests_failed": None,
            "decode_tps": 0,
            "prompt_tokens": None,
            "completion_tokens": None,
        },
        "link": {"state": config.BACKEND, "title": "%s fabric" % config.BACKEND.upper(),
                 "backend": config.BACKEND, "ready": True, "detail": None},
        "peers": None, "peers_healthy": None,
        "models": [model_name] if model_name else [],
        "capabilities": {"thinking": health.get("thinking"),
                         "tool_calling": health.get("tool_calling")},
    }


def digest_omlx(env):
    """The oMLX admin envelope -> deployments, live job, roles, link state."""
    if not env:
        return {"ok": False}

    runtime = env.get("runtime") or {}
    jobs = runtime.get("jobs") or []
    jobs = sorted(jobs, key=_job_sort_key, reverse=True)
    live = next((j for j in jobs if j.get("live")), None)

    # Only a LIVE job describes the cluster. This list retains dead jobs for
    # weeks, and `phase` carries no liveness information - a job that died
    # 17 days ago can still read phase "ready". Deriving anything from the most
    # recent job rather than the live one produces a coherent, false claim.
    # Liveness comes from `live`, never from `phase`.
    current = live

    # Role is per-deployment, never a property of the machine. Rank 0 is the
    # coordinator; every other assigned rank is a worker; unassigned is idle.
    roles, ranks, layers = {}, {}, {}
    if current:
        for a in current.get("assignments") or []:
            nid = a["node_id"].split(".")[0]
            ranks[nid] = a["rank"]
            roles[nid] = "coordinator" if a["rank"] == 0 else "worker"
            layers[nid] = {"start": a.get("start_layer"), "end": a.get("end_layer"),
                           "count": a.get("layer_count"),
                           "planned_bytes": a.get("planned_weight_bytes")}

    deps = (env.get("deployments") or {}).get("deployments") or []
    status = env.get("status") or {}
    rt = status.get("runtime") or {}
    link = env.get("link") or {}
    metrics = (current or {}).get("metrics") or {}
    models = [m["id"] for m in ((env.get("models") or {}).get("data") or [])]

    return {
        "ok": True,
        "ts": env.get("ts"),
        "versions": {"omlx": rt.get("omlx_version"), "mlx": rt.get("mlx_version"),
                     "mlx_lm": rt.get("mlx_lm_version"), "python": rt.get("python_version"),
                     "macos": rt.get("macos_version")},
        "chip": (status.get("node") or {}).get("chip_name"),
        "deployments": [{
            "id": d["deployment_id"],
            "model": d["model"].rsplit("/", 1)[-1],
            "backend": d.get("backend"),
            "hosts": [h["node_id"] for h in d.get("hosts") or []],
            "world_size": len(d.get("assignments") or []),
        } for d in deps],
        "job": None if not current else {
            "deployment_id": current["deployment_id"],
            "model": (current.get("model") or "").rsplit("/", 1)[-1],
            "backend": current.get("backend"),
            "phase": current.get("phase"),
            "live": bool(current.get("live")),
            "world_size": current.get("world_size"),
            "load_stage": current.get("load_stage"),
            "error": current.get("error"),
            "updated_at": current.get("updated_at"),
        },
        "last_job": None if live or not jobs else {
            "deployment_id": jobs[0]["deployment_id"],
            "model": (jobs[0].get("model") or "").rsplit("/", 1)[-1],
            "phase": jobs[0].get("phase"),          # NOT a liveness signal
            "updated_at": jobs[0].get("updated_at"),
            "error": jobs[0].get("error"),
        },
        "dead_jobs": sum(1 for j in jobs if not j.get("live")),
        "roles": roles, "ranks": ranks, "layers": layers,
        "metrics": {
            "active_requests": metrics.get("active_requests", 0),
            "requests_completed": metrics.get("requests_completed", 0),
            "requests_failed": metrics.get("requests_failed", 0),
            "decode_tps": metrics.get("aggregate_decode_tps", 0) or 0,
            "prompt_tokens": metrics.get("prompt_tokens_total", 0),
            "completion_tokens": metrics.get("completion_tokens_total", 0),
        },
        "link": {"state": link.get("state"), "title": link.get("title"),
                 "backend": link.get("backend"), "ready": bool(link.get("ready")),
                 "detail": link.get("detail")},
        "peers": (env.get("peers") or {}).get("summary"),
        "peers_healthy": (env.get("peers") or {}).get("healthy"),
        "models": models,
    }


def aggregate(nodes):
    """Cluster-wide rollup for the header pill and the bottom stat panel."""
    up = [n for n in nodes if n.get("online")]
    n_up = len(up)
    total_mem = sum(n["mem"]["total"] for n in up)
    used_mem = sum(n["mem"]["used"] for n in up)
    return {
        "nodes_online": n_up,
        "nodes_total": len(nodes),
        "avg_gpu": (sum(n["gpu_pct"] for n in up) / n_up) if n_up else 0.0,
        "avg_cpu": (sum(n["cpu_pct"] for n in up) / n_up) if n_up else 0.0,
        "soc_w": sum(n["soc_w"]["total"] for n in up),
        "mem_used": used_mem,
        "mem_total": total_mem,
        "mem_pct": (100.0 * used_mem / total_mem) if total_mem else 0.0,
        "wired": sum(n["mem"]["wired"] for n in up),
        "model_rss": sum(n["mem"]["model_rss"] for n in up),
        "links_active": sum(n["links"]["active"] for n in up),
        "links_total": sum(n["links"]["total"] for n in up),
        # Two active endpoints make one link. The mesh is full when every node
        # has its cabled ports up, not when every receptacle is occupied.
        "mesh_links": sum(n["links"]["active"] for n in up) // 2,
        "mesh_expected": len(nodes) * config.MESH_PORTS_PER_NODE // 2,
        "ports_expected": config.MESH_PORTS_PER_NODE,
    }
