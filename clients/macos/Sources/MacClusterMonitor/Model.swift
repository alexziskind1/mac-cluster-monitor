import Foundation

// Mirrors the fields this client reads from the server's /api/state. The full
// payload is much larger; Decodable ignores everything not declared here, so
// the server can grow without breaking the app.

struct ClusterState: Decodable {
    let nodes: [Node]
    let cluster: Cluster
    let omlx: Backend
    let orphaned: [String]
    let throughput: Throughput
}

struct Node: Decodable, Identifiable {
    var id: String { host }
    let host: String
    let online: Bool
    let gpu_pct: Double?
    let role: String?
    let gpu_orphaned: Bool?
    let sensors_ok: Bool?
}

struct Cluster: Decodable {
    let nodes_online: Int
    let nodes_total: Int
    let avg_gpu: Double
    let soc_w: Double
    let mesh_links: Int?
    let mesh_expected: Int?
}

struct Backend: Decodable {
    let ok: Bool
    let backend: String?
    let job: Job?
}

struct Job: Decodable {
    let model: String?
    let world_size: Int?
    let live: Bool?
}

struct Throughput: Decodable {
    let stalled: Bool?
    let completions_60s: Int?
    let active: Int?
}

// The single health verdict the menu-bar dot reflects, worst-first. This is the
// whole point of the native client: turn the dashboard's detectors into one
// glanceable colour and an OS notification, rather than a page to stare at.
enum Health: Int, Comparable {
    case ok = 0, info, warn, bad
    static func < (l: Health, r: Health) -> Bool { l.rawValue < r.rawValue }

    var symbol: String {   // SF Symbol tinted by the dot colour
        switch self {
        case .ok:   return "circle.fill"
        case .info: return "circle.fill"
        case .warn: return "exclamationmark.triangle.fill"
        case .bad:  return "xmark.octagon.fill"
        }
    }
}

struct Verdict {
    let health: Health
    let headline: String       // menu-bar text + notification title
    let detail: String
}

// Same precedence the web header uses: a stall or an orphan outranks a missing
// node, which outranks all-clear. Kept in one place so both clients agree.
func evaluate(_ s: ClusterState) -> Verdict {
    if s.throughput.stalled == true {
        return Verdict(health: .bad,
                       headline: "Engine stalled",
                       detail: "\(s.throughput.active ?? 0) in flight, 0 completed/min")
    }
    if !s.orphaned.isEmpty {
        return Verdict(health: .bad,
                       headline: "Orphaned GPU memory",
                       detail: "on \(s.orphaned.joined(separator: ", ")) — needs a reboot")
    }
    if s.cluster.nodes_online < s.cluster.nodes_total {
        let off = s.nodes.filter { !$0.online }.map { $0.host }
        return Verdict(health: .warn,
                       headline: "\(s.cluster.nodes_online)/\(s.cluster.nodes_total) nodes online",
                       detail: "offline: \(off.joined(separator: ", "))")
    }
    if let m = s.cluster.mesh_links, let e = s.cluster.mesh_expected, m < e {
        return Verdict(health: .warn, headline: "Mesh degraded",
                       detail: "\(m)/\(e) links up")
    }
    let model = s.omlx.job?.model ?? "no model"
    return Verdict(health: .ok,
                   headline: "\(s.cluster.nodes_online)/\(s.cluster.nodes_total) nodes · \(Int(s.cluster.avg_gpu))% GPU",
                   detail: model)
}
