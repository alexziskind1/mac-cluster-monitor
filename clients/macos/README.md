# Mac Studio Cluster Monitor — macOS menu-bar client

A native menu-bar app that consumes the **same `/api/state`** the web dashboard
serves. It adds no telemetry of its own — every detector (stall, orphaned GPU,
mesh, offline) is defined once in `../../server/` and both clients agree by
construction. What native buys you over the browser tab:

- a health-tinted dot in the menu bar you glance at all day, no tab open;
- an OS notification the moment the cluster crosses into a warn/bad state —
  "Engine stalled", "Orphaned GPU memory on macstudio2" — pushed even when you
  are not looking.

## Build & run

```bash
cd clients/macos
swift run          # launches the menu-bar item
```

Requires macOS 13+ (for `MenuBarExtra`) and the Swift toolchain (Xcode or the
command-line tools). Set the server URL in the dropdown — `http://localhost:8770`
when tunnelling from off-LAN (`ssh -L 8770:localhost:8770 alex@<box>`), or the
box's LAN/Tailscale address directly.

## Honest limitations

- **Untested from the authoring environment.** This was scaffolded on a Linux
  box that cannot build or run macOS binaries. It compiles against the documented
  APIs but has not been run; treat the first `swift run` as the real test.
- **Notifications may need a signed bundle.** `UNUserNotificationCenter`
  delivers reliably from a signed, bundled `.app`. A bare `swift run` executable
  may have its notifications suppressed by the system. For dependable alerts,
  wrap it in an Xcode app target with a bundle id and a signing identity. The
  menu-bar status itself works without signing.
- **No dock-hiding yet.** To make it a pure menu-bar agent (no Dock icon), add
  an `Info.plist` with `LSUIElement = true` in an app target, or call
  `NSApp.setActivationPolicy(.accessory)` at launch.
