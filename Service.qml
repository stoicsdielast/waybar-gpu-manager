import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

Item {
  id: root

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")
  readonly property string pycacheDir: (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/omarchy-gpu-manager-pycache"

  property var snapshot: null
  property bool busy: false
  property bool loading: false
  property string feedbackText: ""
  property bool feedbackIsError: false
  property bool needsEpicRestartConfirm: false
  property bool needsHardwareConfirm: false
  property bool _refreshQueued: false
  property bool _wantAppsOnNext: false

  readonly property var dgpu: snapshot && snapshot.dgpu ? snapshot.dgpu : ({})
  readonly property var igpu: snapshot && snapshot.igpu ? snapshot.igpu : ({})
  readonly property var hardwareMode: snapshot && snapshot.hardware_mode ? snapshot.hardware_mode : ({})
  readonly property var powerInfo: snapshot && snapshot.power ? snapshot.power : ({})
  readonly property var fortnite: snapshot && snapshot.fortnite ? snapshot.fortnite : ({})
  readonly property var gamingSession: snapshot && snapshot.gaming_session ? snapshot.gaming_session : ({})
  readonly property var config: snapshot && snapshot.config ? snapshot.config : ({})
  readonly property var processes: snapshot && snapshot.processes ? snapshot.processes : []
  readonly property var apps: snapshot && snapshot.apps ? snapshot.apps : []
  readonly property var quickLaunchers: snapshot && snapshot.quick_launchers ? snapshot.quick_launchers : []
  readonly property string softwareProfile: snapshot && snapshot.software_profile ? String(snapshot.software_profile) : "hybrid"

  readonly property int pollIntervalMs: {
    var activeSec = Math.max(2, Math.min(15, Number(config.active_poll_interval_sec) || 3))
    var idleSec = Math.max(5, Math.min(60, Number(config.idle_poll_interval_sec) || 12))
    var code = snapshot && snapshot.widget ? String(snapshot.widget.code || "idle") : "idle"
    if (code === "active" || code === "expanded") return activeSec * 1000
    if (dgpu && dgpu.awake) return Math.min(idleSec, 6) * 1000
    return idleSec * 1000
  }

  function buildPythonArgs(cliArgs) {
    return [
      "python3", "-I", "-X", "pycache_prefix=" + pycacheDir,
      "-c",
      "import sys; sys.path.insert(0, sys.argv[1]); from gpu_manager.cli import main; raise SystemExit(main(sys.argv[2:]))",
      pluginDir
    ].concat(cliArgs)
  }

  function flash(message, isError) {
    feedbackText = Model.sanitizePlain(message, 180)
    feedbackIsError = !!isError
    feedbackTimer.restart()
  }

  function clearFeedback() {
    feedbackText = ""
    feedbackIsError = false
    feedbackTimer.stop()
  }

  function refresh(includeApps) {
    if (pluginDir === "") return
    if (includeApps) _wantAppsOnNext = true
    if (statusProc.running) {
      _refreshQueued = true
      return
    }
    var flag = _wantAppsOnNext ? "--panel" : "--json"
    _wantAppsOnNext = false
    loading = true
    statusProc.command = buildPythonArgs(["status", flag])
    statusProc.running = true
  }

  function runAction(cliArgs, includeAppsAfter) {
    if (pluginDir === "" || actionProc.running) return
    busy = true
    actionProc._includeAppsAfter = !!includeAppsAfter
    actionProc.command = buildPythonArgs(cliArgs)
    actionProc.running = true
  }

  function setProfile(name) {
    needsHardwareConfirm = false
    runAction([name, "--json"], true)
  }

  function launchFortnite(restartLauncher) {
    var args = ["launch", "fortnite", "--json"]
    if (restartLauncher) args.push("--restart-launcher")
    needsEpicRestartConfirm = false
    runAction(args, true)
  }

  function launchApp(target) {
    runAction(["launch", String(target), "--json"], true)
  }

  function openMonitor() {
    runAction(["monitor", "--json"], false)
  }

  function setAppPreference(desktopId, pref) {
    runAction(["apps", "set", String(desktopId), String(pref), "--json"], true)
  }

  function setConfigValue(key, value) {
    runAction(["config", "set", String(key), String(value), "--json"], true)
  }

  function restoreProfile() {
    runAction(["restore", "--json"], true)
  }

  function triggerHardwareToggle() {
    needsHardwareConfirm = false
    runAction(["hardware-toggle", "--json"], true)
  }

  function _same(a, b) {
    try { return JSON.stringify(a) === JSON.stringify(b) } catch (e) { return false }
  }

  function _applySnapshot(raw) {
    var parsed = Model.parseJsonSafe(raw)
    if (!parsed || !parsed.ok) return
    // Preserve previously loaded apps list when a lightweight bar poll arrives
    if (!parsed.apps && snapshot && snapshot.apps) {
      parsed.apps = snapshot.apps
    }
    if (!_same(snapshot, parsed)) {
      snapshot = parsed
    }
  }

  Timer {
    id: feedbackTimer
    interval: 5000
    repeat: false
    onTriggered: root.feedbackText = ""
  }

  Process {
    id: statusProc
    stdout: StdioCollector {
      onStreamFinished: root._applySnapshot(this.text)
    }
    onExited: {
      root.loading = false
      if (root._refreshQueued) {
        root._refreshQueued = false
        root.refresh(root._wantAppsOnNext)
      }
    }
  }

  Process {
    id: actionProc
    property bool _includeAppsAfter: true
    stdout: StdioCollector {
      onStreamFinished: {
        var parsed = Model.parseJsonSafe(this.text)
        if (!parsed) return
        if (parsed.needs_confirmation && parsed.reason === "epic_wrong_gpu") {
          root.needsEpicRestartConfirm = true
          root.flash(parsed.message || "Epic Games Launcher is running without NVIDIA PRIME.", true)
          return
        }
        if (parsed.ok) {
          var msg = parsed.message || parsed.power_profile_message || parsed.hardware_message || ""
          if (!msg && parsed.profile) msg = "Profile set to " + Model.titleCase(parsed.profile)
          if (!msg && parsed.restored_software_profile) msg = "Restored profile: " + Model.titleCase(parsed.restored_software_profile)
          if (parsed.warnings && parsed.warnings.length > 0) msg = parsed.warnings[0]
          if (msg) root.flash(msg, false)
        } else {
          root.flash(parsed.error || parsed.message || "Action failed", true)
        }
      }
    }
    onExited: {
      root.busy = false
      root.refresh(actionProc._includeAppsAfter)
    }
  }
}
