import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs

Popup {
    id: dlg
    property Item bgSource: null
    readonly property var s: backend.settings

    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    dim: true
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    width: Math.min(560, (parent ? parent.width : 560) - 40)
    height: Math.min(col.implicitHeight + 64, (parent ? parent.height : 700) - 40)

    Overlay.modal: Rectangle { color: Qt.rgba(0.16, 0.05, 0.22, 0.45) }
    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 200 }
            NumberAnimation { property: "scale"; from: 0.9; to: 1; duration: 320; easing.type: Easing.OutBack }
        }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 150 } }

    FileDialog {
        id: pythonPicker
        title: "Choose the engine venv's python (…/venv/bin/python)"
        onAccepted: backend.setSetting("enginePython", backend.toLocalPath(selectedFile.toString()))
    }
    FolderDialog {
        id: homePicker
        title: "Choose MAGENTA_HOME (contains magenta-rt-v3/)"
        onAccepted: backend.setSetting("magentaHome", backend.toLocalPath(selectedFolder.toString()))
    }
    FolderDialog {
        id: outPicker
        title: "Choose output folder"
        onAccepted: {
            backend.setSetting("customDir", backend.toLocalPath(selectedFolder.toString()))
            backend.setSetting("outputMode", "custom")
        }
    }

    background: Item {}
    contentItem: GlassCard {
        source: dlg.bgSource
        tintAlpha: 1.0
        blurred: false

        Flickable {
            anchors.fill: parent
            contentHeight: col.implicitHeight + 56
            clip: true
            boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: col
            width: parent.width - 56
            x: 28; y: 28
            spacing: 16

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "Settings"
                    font.pixelSize: 24; font.weight: Font.Bold; font.family: Theme.font; color: Theme.text
                    Layout.fillWidth: true
                }
                PillButton { label: "Done"; primary: true; onClicked: dlg.close() }
            }

            component Row_: RowLayout {
                id: rr
                property string title: ""
                property string hint: ""
                default property alias controls: holder.data
                Layout.fillWidth: true
                Layout.preferredWidth: 100000
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Text { text: rr.title; font.pixelSize: 15; font.weight: Font.DemiBold
                           font.family: Theme.font; color: Theme.text }
                    Text { visible: rr.hint !== ""; text: rr.hint; font.pixelSize: 12
                           font.family: Theme.font; color: Theme.textSoft; wrapMode: Text.WordWrap
                           Layout.fillWidth: true }
                }
                Row { id: holder; spacing: 8 }
            }

            Row_ {
                title: "Appearance"
                hint: dlg.s.theme === "auto" ? "Following your system theme" : ""
                Segmented {
                    model: ["Auto", "Light", "Dark"]
                    currentIndex: ["auto", "light", "dark"].indexOf(dlg.s.theme)
                    onActivated: (i) => backend.setSetting("theme", ["auto", "light", "dark"][i])
                }
            }

            // droopy:options begin   (one Row_ per exposed option - see references/options-mapping.md)
            Row_ {
                title: "Save to"
                hint: dlg.s.outputMode === "custom" && dlg.s.customDir !== "" ? dlg.s.customDir
                                                                               : backend.defaultOutputDir
                Segmented {
                    model: ["Magenta outputs", "Custom"]
                    currentIndex: dlg.s.outputMode === "custom" ? 1 : 0
                    onActivated: (i) => {
                        if (i === 1 && dlg.s.customDir === "") outPicker.open()
                        else backend.setSetting("outputMode", i === 1 ? "custom" : "magenta")
                    }
                }
                PillButton { visible: dlg.s.outputMode === "custom"; label: "Browse…"; onClicked: outPicker.open() }
            }
            Row_ {
                title: "Free the GPU after " + (dlg.s.unloadMinutes > 0 ? dlg.s.unloadMinutes + " idle min" : "- never")
                hint: "Unloads the model when nothing was generated for a while. The next generation loads it again (~30-60 s)."
                GlowSlider {
                    from: 0; to: 60; stepSize: 5; width: 190
                    value: dlg.s.unloadMinutes
                    onMoved: backend.setSetting("unloadMinutes", Math.round(value))
                }
            }
            Row_ {
                title: "Desktop notification"
                hint: "Pops up when a generation finishes, so you can do something else meanwhile."
                PillSwitch { checked: dlg.s.notify; onToggled: (v) => backend.setSetting("notify", v) }
            }
            Row_ {
                title: "Engine Python"
                hint: dlg.s.enginePython + "  (venv with magenta-rt + JAX, made by setup.sh)"
                PillButton { label: "Browse…"; onClicked: pythonPicker.open() }
            }
            Row_ {
                title: "Model files (MAGENTA_HOME)"
                hint: dlg.s.magentaHome
                PillButton { label: "Browse…"; onClicked: homePicker.open() }
            }
            // droopy:options end

            Row_ {
                title: "If the output already exists"
                Segmented {
                    model: ["Rename", "Overwrite"]
                    currentIndex: dlg.s.overwrite === "overwrite" ? 1 : 0
                    onActivated: (i) => backend.setSetting("overwrite", i === 1 ? "overwrite" : "rename")
                }
            }
            Row_ {
                title: "Low-power background"
                hint: "Calmer animation, no glow - easier on the GPU."
                PillSwitch { checked: dlg.s.lowPower; onToggled: (v) => backend.setSetting("lowPower", v) }
            }
        }
        }
    }
}
