import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// Past generations: play, reveal, or load their settings + seed back (Reuse).
Popup {
    id: dlg
    property Item bgSource: null

    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    dim: true
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    width: Math.min(640, (parent ? parent.width : 640) - 40)
    height: Math.min(520, (parent ? parent.height : 600) - 40)

    Overlay.modal: Rectangle { color: Qt.rgba(0.16, 0.05, 0.22, 0.45) }
    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 200 }
            NumberAnimation { property: "scale"; from: 0.9; to: 1; duration: 320; easing.type: Easing.OutBack }
        }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 150 } }

    background: Item {}
    contentItem: GlassCard {
        source: dlg.bgSource
        tintAlpha: 1.0
        blurred: false

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 24
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "History"
                    font.pixelSize: 22; font.weight: Font.Bold; font.family: Theme.font; color: Theme.text
                    Layout.fillWidth: true
                }
                PillButton { label: "Clear"; danger: true; onClicked: backend.clearHistory() }
                PillButton { label: "Close"; primary: true; onClicked: dlg.close() }
            }
            Text {
                visible: list.count === 0
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 60
                text: "Nothing generated yet"
                font.pixelSize: 16; font.family: Theme.font; color: Theme.textSoft
            }
            ListView {
                id: list
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                model: backend.history
                delegate: Rectangle {
                    id: rowItem
                    required property var modelData
                    width: list.width
                    height: 60
                    radius: 14
                    color: Theme.glass(hov.containsMouse ? 0.75 : 0.45)
                    MouseArea { id: hov; anchors.fill: parent; hoverEnabled: true }
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 14; anchors.rightMargin: 10
                        spacing: 8
                        Column {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                width: parent.width; elide: Text.ElideRight
                                text: (rowItem.modelData.status === "done" ? "✓ " : rowItem.modelData.status === "error" ? "✗ " : "– ")
                                      + rowItem.modelData.name
                                font.pixelSize: 14; font.weight: Font.DemiBold; font.family: Theme.font
                                color: rowItem.modelData.status === "error" ? Theme.danger : Theme.text
                            }
                            Text {
                                width: parent.width; elide: Text.ElideMiddle
                                text: rowItem.modelData.model + "  ·  seed " + rowItem.modelData.seed
                                      + "  ·  " + backend.timeAgo(rowItem.modelData.time)
                                      + (rowItem.modelData.output ? "  ·  " + backend.fileName(rowItem.modelData.output) : "")
                                font.pixelSize: 11; font.family: Theme.font; color: Theme.textSoft
                            }
                        }
                        PillButton {
                            visible: rowItem.modelData.output !== "" && backend.fileExists(rowItem.modelData.output)
                            label: "▶"; fontSize: 13; implicitWidth: 38; implicitHeight: 32
                            onClicked: backend.openExternally(rowItem.modelData.output)
                        }
                        PillButton {
                            visible: rowItem.modelData.output !== ""
                            label: "↗"; fontSize: 13; implicitWidth: 38; implicitHeight: 32
                            onClicked: backend.reveal(rowItem.modelData.output)
                        }
                        PillButton {
                            visible: rowItem.modelData.canReuse
                            label: "Reuse"; primary: true; fontSize: 13; implicitHeight: 32
                            onClicked: { backend.reuseHistory(rowItem.modelData.index); dlg.close() }
                        }
                    }
                }
            }
        }
    }
}
