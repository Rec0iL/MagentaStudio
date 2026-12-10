import QtQuick
import QtQuick.Effects

// Animated background: GLSL shader (shaders/bg.frag) + a floating glyph layer.
Item {
    id: root

    property real energy: 0          // 0 calm .. 1 excited (smoothed)
    property bool lowPower: false
    property real t: 0               // animation clock, speeds up with energy

    Behavior on energy { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }

    FrameAnimation {
        running: root.visible
        onTriggered: root.t += frameTime * (root.lowPower ? 0.5 : 1.0) * (1.0 + root.energy * 1.2)
    }

    ShaderEffect {
        anchors.fill: parent
        property real time: root.t
        property size resolution: Qt.size(width, height)
        property real energy: root.energy
        property real quality: root.lowPower ? 0.0 : 1.0
        property real night: Theme.night
        fragmentShader: "../shaders/bg.frag.qsb"
    }

    // droopy:glyphs begin   (edited per app in the look phase)
    // text, x, y, size, speed, phase  - set `glyphs: []` for none
    readonly property var glyphs: [
        ["♪", 0.07, 0.12, 24, 0.55, 0.0], ["E♭4", 0.86, 0.30, 15, 0.45, 1.3],
        ["♫", 0.40, 0.48, 22, 0.60, 2.1], ["120 BPM", 0.91, 0.38, 13, 0.50, 3.4],
        ["A3", 0.04, 0.44, 15, 0.40, 4.2], ["♩", 0.70, 0.70, 24, 0.55, 5.0],
        ["4/4", 0.18, 0.80, 14, 0.48, 0.7], ["48 kHz", 0.52, 0.92, 13, 0.52, 1.9],
        ["G#2", 0.30, 0.30, 14, 0.42, 2.7], ["♬", 0.62, 0.22, 22, 0.58, 3.9],
        ["RVQ·12", 0.80, 0.56, 12, 0.46, 4.6], ["C5", 0.12, 0.62, 15, 0.50, 5.5]
    ]
    readonly property string glyphFont: Theme.mono
    readonly property real glyphOpacity: 0.30
    readonly property real glyphDrift: 10        // px/s upward drift; 0 = hover in place
    // droopy:glyphs end

    Repeater {
        model: root.glyphs
        delegate: Text {
            required property var modelData
            readonly property real sp: modelData[4] * (root.lowPower ? 0.5 : 1)
            readonly property real ph: modelData[5]
            text: modelData[0]
            font.pixelSize: modelData[3]
            font.family: root.glyphFont
            color: Theme.dataText
            opacity: root.glyphOpacity + 0.20 * Math.sin(root.t * 0.5 + ph) + 0.15 * root.energy
            transformOrigin: Item.Center
            x: modelData[1] * (root.width - width) + Math.sin(root.t * sp * 0.4 + ph) * 12
            y: root.glyphDrift > 0
               ? ((modelData[2] * root.height - root.t * sp * root.glyphDrift * (1 + root.energy)) % (root.height + height)
                  + root.height + height) % (root.height + height) - height
               : modelData[2] * (root.height - height) + Math.cos(root.t * sp * 0.5 + ph * 1.3) * 16
            rotation: root.glyphDrift > 0 ? 0 : Math.sin(root.t * sp * 0.7 + ph) * (4 + root.energy * 8)

            layer.enabled: !root.lowPower
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: Theme.glyphGlow
                shadowBlur: 0.8
                shadowOpacity: 0.45
                shadowVerticalOffset: 0
                shadowHorizontalOffset: 0
            }
        }
    }
}
