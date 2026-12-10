pragma Singleton
import QtQuick

// Light / dark palette. Everything is derived from `night` (0..1) which animates,
// so switching themes cross-fades the whole UI and the shader background.
QtObject {
    id: theme

    // "auto" follows the desktop colour scheme; set from Main.qml (settings.theme)
    property string mode: "auto"
    readonly property bool systemDark: Qt.styleHints.colorScheme === Qt.ColorScheme.Dark
    readonly property bool dark: mode === "dark" || (mode === "auto" && systemDark)

    property real night: dark ? 1 : 0
    Behavior on night { NumberAnimation { duration: 600; easing.type: Easing.InOutSine } }

    function mix(a, b, t) {
        const ca = Qt.color(a), cb = Qt.color(b)
        return Qt.rgba(ca.r + (cb.r - ca.r) * t, ca.g + (cb.g - ca.g) * t,
                       ca.b + (cb.b - ca.b) * t, ca.a + (cb.a - ca.a) * t)
    }
    function glass(alpha) {
        const base = mix(glassLight, glassDark, night)
        return Qt.rgba(base.r, base.g, base.b, Math.max(0, Math.min(1, alpha + night * 0.12)))
    }
    function edge(alpha) {
        return Qt.rgba(1, 1, 1, alpha * (1 - night * 0.72))
    }

    // droopy:palette begin   (edited per app in the look phase - light value, dark value)
    readonly property color glassLight: "#ffffff"
    readonly property color glassDark: "#1b1029"
    readonly property color windowBg: mix("#efe5f6", "#120a1c", night)
    readonly property color text: mix("#2a1638", "#f4eafc", night)
    readonly property color textSoft: mix("#6a5680", "#b8a4cc", night)
    readonly property color dataText: mix("#9a5cb8", "#c98ae6", night)   // background glyph layer
    readonly property color accent: mix("#c22d88", "#e23fa2", night)     // magenta (buttons, bars)
    readonly property color accent2: mix("#6f45e6", "#8d62ff", night)    // violet (gradients)
    readonly property color mint: mix("#178f6c", "#4fe0b5", night)       // success
    readonly property color warm: mix("#e0862a", "#ffb547", night)       // overall progress start
    readonly property color danger: mix("#d2365a", "#ff6f8c", night)
    readonly property color pink: mix("#c22d88", "#ec5ab4", night)       // slider gradient start + handle ring
    readonly property color lavender: mix("#6f45e6", "#9d78ff", night)   // slider gradient end
    readonly property color dangerBg: mix("#fbdde6", "#4a1a30", night)
    readonly property color field: mix(Qt.rgba(0.50, 0.22, 0.62, 0.11), Qt.rgba(1, 1, 1, 0.07), night)
    readonly property color fieldBorder: mix(Qt.rgba(0.50, 0.22, 0.62, 0.36), Qt.rgba(1, 1, 1, 0.20), night)
    readonly property color glyphGlow: mix("#c22d88", "#e23fa2", night)  // shadow of background glyphs
    readonly property color titleOutline: Qt.rgba(0.89, 0.25, 0.64, 0.45)
    readonly property string font: "Noto Sans"
    readonly property string mono: "Noto Sans Mono"
    // droopy:palette end

    readonly property color glassBorder: edge(0.70)
}
