import SwiftUI
import UserNotifications

// A menu-bar client for the cluster monitor. It renders no cluster telemetry of
// its own — it polls the SAME /api/state the web dashboard serves, so every
// detector (stall, orphan, mesh, offline) is defined once in server/ and both
// clients agree by construction. Point it at the server directly on the LAN, or
// at http://localhost:8770 through an SSH tunnel from off-LAN.

@main
struct MacClusterMonitorApp: App {
    @StateObject private var poller = Poller()

    var body: some Scene {
        MenuBarExtra {
            MenuContent(poller: poller)
        } label: {
            // Menu-bar face: a health-tinted dot plus a terse status, the whole
            // reason to run a native app rather than keep a tab open.
            let v = poller.verdict
            Image(systemName: v.health.symbol)
                .renderingMode(.template)
                .foregroundStyle(color(for: v.health))
            Text(poller.menuBarText)
        }
        .menuBarExtraStyle(.window)
    }

    private func color(for h: Health) -> Color {
        switch h {
        case .ok:   return .green
        case .info: return .green
        case .warn: return .yellow
        case .bad:  return .red
        }
    }
}

struct MenuContent: View {
    @ObservedObject var poller: Poller

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Mac Studio Cluster").font(.headline)
                Spacer()
                Text(poller.lastError == nil ? poller.verdict.headline : "unreachable")
                    .font(.caption).foregroundStyle(.secondary)
            }

            if let s = poller.state {
                ForEach(s.nodes) { n in
                    HStack {
                        Circle().fill(dotColor(n)).frame(width: 7, height: 7)
                        Text(n.host).font(.system(.body, design: .monospaced))
                        if let r = n.role, r != "idle" {
                            Text(r).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(n.online ? "\(Int(n.gpu_pct ?? 0))%" : "—")
                            .font(.system(.body, design: .monospaced))
                            .foregroundStyle(.secondary)
                    }
                }
                Divider()
                HStack {
                    Text("\(s.cluster.nodes_online)/\(s.cluster.nodes_total) nodes")
                    Spacer()
                    Text(String(format: "%.0f%% avg · %.1f W SoC", s.cluster.avg_gpu, s.cluster.soc_w))
                        .foregroundStyle(.secondary)
                }.font(.caption)
                if let model = s.omlx.job?.model {
                    Text("\(model) · \(s.omlx.job?.world_size ?? 0)× \(s.omlx.backend ?? "")")
                        .font(.caption).foregroundStyle(.secondary)
                }
            } else if let e = poller.lastError {
                Text(e).font(.caption).foregroundStyle(.red)
            } else {
                Text("connecting…").font(.caption).foregroundStyle(.secondary)
            }

            Divider()
            HStack {
                TextField("http://localhost:8770", text: $poller.baseURLString)
                    .textFieldStyle(.roundedBorder).font(.caption)
                Button("Open") { if let u = URL(string: poller.baseURLString) { NSWorkspace.shared.open(u) } }
            }
            Button("Quit") { NSApplication.shared.terminate(nil) }
                .keyboardShortcut("q")
        }
        .padding(12)
        .frame(width: 320)
    }

    private func dotColor(_ n: Node) -> Color {
        if !n.online { return .red }
        if n.gpu_orphaned == true { return .red }
        if n.sensors_ok == false { return .yellow }
        return (n.gpu_pct ?? 0) > 50 ? .green : .secondary
    }
}

@MainActor
final class Poller: ObservableObject {
    @Published var state: ClusterState?
    @Published var verdict = Verdict(health: .ok, headline: "connecting…", detail: "")
    @Published var lastError: String?
    @AppStorage("baseURL") var baseURLString = "http://localhost:8770"

    private var lastHealth: Health = .ok
    private var timer: Timer?

    init() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        tick()
        timer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in
            Task { await self?.poll() }
        }
    }

    var menuBarText: String {
        guard let s = state else { return "…" }
        return "\(s.cluster.nodes_online)/\(s.cluster.nodes_total)"
    }

    private func tick() { Task { await poll() } }

    func poll() async {
        guard let url = URL(string: baseURLString + "/api/state") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(from: url)
            let s = try JSONDecoder().decode(ClusterState.self, from: data)
            let v = evaluate(s)
            self.state = s
            self.verdict = v
            self.lastError = nil
            // Fire a notification only on a transition INTO a worse state, so a
            // sustained stall alerts once, not every 3 seconds.
            if v.health > lastHealth && v.health >= .warn {
                notify(v)
            }
            lastHealth = v.health
        } catch {
            self.lastError = "cannot reach \(baseURLString)"
        }
    }

    private func notify(_ v: Verdict) {
        let c = UNMutableNotificationContent()
        c.title = v.headline
        c.body = v.detail
        c.sound = .default
        UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }
}
