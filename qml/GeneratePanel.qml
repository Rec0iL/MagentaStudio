import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs

// The "compose" card: prompt, presets, length / input track, role, seed and the
// sampling + guidance knobs for the selected model. Everything writes straight
// into settings; Generate snapshots them into a job.
Item {
    id: panel
    readonly property var s: backend.settings
    readonly property bool a2a: s.model === "mrt3_base"
    implicitHeight: col.implicitHeight + 40

    FileDialog {
        id: trackPicker
        title: "Choose an input track"
        fileMode: FileDialog.OpenFile
        nameFilters: ["Audio (*.wav *.flac *.ogg *.mp3 *.aiff *.aif)", "All files (*)"]
        currentFolder: panel.s.lastDir !== "" ? "file://" + panel.s.lastDir : ""
        onAccepted: backend.setInputTrack(selectedFile.toString())
    }

    component Label_: Text {
        font.pixelSize: 13; font.weight: Font.DemiBold; font.family: Theme.font
        color: Theme.textSoft
    }
    component Value_: Text {
        font.pixelSize: 13; font.weight: Font.Bold; font.family: Theme.mono
        color: Theme.text
    }
    // One knob: title + value on top, slider below.
    component Knob: ColumnLayout {
        id: kn
        property string title: ""
        property string key: ""
        property real from: 0
        property real to: 1
        property real step: 0.1
        property int decimals: 1
        property string tip: ""
        Layout.fillWidth: true
        spacing: 0
        RowLayout {
            Layout.fillWidth: true
            Label_ { text: kn.title; Layout.fillWidth: true }
            Value_ { text: Number(panel.s[kn.key]).toFixed(kn.decimals) }
        }
        GlowSlider {
            Layout.fillWidth: true
            from: kn.from; to: kn.to; stepSize: kn.step
            value: panel.s[kn.key]
            onMoved: backend.setSetting(kn.key, kn.decimals === 0 ? Math.round(value)
                                                                  : Number(value.toFixed(kn.decimals)))
            ToolTip.visible: hovered && kn.tip !== ""
            ToolTip.delay: 600
            ToolTip.text: kn.tip
        }
    }
    component Chip: Rectangle {
        id: chip
        property string label: ""
        property bool active: false
        signal clicked()
        implicitWidth: ct.implicitWidth + 22
        implicitHeight: 28
        radius: 14
        color: active ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.30)
                      : Theme.glass(cma.containsMouse ? 0.75 : 0.42)
        border.width: 1
        border.color: active ? Theme.accent : Theme.fieldBorder
        Behavior on color { ColorAnimation { duration: 150 } }
        Text {
            id: ct
            anchors.centerIn: parent
            text: chip.label
            font.pixelSize: 12; font.family: Theme.font; font.weight: Font.DemiBold
            color: Theme.text
        }
        MouseArea { id: cma; anchors.fill: parent; hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor; onClicked: chip.clicked() }
    }
    component Toggle: RowLayout {
        id: tg
        property string title: ""
        property string key: ""
        spacing: 8
        PillSwitch { checked: panel.s[tg.key]; onToggled: (v) => backend.setSetting(tg.key, v) }
        Text { text: tg.title; font.pixelSize: 14; font.weight: Font.DemiBold
               font.family: Theme.font; color: Theme.text }
    }

    ColumnLayout {
        id: col
        x: 22; y: 20
        width: panel.width - 44
        spacing: 12

        // ---- prompt + generate --------------------------------------------
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            TextField {
                id: promptField
                objectName: "promptField"
                Layout.fillWidth: true
                implicitHeight: 48
                leftPadding: 18; rightPadding: 18
                text: panel.s.prompt
                placeholderText: panel.a2a ? "Style of the accompaniment, e.g. funky bass guitar (optional)"
                                           : "Describe the music, e.g. dreamy synthwave with arpeggios"
                placeholderTextColor: Theme.textSoft
                font.pixelSize: 16; font.family: Theme.font
                color: Theme.text
                selectByMouse: true
                selectionColor: Theme.accent
                background: Rectangle {
                    radius: 24
                    color: Theme.field
                    border.width: promptField.activeFocus ? 2 : 1
                    border.color: promptField.activeFocus ? Theme.accent : Theme.fieldBorder
                }
                onTextEdited: backend.setSetting("prompt", text)
                onAccepted: backend.generate()
            }
            PillButton {
                objectName: "generateButton"
                label: backend.busy ? "＋  Queue" : "♪  Generate"
                primary: true
                fontSize: 16
                implicitHeight: 48
                implicitWidth: 150
                onClicked: backend.generate()
            }
        }

        // ---- presets ----------------------------------------------------------
        Flow {
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: backend.presets
                delegate: Chip {
                    required property string modelData
                    label: modelData
                    active: panel.s.prompt === modelData
                    onClicked: backend.setSetting("prompt", modelData)
                }
            }
        }

        // ---- MRT2: length ------------------------------------------------------
        RowLayout {
            visible: !panel.a2a
            Layout.fillWidth: true
            spacing: 12
            Label_ { text: "Length"; Layout.preferredWidth: 64 }
            GlowSlider {
                Layout.fillWidth: true
                from: 2; to: 60; stepSize: 1
                value: panel.s.duration
                onMoved: backend.setSetting("duration", Math.round(value))
            }
            Value_ { text: Math.round(panel.s.duration) + " s"; Layout.preferredWidth: 44
                     horizontalAlignment: Text.AlignRight }
        }

        // ---- MRT3: input track + length used ----------------------------------
        RowLayout {
            visible: panel.a2a
            Layout.fillWidth: true
            spacing: 12
            PillButton {
                label: panel.s.inputTrack !== "" ? "♫  Change track…" : "♫  Choose input track…"
                primary: panel.s.inputTrack === ""
                onClicked: trackPicker.open()
            }
            Text {
                Layout.fillWidth: true
                text: panel.s.inputTrack !== "" ? backend.fileName(panel.s.inputTrack)
                                                : "MRT3 plays along with this track"
                elide: Text.ElideMiddle
                font.pixelSize: 14; font.family: Theme.font
                font.weight: panel.s.inputTrack !== "" ? Font.DemiBold : Font.Normal
                color: panel.s.inputTrack !== "" ? Theme.text : Theme.textSoft
            }
            Label_ { text: "Use" }
            GlowSlider {
                Layout.preferredWidth: 150
                from: 0; to: 180; stepSize: 5
                value: panel.s.trackSeconds
                onMoved: backend.setSetting("trackSeconds", Math.round(value))
            }
            Value_ { text: panel.s.trackSeconds > 0 ? "first " + panel.s.trackSeconds + " s" : "whole track"
                     Layout.preferredWidth: 92 }
        }

        // ---- MRT3: role + mix --------------------------------------------------
        RowLayout {
            visible: panel.a2a
            Layout.fillWidth: true
            spacing: 18
            Label_ { text: "Play" ; Layout.preferredWidth: 30 }
            Toggle { title: "Bass"; key: "roleBass" }
            Toggle { title: "Drums"; key: "roleDrums" }
            Toggle { title: "Other"; key: "roleOther" }
            Text {
                visible: !panel.s.roleBass && !panel.s.roleDrums && !panel.s.roleOther
                text: "(model decides)"
                font.pixelSize: 12; font.family: Theme.font; color: Theme.textSoft
            }
            Item { Layout.fillWidth: true }
            Toggle { title: "Also save mix"; key: "writeMix" }
        }

        // ---- seed --------------------------------------------------------------
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Label_ { text: "Seed"; Layout.preferredWidth: panel.a2a ? 30 : 64 }
            Toggle { title: "Random"; key: "randomSeed" }
            TextField {
                id: seedField
                enabled: !panel.s.randomSeed
                opacity: enabled ? 1 : 0.45
                implicitWidth: 130; implicitHeight: 34
                leftPadding: 12
                text: String(panel.s.seed)
                validator: IntValidator { bottom: 0; top: 2147483646 }
                font.pixelSize: 14; font.family: Theme.mono
                color: Theme.text
                selectByMouse: true
                background: Rectangle { radius: 17; color: Theme.field
                                        border.width: 1; border.color: Theme.fieldBorder }
                onTextEdited: if (acceptableInput) backend.setSetting("seed", parseInt(text))
            }
            PillButton {
                label: "🎲"
                implicitWidth: 42; implicitHeight: 34
                enabled: !panel.s.randomSeed
                opacity: enabled ? 1 : 0.45
                onClicked: backend.setSetting("seed", Math.floor(Math.random() * 2147483646))
            }
            Text {
                Layout.fillWidth: true
                text: panel.s.randomSeed ? "a new seed each time - shown on the result"
                                         : "same seed + settings = the same music"
                font.pixelSize: 12; font.family: Theme.font; color: Theme.textSoft
                elide: Text.ElideRight
            }
            PillButton {
                label: "Reset knobs"
                fontSize: 12; implicitHeight: 30
                onClicked: {
                    const d = panel.a2a
                        ? {"temperature3": 1.0, "topK3": 30, "cfgStyle3": 1.4, "cfgAudio3": 0.6, "cfgRole3": 3.6}
                        : {"temperature2": 1.3, "topK2": 40, "cfgStyle2": 3.0}
                    for (const k in d) backend.setSetting(k, d[k])
                }
            }
        }

        // ---- knobs -------------------------------------------------------------
        GridLayout {
            Layout.fillWidth: true
            columns: 3
            columnSpacing: 22
            rowSpacing: 4

            Knob { visible: !panel.a2a; title: "Temperature"; key: "temperature2"
                   from: 0.5; to: 2.0; step: 0.05; decimals: 2
                   tip: "Higher = more surprising, lower = safer and more repetitive" }
            Knob { visible: !panel.a2a; title: "Top-k"; key: "topK2"
                   from: 1; to: 100; step: 1; decimals: 0
                   tip: "How many candidate tokens are sampled from at each step" }
            Knob { visible: !panel.a2a; title: "Style guidance"; key: "cfgStyle2"
                   from: 0; to: 7; step: 0.2; decimals: 1
                   tip: "How strongly the music follows the prompt (CFG)" }

            Knob { visible: panel.a2a; title: "Temperature"; key: "temperature3"
                   from: 0.5; to: 2.0; step: 0.05; decimals: 2
                   tip: "Higher = more surprising, lower = safer and more repetitive" }
            Knob { visible: panel.a2a; title: "Top-k"; key: "topK3"
                   from: 1; to: 100; step: 1; decimals: 0
                   tip: "How many candidate tokens are sampled from at each step" }
            Knob { visible: panel.a2a; title: "Style guidance"; key: "cfgStyle3"
                   from: 0; to: 4; step: 0.2; decimals: 1
                   tip: "How strongly the part follows the style prompt" }
            Knob { visible: panel.a2a; title: "Input guidance"; key: "cfgAudio3"
                   from: 0; to: 2; step: 0.1; decimals: 1
                   tip: "How tightly it locks to the input track's timing and harmony" }
            Knob { visible: panel.a2a; title: "Role guidance"; key: "cfgRole3"
                   from: 0; to: 4; step: 0.2; decimals: 1
                   tip: "How strictly it sticks to the chosen instruments" }
        }
    }
}
