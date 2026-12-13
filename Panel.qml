import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Panel {
  id: root
  moduleName: "mohanx13.gpu-manager"
  ipcTarget: "mohanx13.gpu-manager"
  manageIpc: false

  // Preview properties for `omarchy agent look plugin --set ...` visual verification
  property string previewState: ""
  property int previewUtilization: 78
  property int previewTemperature: 72
  property bool previewShowTemp: false

  // Panel navigation: "overview" | "apps" | "settings"
  property string activeTab: "overview"

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color accentColor: Commons.Color.accent
  readonly property color warningColor: Commons.Color.warning
  readonly property color urgentColor: bar ? bar.urgent : Commons.Color.urgent
  readonly property color dimColor: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property bool effectiveShowTemp: root.previewShowTemp
    || setting("showTemperature", false) === true
    || (svc.config && svc.config.show_temperature_in_bar === true)

  readonly property var widgetModel: Model.effectiveWidget(
    svc.snapshot,
    root.previewState,
    root.previewUtilization,
    root.previewTemperature,
    root.effectiveShowTemp
  )

  readonly property string barLabelText: Model.barDisplayText(widgetModel, bar ? bar.vertical : false)
  readonly property string barGlyphText: Model.barGlyph(widgetModel.code)
  readonly property color barStateColor: {
    if (widgetModel.severity === "urgent") return root.urgentColor
    if (widgetModel.severity === "warning") return root.warningColor
    if (widgetModel.severity === "accent") return Style.selectedStateColor(root.barForeground, root.accentColor)
    return root.barForeground
  }
  readonly property bool barDimmed: widgetModel.severity === "dim"
  readonly property real openPanelIndicatorWidth: !(bar && bar.vertical) ? button.labelWidth : 0

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  Service {
    id: svc
  }

  // Expose service for testing & debugging
  property alias service: svc

  function openTab(tabName) {
    activeTab = tabName || "overview"
    svc.needsHardwareConfirm = false
    svc.needsEpicRestartConfirm = false
    root.open()
    svc.refresh(true)
  }

  function toggleTab(tabName) {
    if (root.opened && (!tabName || root.activeTab === tabName)) {
      root.close()
    } else {
      root.openTab(tabName || "overview")
    }
  }

  onOpenedChanged: {
    if (opened) {
      svc.refresh(true)
      Qt.callLater(function() {
        if (panel.loadedContent && panel.loadedContent.focusTargetItem) {
          panel.loadedContent.focusTargetItem.forceActiveFocus()
        }
      })
    } else {
      svc.needsHardwareConfirm = false
      svc.needsEpicRestartConfirm = false
    }
  }

  Component.onCompleted: {
    if (root.previewState === "") svc.refresh(false)
  }

  IpcHandler {
    target: root.ipcTarget
    function open(): void { root.openTab("overview") }
    function close(): void { root.close() }
    function show(): void { root.openTab("overview") }
    function hide(): void { root.close() }
    function toggle(): void { root.toggleTab("overview") }
    function page(name: string): string {
      if (name !== "overview" && name !== "apps" && name !== "settings") return "unknown page"
      root.openTab(name)
      return "ok"
    }
    function refresh(): string { svc.refresh(root.opened); return "ok" }
    function profile(name: string): string {
      if (name !== "eco" && name !== "hybrid" && name !== "gaming") return "unknown profile"
      svc.setProfile(name)
      return "ok"
    }
    function launchFortnite(): string { svc.launchFortnite(false); return "ok" }
    function monitor(): string { svc.openMonitor(); return "ok" }
  }

  // Adaptive, battery-safe polling timer (never wakes a suspended dGPU — enforced in Python backend)
  Timer {
    id: pollTimer
    interval: root.opened
      ? (svc.dgpu && svc.dgpu.awake ? Math.max(2000, Math.min(5000, svc.pollIntervalMs)) : 10000)
      : svc.pollIntervalMs
    repeat: true
    running: root.previewState === ""
    onTriggered: svc.refresh(root.opened)
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: (bar && bar.vertical) ? root.barLabelText : (root.barGlyphText + " " + root.barLabelText)
    foreground: root.barStateColor
    activeColor: root.urgentColor
    active: root.widgetModel.severity === "urgent"
    dimmed: root.barDimmed
    tooltipText: Model.buildTooltip(svc.snapshot, strings.t("tooltip.hint"))
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.openTab("settings")
      } else if (mouseButton === Qt.MiddleButton) {
        svc.openMonitor()
      } else {
        root.toggleTab("overview")
      }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent ? panel.loadedContent.focusTargetItem : null
    contentWidth: panel.fittedContentWidth(Style.space(400))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(620))

    content: Component {
      Item {
        id: panelBody
        property alias focusTargetItem: keyCatcher
        implicitWidth: Style.space(380)
        implicitHeight: mainColumn.implicitHeight

        PanelKeyCatcher {
          id: keyCatcher
          anchors.fill: parent
          onCloseRequested: root.close()
          onTabRequested: function(direction) { root.switchPanel(direction) }
          onTextKey: function(t) {
            var k = String(t || "").toLowerCase()
            if (k === "r") svc.refresh(true)
            else if (k === "1") root.activeTab = "overview"
            else if (k === "2") { root.activeTab = "apps"; svc.refresh(true) }
            else if (k === "3") root.activeTab = "settings"
          }

          Flickable {
            id: flick
            anchors.fill: parent
            contentWidth: width
            contentHeight: mainColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            interactive: contentHeight > height
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
              id: mainColumn
              x: Style.space(2)
              width: flick.width - Style.space(4)
              spacing: Style.space(10)

              // ---- Hero Header ----
              PanelHero {
                width: parent.width
                foreground: root.foreground
                fontFamily: root.fontFamily
                title: Model.sanitizePlain(svc.dgpu.name || strings.t("plugin.title"), 44)
                detail: Model.sanitizePlain(svc.hardwareMode.mode || "Hybrid", 18)
                meta: {
                  var parts = []
                  if (svc.dgpu.runtime_label) parts.push(svc.dgpu.runtime_label)
                  if (svc.dgpu.driver_version) parts.push("Driver " + svc.dgpu.driver_version)
                  return parts.join(" \u00B7 ")
                }
                iconComponent: Component {
                  PlainText {
                    text: root.barGlyphText
                    color: root.barStateColor
                    font.pixelSize: Style.font.display
                  }
                }
                trailingControl: Component {
                  PanelActionButton {
                    iconText: "\u{F0450}"
                    tooltipText: strings.t("action.refresh")
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                    enabled: !svc.loading
                    onClicked: svc.refresh(true)
                  }
                }
              }

              // Integrated GPU + Power profile / Charger status line (no truncation)
              RowLayout {
                width: parent.width
                spacing: Style.space(8)
                PlainText {
                  Layout.fillWidth: true
                  text: "iGPU: " + Model.sanitizePlain(svc.igpu.name || "Unknown", 42)
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                  elide: Text.ElideRight
                }
                PlainText {
                  text: {
                    var p = []
                    if (svc.powerInfo.profile_active) p.push(Model.titleCase(svc.powerInfo.profile_active))
                    if (svc.powerInfo.on_ac === true) p.push(strings.t("power.ac"))
                    else if (svc.powerInfo.on_ac === false && svc.powerInfo.battery_percent !== null && svc.powerInfo.battery_percent !== undefined) {
                      p.push(strings.t("power.battery").arg(Commons.I18n.formatNumber(svc.powerInfo.battery_percent)))
                    }
                    return p.join(" \u00B7 ")
                  }
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                }
              }

              // ---- Navigation Tabs ----
              RowLayout {
                width: parent.width
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  text: strings.t("tab.overview")
                  selected: root.activeTab === "overview"
                  bordered: true
                  foreground: root.foreground
                  accent: root.accentColor
                  fontFamily: root.fontFamily
                  onClicked: root.activeTab = "overview"
                }
                Button {
                  Layout.fillWidth: true
                  text: strings.t("tab.apps")
                  selected: root.activeTab === "apps"
                  bordered: true
                  foreground: root.foreground
                  accent: root.accentColor
                  fontFamily: root.fontFamily
                  onClicked: {
                    root.activeTab = "apps"
                    if (!svc.apps || svc.apps.length === 0) svc.refresh(true)
                  }
                }
                Button {
                  Layout.fillWidth: true
                  text: strings.t("tab.settings")
                  selected: root.activeTab === "settings"
                  bordered: true
                  foreground: root.foreground
                  accent: root.accentColor
                  fontFamily: root.fontFamily
                  onClicked: root.activeTab = "settings"
                }
              }

              // ---- Restart Required Warning ----
              BorderSurface {
                visible: svc.hardwareMode.restart_required === true
                width: parent.width
                implicitHeight: restartRow.implicitHeight + Style.space(12)
                color: Util.alpha(root.warningColor, 0.14)
                borderSpec: Border.controlSpec("normal", root.warningColor, root.warningColor)
                radius: Style.cornerRadius

                RowLayout {
                  id: restartRow
                  anchors.fill: parent
                  anchors.margins: Style.space(6)
                  spacing: Style.space(6)

                  PlainText {
                    text: "\u{F0709}"
                    color: root.warningColor
                    font.pixelSize: Style.font.icon
                  }
                  PlainText {
                    Layout.fillWidth: true
                    text: strings.t("hardware.restartNotice")
                    color: root.foreground
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.WordWrap
                  }
                }
              }

              // ---- Action Feedback Banner ----
              BorderSurface {
                visible: svc.feedbackText !== ""
                width: parent.width
                implicitHeight: fbText.implicitHeight + Style.space(12)
                color: Util.alpha(svc.feedbackIsError ? root.urgentColor : root.accentColor, 0.14)
                borderSpec: Border.controlSpec("normal", svc.feedbackIsError ? root.urgentColor : root.accentColor, root.accentColor)
                radius: Style.cornerRadius

                PlainText {
                  id: fbText
                  anchors.fill: parent
                  anchors.margins: Style.space(6)
                  text: svc.feedbackText
                  color: root.foreground
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                }
              }

              // ---- Inline Epic Wrong-GPU Restart Confirmation ----
              BorderSurface {
                visible: svc.needsEpicRestartConfirm || (root.activeTab === "overview" && svc.fortnite.epic_wrong_gpu === true)
                width: parent.width
                implicitHeight: epicConfirmCol.implicitHeight + Style.space(14)
                color: Util.alpha(root.warningColor, 0.12)
                borderSpec: Border.controlSpec("normal", root.warningColor, root.warningColor)
                radius: Style.cornerRadius

                Column {
                  id: epicConfirmCol
                  anchors.fill: parent
                  anchors.margins: Style.space(7)
                  spacing: Style.space(6)

                  PlainText {
                    width: parent.width
                    text: strings.t("fortnite.wrongGpu")
                    color: root.foreground
                    font.pixelSize: Style.font.caption
                    font.bold: true
                    wrapMode: Text.WordWrap
                  }
                  RowLayout {
                    width: parent.width
                    spacing: Style.space(6)
                    Button {
                      Layout.fillWidth: true
                      text: strings.t("fortnite.restartConfirm")
                      iconText: "\u{F0709}"
                      bordered: true
                      selected: true
                      foreground: root.foreground
                      accent: root.warningColor
                      fontFamily: root.fontFamily
                      enabled: !svc.busy
                      onClicked: svc.launchFortnite(true)
                    }
                    Button {
                      visible: svc.needsEpicRestartConfirm
                      text: strings.t("fortnite.cancel")
                      bordered: true
                      foreground: root.foreground
                      accent: root.accentColor
                      fontFamily: root.fontFamily
                      onClicked: svc.needsEpicRestartConfirm = false
                    }
                  }
                }
              }

              PanelSeparator { foreground: root.foreground }

              // ===============================================================
              // TAB 1: OVERVIEW
              // ===============================================================
              Column {
                visible: root.activeTab === "overview"
                width: parent.width
                spacing: Style.space(10)

                // ---- Performance Metrics ----
                PanelSectionHeader {
                  text: strings.t("section.metrics")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                Column {
                  visible: svc.dgpu.metrics_available === true
                  width: parent.width
                  spacing: Style.space(8)

                  MetricBar {
                    width: parent.width
                    label: strings.t("metric.utilization")
                    valueText: svc.dgpu.utilization_gpu !== null && svc.dgpu.utilization_gpu !== undefined
                      ? Commons.I18n.formatNumber(svc.dgpu.utilization_gpu) + "%"
                      : "\u2014"
                    fraction: Model.utilFraction(svc.dgpu)
                    barColor: root.accentColor
                  }

                  MetricBar {
                    width: parent.width
                    label: strings.t("metric.temperature")
                    valueText: svc.dgpu.temperature_c !== null && svc.dgpu.temperature_c !== undefined
                      ? Commons.I18n.formatNumber(svc.dgpu.temperature_c) + "\u00B0C"
                      : "\u2014"
                    fraction: Model.tempFraction(svc.dgpu)
                    barColor: (svc.dgpu.temperature_c || 0) >= 85 ? root.urgentColor
                      : ((svc.dgpu.temperature_c || 0) >= 75 ? root.warningColor : root.accentColor)
                  }

                  MetricBar {
                    width: parent.width
                    label: strings.t("metric.vram")
                    valueText: (svc.dgpu.memory_used_mib !== null && svc.dgpu.memory_total_mib)
                      ? Commons.I18n.formatNumber(svc.dgpu.memory_used_mib) + " / " + Commons.I18n.formatNumber(svc.dgpu.memory_total_mib) + " MiB"
                      : "\u2014"
                    fraction: Model.vramFraction(svc.dgpu)
                    barColor: root.accentColor
                  }

                  RowLayout {
                    width: parent.width
                    PlainText {
                      text: strings.t("metric.power")
                      color: root.dimColor
                      font.pixelSize: Style.font.caption
                    }
                    Item { Layout.fillWidth: true }
                    PlainText {
                      text: {
                        var p = svc.dgpu.power_draw_w
                        var pStr = (p !== null && p !== undefined) ? Commons.I18n.formatNumber(p, 1) + " W" : "\u2014"
                        if (svc.dgpu.pstate) pStr += " \u00B7 " + Model.sanitizePlain(svc.dgpu.pstate, 10)
                        return pStr
                      }
                      color: root.foreground
                      font.pixelSize: Style.font.caption
                      font.bold: true
                    }
                  }
                }

                // Honest suspended / disabled / unavailable message
                PlainText {
                  visible: svc.dgpu.metrics_available !== true
                  width: parent.width
                  text: {
                    if (!svc.dgpu.present || String(svc.hardwareMode.mode || "").toLowerCase() === "integrated") {
                      return strings.t("metric.disabled")
                    }
                    if (!svc.dgpu.awake) return strings.t("metric.suspended")
                    if (svc.dgpu.error) return strings.t("metric.unavailable") + ": " + Model.sanitizePlain(svc.dgpu.error, 120)
                    return strings.t("metric.unavailable")
                  }
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                }

                PanelSeparator { foreground: root.foreground }

                // ---- GPU Profile Selector ----
                PanelSectionHeader {
                  text: strings.t("section.profiles")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                RowLayout {
                  width: parent.width
                  spacing: Style.space(6)

                  Button {
                    Layout.fillWidth: true
                    text: strings.t("profile.eco")
                    iconText: "\u{F032A}"
                    selected: svc.softwareProfile === "eco"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.setProfile("eco")
                  }
                  Button {
                    Layout.fillWidth: true
                    text: strings.t("profile.hybrid")
                    iconText: "\u{F062E}"
                    selected: svc.softwareProfile === "hybrid"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.setProfile("hybrid")
                  }
                  Button {
                    Layout.fillWidth: true
                    text: strings.t("profile.gaming")
                    iconText: "\u{F0297}"
                    selected: svc.softwareProfile === "gaming"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.setProfile("gaming")
                  }
                }

                RowLayout {
                  width: parent.width
                  spacing: Style.space(6)
                  PlainText {
                    Layout.fillWidth: true
                    text: strings.t("profile.note")
                    color: root.dimColor
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.WordWrap
                  }
                  Button {
                    visible: svc.gamingSession.active === true
                    text: strings.t("profile.restore")
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.restoreProfile()
                  }
                }

                PanelSeparator { foreground: root.foreground }

                // ---- Quick Game Launchers (Fortnite First-Class) ----
                RowLayout {
                  width: parent.width
                  PanelSectionHeader {
                    text: strings.t("section.launchers")
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                  }
                  Item { Layout.fillWidth: true }
                  BorderSurface {
                    visible: svc.fortnite.fortnite_running === true
                    implicitWidth: fnBadge.implicitWidth + Style.space(10)
                    implicitHeight: fnBadge.implicitHeight + Style.space(4)
                    radius: Style.cornerRadius
                    color: Util.alpha(svc.fortnite.fortnite_verified_nvidia ? root.accentColor : root.warningColor, 0.18)
                    borderSpec: Border.controlSpec(
                      "normal",
                      svc.fortnite.fortnite_verified_nvidia ? root.accentColor : root.warningColor,
                      root.accentColor
                    )
                    PlainText {
                      id: fnBadge
                      anchors.centerIn: parent
                      text: svc.fortnite.fortnite_verified_nvidia
                        ? ("\u{F0565} " + strings.t("fortnite.verified"))
                        : strings.t("fortnite.running")
                      color: root.foreground
                      font.pixelSize: Style.font.caption
                      font.bold: true
                    }
                  }
                }

                RowLayout {
                  width: parent.width
                  spacing: Style.space(6)

                  Button {
                    Layout.fillWidth: true
                    text: strings.t("launch.fortnite")
                    iconText: "\u{F14DE}"
                    selected: svc.fortnite.fortnite_verified_nvidia === true
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy && svc.fortnite.epic_installed === true
                    onClicked: svc.launchFortnite(false)
                  }
                  Button {
                    text: strings.t("launch.steam")
                    iconText: "\u{F040A}"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.launchApp("steam")
                  }
                  Button {
                    text: strings.t("launch.monitor")
                    iconText: "\u{F012A}"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    onClicked: { svc.openMonitor(); root.close() }
                  }
                }

                PanelSeparator { foreground: root.foreground }

                // ---- Active GPU Processes ----
                RowLayout {
                  width: parent.width
                  PanelSectionHeader {
                    text: strings.t("section.processes")
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                  }
                  Item { Layout.fillWidth: true }
                  PlainText {
                    visible: svc.processes.length > 0
                    text: strings.tn("processes.count", svc.processes.length).arg(Commons.I18n.formatNumber(svc.processes.length))
                    color: root.dimColor
                    font.pixelSize: Style.font.caption
                  }
                }

                PlainText {
                  visible: svc.processes.length === 0
                  width: parent.width
                  text: strings.t("processes.empty")
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                }

                Column {
                  visible: svc.processes.length > 0
                  width: parent.width
                  spacing: Style.space(4)

                  Repeater {
                    model: svc.processes.slice(0, 6)
                    RowLayout {
                      required property var modelData
                      width: parent.width
                      spacing: Style.space(6)

                      PlainText {
                        text: "[" + Model.sanitizePlain(modelData.type || "G", 4) + "]"
                        color: root.accentColor
                        font.pixelSize: Style.font.caption
                        font.bold: true
                      }
                      PlainText {
                        Layout.fillWidth: true
                        text: Model.sanitizePlain(modelData.name || "process", 48)
                        color: root.foreground
                        font.pixelSize: Style.font.caption
                        elide: Text.ElideRight
                      }
                      PlainText {
                        text: modelData.memory_mib !== null && modelData.memory_mib !== undefined
                          ? Commons.I18n.formatNumber(modelData.memory_mib) + " MiB"
                          : "PID " + Commons.I18n.formatNumber(modelData.pid || 0)
                        color: root.dimColor
                        font.pixelSize: Style.font.caption
                      }
                    }
                  }
                }
              }

              // ===============================================================
              // TAB 2: APPLICATION PREFERENCES
              // ===============================================================
              Column {
                visible: root.activeTab === "apps"
                width: parent.width
                spacing: Style.space(8)

                PanelSectionHeader {
                  text: strings.t("section.apps")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                PlainText {
                  width: parent.width
                  text: strings.t("apps.note")
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                }

                PlainText {
                  visible: svc.apps.length === 0
                  width: parent.width
                  text: strings.t("apps.empty")
                  color: root.dimColor
                  font.pixelSize: Style.font.caption
                }

                Column {
                  width: parent.width
                  spacing: Style.space(6)

                  Repeater {
                    model: svc.apps.slice(0, 14)
                    BorderSurface {
                      required property var modelData
                      width: parent.width
                      implicitHeight: appRow.implicitHeight + Style.space(10)
                      color: Util.alpha(root.foreground, 0.04)
                      borderSpec: Border.controlSpec("normal", root.foreground, root.accentColor)
                      radius: Style.cornerRadius

                      RowLayout {
                        id: appRow
                        anchors.fill: parent
                        anchors.margins: Style.space(5)
                        spacing: Style.space(6)

                        Column {
                          Layout.fillWidth: true
                          spacing: Style.space(1)
                          PlainText {
                            width: parent.width
                            text: Model.sanitizePlain(modelData.name, 36)
                            color: root.foreground
                            font.pixelSize: Style.font.body
                            elide: Text.ElideRight
                          }
                          PlainText {
                            width: parent.width
                            text: Model.sanitizePlain(modelData.desktop_id, 42)
                            color: root.dimColor
                            font.pixelSize: Style.font.caption
                            elide: Text.ElideRight
                          }
                        }

                        Row {
                          spacing: Style.space(3)
                          Button {
                            text: strings.t("apps.pref.default")
                            fontSize: Style.font.caption
                            horizontalPadding: Style.space(6)
                            verticalPadding: Style.space(3)
                            selected: modelData.preference === "default"
                            bordered: true
                            foreground: root.foreground
                            accent: root.accentColor
                            fontFamily: root.fontFamily
                            enabled: !svc.busy
                            onClicked: svc.setAppPreference(modelData.desktop_id, "default")
                          }
                          Button {
                            text: strings.t("apps.pref.igpu")
                            fontSize: Style.font.caption
                            horizontalPadding: Style.space(6)
                            verticalPadding: Style.space(3)
                            selected: modelData.preference === "igpu"
                            bordered: true
                            foreground: root.foreground
                            accent: root.accentColor
                            fontFamily: root.fontFamily
                            enabled: !svc.busy
                            onClicked: svc.setAppPreference(modelData.desktop_id, "igpu")
                          }
                          Button {
                            text: strings.t("apps.pref.nvidia")
                            fontSize: Style.font.caption
                            horizontalPadding: Style.space(6)
                            verticalPadding: Style.space(3)
                            selected: modelData.preference === "nvidia"
                            bordered: true
                            foreground: root.foreground
                            accent: root.accentColor
                            fontFamily: root.fontFamily
                            enabled: !svc.busy
                            onClicked: svc.setAppPreference(modelData.desktop_id, "nvidia")
                          }
                        }
                      }
                    }
                  }
                }
              }

              // ===============================================================
              // TAB 3: SETTINGS & HARDWARE CONTROLS
              // ===============================================================
              Column {
                visible: root.activeTab === "settings"
                width: parent.width
                spacing: Style.space(8)

                PanelSectionHeader {
                  text: strings.t("section.automation")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.autoGaming")
                  checked: svc.config.auto_gaming_mode !== false
                  busy: svc.busy
                  onToggled: svc.setConfigValue("auto_gaming_mode", !(svc.config.auto_gaming_mode !== false))
                }
                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.switchPower")
                  checked: svc.config.switch_power_profile_on_gaming !== false
                  busy: svc.busy
                  onToggled: svc.setConfigValue("switch_power_profile_on_gaming", !(svc.config.switch_power_profile_on_gaming !== false))
                }
                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.restorePower")
                  checked: svc.config.restore_power_profile_after_gaming !== false
                  busy: svc.busy
                  onToggled: svc.setConfigValue("restore_power_profile_after_gaming", !(svc.config.restore_power_profile_after_gaming !== false))
                }
                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.warnBattery")
                  checked: svc.config.warn_gaming_on_battery !== false
                  busy: svc.busy
                  onToggled: svc.setConfigValue("warn_gaming_on_battery", !(svc.config.warn_gaming_on_battery !== false))
                }
                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.notifyVerified")
                  checked: svc.config.notify_gpu_verified !== false
                  busy: svc.busy
                  onToggled: svc.setConfigValue("notify_gpu_verified", !(svc.config.notify_gpu_verified !== false))
                }

                PanelSeparator { foreground: root.foreground }

                PanelSectionHeader {
                  text: strings.t("section.display")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                SettingToggleRow {
                  width: parent.width
                  label: strings.t("settings.showTemp")
                  checked: svc.config.show_temperature_in_bar === true
                  busy: svc.busy
                  onToggled: svc.setConfigValue("show_temperature_in_bar", !(svc.config.show_temperature_in_bar === true))
                }

                RowLayout {
                  width: parent.width
                  spacing: Style.space(6)
                  PlainText {
                    Layout.fillWidth: true
                    text: strings.t("settings.pollInterval")
                    color: root.foreground
                    font.pixelSize: Style.font.body
                  }
                  Repeater {
                    model: [2, 3, 5]
                    Button {
                      required property int modelData
                      text: Commons.I18n.formatNumber(modelData) + "s"
                      fontSize: Style.font.caption
                      horizontalPadding: Style.space(7)
                      verticalPadding: Style.space(3)
                      selected: (Number(svc.config.active_poll_interval_sec) || 3) === modelData
                      bordered: true
                      foreground: root.foreground
                      accent: root.accentColor
                      fontFamily: root.fontFamily
                      enabled: !svc.busy
                      onClicked: svc.setConfigValue("active_poll_interval_sec", modelData)
                    }
                  }
                }

                PanelSeparator { foreground: root.foreground }

                PanelSectionHeader {
                  text: strings.t("section.hardware")
                  foreground: root.foreground
                  fontFamily: root.fontFamily
                }

                PlainText {
                  visible: svc.hardwareMode.switch_blocked === true
                  width: parent.width
                  text: strings.t("hardware.blocked")
                  color: root.warningColor
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                }

                Button {
                  visible: !svc.needsHardwareConfirm
                  width: parent.width
                  text: strings.t("hardware.switchButton") + " (" + Model.sanitizePlain(svc.hardwareMode.mode || "Hybrid", 20) + ")"
                  iconText: "\u{F061A}"
                  bordered: true
                  foreground: root.foreground
                  accent: root.warningColor
                  fontFamily: root.fontFamily
                  enabled: !svc.busy && svc.hardwareMode.switch_blocked !== true && svc.hardwareMode.omarchy_toggle_available === true
                  onClicked: svc.needsHardwareConfirm = true
                }

                BorderSurface {
                  visible: svc.needsHardwareConfirm
                  width: parent.width
                  implicitHeight: hwConfirmCol.implicitHeight + Style.space(12)
                  color: Util.alpha(root.warningColor, 0.14)
                  borderSpec: Border.controlSpec("normal", root.warningColor, root.warningColor)
                  radius: Style.cornerRadius

                  Column {
                    id: hwConfirmCol
                    anchors.fill: parent
                    anchors.margins: Style.space(6)
                    spacing: Style.space(6)

                    PlainText {
                      width: parent.width
                      text: strings.t("hardware.switchWarn")
                      color: root.foreground
                      font.pixelSize: Style.font.caption
                      wrapMode: Text.WordWrap
                    }
                    RowLayout {
                      width: parent.width
                      spacing: Style.space(6)
                      Button {
                        Layout.fillWidth: true
                        text: strings.t("hardware.switchConfirm")
                        bordered: true
                        selected: true
                        foreground: root.foreground
                        accent: root.warningColor
                        fontFamily: root.fontFamily
                        onClicked: { svc.triggerHardwareToggle(); root.close() }
                      }
                      Button {
                        text: strings.t("fortnite.cancel")
                        bordered: true
                        foreground: root.foreground
                        accent: root.accentColor
                        fontFamily: root.fontFamily
                        onClicked: svc.needsHardwareConfirm = false
                      }
                    }
                  }
                }

                RowLayout {
                  width: parent.width
                  spacing: Style.space(6)
                  Button {
                    Layout.fillWidth: true
                    text: strings.t("launch.monitor")
                    iconText: "\u{F012A}"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    onClicked: { svc.openMonitor(); root.close() }
                  }
                  Button {
                    Layout.fillWidth: true
                    text: strings.t("profile.restore")
                    iconText: "\u{F0709}"
                    bordered: true
                    foreground: root.foreground
                    accent: root.accentColor
                    fontFamily: root.fontFamily
                    enabled: !svc.busy
                    onClicked: svc.restoreProfile()
                  }
                }
              }
            }
          }
        }
      }
    }
  }

  // ---- Local Safe Helper Components ----

  component PlainText: Text {
    textFormat: Text.PlainText
    font.family: root.fontFamily
    color: root.foreground
  }

  component MetricBar: Column {
    id: barRoot
    property string label: ""
    property string valueText: ""
    property real fraction: 0
    property color barColor: root.accentColor
    spacing: Style.space(3)

    RowLayout {
      width: parent.width
      PlainText {
        text: barRoot.label
        color: root.dimColor
        font.pixelSize: Style.font.caption
      }
      Item { Layout.fillWidth: true }
      PlainText {
        text: barRoot.valueText
        color: root.foreground
        font.pixelSize: Style.font.caption
        font.bold: true
      }
    }

    Rectangle {
      width: parent.width
      height: Math.max(4, Style.space(5))
      radius: Style.cornerRadius > 0 ? height / 2 : 0
      color: Util.alpha(root.foreground, 0.14)

      Rectangle {
        width: Math.max(barRoot.fraction > 0 ? height : 0, Math.round(parent.width * Math.max(0, Math.min(1, barRoot.fraction))))
        height: parent.height
        radius: parent.radius
        color: barRoot.barColor
        Behavior on width {
          NumberAnimation {
            duration: Style.duration(180)
            easing.type: Easing.OutCubic
          }
        }
      }
    }
  }

  component SettingToggleRow: RowLayout {
    id: rowRoot
    property string label: ""
    property bool checked: false
    property bool busy: false
    signal toggled()
    spacing: Style.space(8)

    PlainText {
      Layout.fillWidth: true
      text: rowRoot.label
      color: root.foreground
      font.pixelSize: Style.font.body
      elide: Text.ElideRight
    }
    ToggleSwitch {
      checked: rowRoot.checked
      busy: rowRoot.busy
      foreground: root.foreground
      accent: root.accentColor
      trackHeight: Math.max(16, Style.space(18))
      onToggled: rowRoot.toggled()
    }
  }
}
