.pragma library

function sanitizePlain(value, maxLen) {
  var limit = maxLen || 240
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "")
  s = s.replace(/\r?\n/g, " ")
  // Neutralize HTML/QML rich-text tags so AutoText sinks can never interpret markup.
  s = s.replace(/</g, "\u2039").replace(/>/g, "\u203A")
  s = s.trim()
  if (s.length > limit) s = s.slice(0, limit - 1) + "\u2026"
  return s
}

function parseJsonSafe(raw) {
  try {
    var obj = JSON.parse(String(raw || ""))
    if (obj && typeof obj === "object") return obj
  } catch (e) {}
  return null
}

function clamp01(value) {
  var n = Number(value)
  if (!isFinite(n)) return 0
  if (n < 0) return 0
  if (n > 1) return 1
  return n
}

function effectiveWidget(snapshot, previewState, previewUtil, previewTemp, showTemp) {
  var ps = String(previewState || "").toLowerCase()
  if (ps !== "") {
    var u = Math.max(0, Math.min(100, Number(previewUtil) || 0))
    var t = Math.max(0, Math.min(120, Number(previewTemp) || 0))
    if (ps === "off") return { code: "off", label: "GPU OFF", short_label: "OFF", severity: "dim" }
    if (ps === "idle") return { code: "idle", label: "GPU IDLE", short_label: "IDLE", severity: "normal" }
    if (ps === "error" || ps === "err") return { code: "error", label: "GPU ERR", short_label: "ERR", severity: "urgent" }
    if (ps === "restart") return { code: "restart", label: "GPU RESTART", short_label: "GPU!", severity: "warning" }
    if (ps === "expanded" || (ps === "active" && showTemp)) {
      var sevE = t >= 85 ? "urgent" : (t >= 75 ? "warning" : "accent")
      return { code: "expanded", label: "GPU " + u + "% \u00B7 " + t + "\u00B0C", short_label: u + "%", severity: sevE }
    }
    var sevA = t >= 85 ? "urgent" : (t >= 75 ? "warning" : "accent")
    return { code: "active", label: "GPU " + u + "%", short_label: u + "%", severity: sevA }
  }

  if (snapshot && snapshot.widget) {
    var w = snapshot.widget
    var code = String(w.code || "idle")
    var dgpu = snapshot.dgpu || {}
    if ((code === "active" || code === "expanded") && showTemp && dgpu.temperature_c !== null && dgpu.temperature_c !== undefined) {
      var utilVal = dgpu.utilization_gpu !== null && dgpu.utilization_gpu !== undefined ? dgpu.utilization_gpu : 0
      return {
        code: "expanded",
        label: "GPU " + utilVal + "% \u00B7 " + dgpu.temperature_c + "\u00B0C",
        short_label: utilVal + "%",
        severity: String(w.severity || "accent")
      }
    }
    return {
      code: code,
      label: sanitizePlain(w.label || "GPU IDLE", 32),
      short_label: sanitizePlain(w.short_label || "GPU", 12),
      severity: String(w.severity || "normal")
    }
  }

  return { code: "idle", label: "GPU IDLE", short_label: "IDLE", severity: "normal" }
}

function barDisplayText(widget, vertical) {
  if (!widget) return "GPU IDLE"
  if (vertical) return widget.short_label || "GPU"
  return widget.label || "GPU IDLE"
}

function barGlyph(code) {
  if (code === "error") return "\u{F0026}"
  if (code === "restart") return "\u{F0709}"
  return "\u{F08AE}"
}

function buildTooltip(snapshot, hintText) {
  if (!snapshot || !snapshot.dgpu) {
    return sanitizePlain("Omarchy GPU Manager\n" + (hintText || ""), 320)
  }
  var hw = snapshot.hardware_mode || {}
  var d = snapshot.dgpu || {}
  var i = snapshot.igpu || {}
  var p = snapshot.power || {}
  var lines = []
  lines.push(sanitizePlain(d.name || "Dedicated GPU", 64) + " (" + sanitizePlain(d.runtime_label || "Unknown", 32) + ")")
  lines.push("Mode: " + sanitizePlain(hw.mode || "Hybrid", 24) + " \u00B7 Profile: " + titleCase(snapshot.software_profile || "hybrid"))
  if (d.metrics_available) {
    var parts = []
    if (d.utilization_gpu !== null && d.utilization_gpu !== undefined) parts.push("GPU " + d.utilization_gpu + "%")
    if (d.temperature_c !== null && d.temperature_c !== undefined) parts.push(d.temperature_c + "\u00B0C")
    if (d.memory_used_mib !== null && d.memory_total_mib !== null && d.memory_total_mib > 0) {
      parts.push(d.memory_used_mib + "/" + d.memory_total_mib + " MiB")
    }
    if (d.power_draw_w !== null && d.power_draw_w !== undefined) {
      parts.push(Number(d.power_draw_w).toFixed(1) + " W")
    }
    if (parts.length > 0) lines.push(parts.join(" \u00B7 "))
  }
  if (i.name) lines.push("iGPU: " + sanitizePlain(i.name, 64))
  if (p.profile_active) {
    var pwrState = p.on_ac === true ? "AC" : (p.on_ac === false ? "Battery" : "")
    lines.push("Power: " + titleCase(p.profile_active) + (pwrState ? " (" + pwrState + ")" : ""))
  }
  if (hintText) lines.push(sanitizePlain(hintText, 96))
  return lines.join("\n")
}

function titleCase(s) {
  var str = String(s || "")
  if (!str) return ""
  return str.charAt(0).toUpperCase() + str.slice(1)
}

function vramFraction(dgpu) {
  if (!dgpu || !dgpu.memory_total_mib || dgpu.memory_total_mib <= 0) return 0
  if (dgpu.memory_used_mib === null || dgpu.memory_used_mib === undefined) return 0
  return clamp01(Number(dgpu.memory_used_mib) / Number(dgpu.memory_total_mib))
}

function tempFraction(dgpu) {
  if (!dgpu || dgpu.temperature_c === null || dgpu.temperature_c === undefined) return 0
  return clamp01(Number(dgpu.temperature_c) / 95.0)
}

function utilFraction(dgpu) {
  if (!dgpu || dgpu.utilization_gpu === null || dgpu.utilization_gpu === undefined) return 0
  return clamp01(Number(dgpu.utilization_gpu) / 100.0)
}
