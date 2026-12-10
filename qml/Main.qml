import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia

ApplicationWindow {
    id: win
    visible: true
    width: 1000
    height: 860
    minimumWidth: 880
    minimumHeight: 720
    title: "MagentaStudio"
    color: Theme.windowBg

    readonly property var s: backend.settings
    Binding { target: Theme; property: "mode"; value: win.s.theme }
    readonly property bool hasJobs: backend.jobCount > 0

    // ---- playback (one shared player; job cards toggle it) ----------------------
    MediaPlayer {
        id: player
        audioOutput: AudioOutput { volume: 0.9 }
        onErrorOccurred: (err, msg) => { toast.text = "Can't play: " + msg; toast.shown = true; toastTimer.restart() }
    }
    readonly property bool isPlaying: player.playbackState === MediaPlayer.PlayingState
    property string playingPath: ""
    function togglePlay(path) {
        if (isPlaying && playingPath === path) { player.stop(); return }
        player.stop()
        playingPath = path
        player.source = "file://" + path
        player.play()
    }

    // --- background ------------------------------------------------------------
    Background {
        id: bg
        anchors.fill: parent
        lowPower: win.s.lowPower
        energy: backend.busy ? 0.75 : win.isPlaying ? 0.4 : 0.0
    }

    // Audio files dropped on the window become the MRT3 input track (handy, not required).
    DropArea {
        anchors.fill: parent
        onDropped: (ev) => { if (ev.hasUrls) backend.addUrls(ev.urls.map(u => u.toString())) }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 14

        // ---- header ----------------------------------------------------------
        RowLayout {
            Layout.fillWidth: true
            spacing: 14

            Image {
                source: "../packaging/magentastudio.svg"
                sourceSize.width: 40; sourceSize.height: 40
                Layout.alignment: Qt.AlignVCenter
                transformOrigin: Item.Center
                scale: backend.busy ? 1.06 : 1.0
                Behavior on scale { NumberAnimation { duration: 250 } }
            }
            Text {
                text: "MagentaStudio"
                font.pixelSize: 28
                font.weight: Font.Bold
                font.family: Theme.font
                color: Theme.dark ? "white" : Theme.text
                style: Text.Outline
                styleColor: Theme.dark ? Theme.titleOutline : Qt.rgba(1, 1, 1, 0.6)
            }
            Item { Layout.fillWidth: true }

            // droopy:header begin   (quick toggles for the 1-2 most used options)
            Segmented {
                objectName: "modelSelector"
                model: ["Small", "Base", "MRT3 · accompany"]
                currentIndex: Math.max(0, ["mrt2_small", "mrt2_base", "mrt3_base"].indexOf(win.s.model))
                onActivated: (i) => backend.setSetting("model", ["mrt2_small", "mrt2_base", "mrt3_base"][i])
            }
            // droopy:header end
            PillButton {
                label: Theme.dark ? "☀" : "☾"
                fontSize: 18
                implicitWidth: 44
                onClicked: backend.setSetting("theme", Theme.dark ? "light" : "dark")
            }
            PillButton { label: "History"; onClicked: history.open() }
            PillButton { label: "⚙"; fontSize: 18; implicitWidth: 44; onClicked: settings.open() }
        }

        // ---- generate panel ----------------------------------------------------
        GlassCard {
            id: panelCard
            source: bg
            tintAlpha: 0.30
            blurAmount: 0.5
            blurMax: 24
            Layout.fillWidth: true
            Layout.preferredHeight: gen.implicitHeight
            Behavior on Layout.preferredHeight { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
            GeneratePanel { id: gen; anchors.fill: parent }
        }

        // ---- results ------------------------------------------------------------
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            Column {
                anchors.centerIn: parent
                visible: !win.hasJobs
                spacing: 6
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "♪"
                    font.pixelSize: 44; color: Theme.dark ? "white" : Theme.accent
                    style: Text.Outline; styleColor: Theme.titleOutline
                    SequentialAnimation on y {
                        loops: Animation.Infinite
                        NumberAnimation { to: -5; duration: 1400; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 0; duration: 1400; easing.type: Easing.InOutSine }
                    }
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: win.s.model === "mrt3_base" ? "Pick a track and the parts MRT3 should play, then Generate"
                                                      : "Type a style, pick a length, then Generate"
                    font.pixelSize: 15; font.family: Theme.font; color: Theme.text
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "The first generation with a model loads it onto the GPU (about a minute)"
                    font.pixelSize: 12; font.family: Theme.font; color: Theme.textSoft
                }
            }

            ListView {
                id: queue
                anchors.top: parent.top
                anchors.bottom: footer.top
                anchors.bottomMargin: 8
                width: parent.width
                clip: true
                model: backend.jobs
                visible: win.hasJobs
                spacing: 0
                boundsBehavior: Flickable.StopAtBounds
                delegate: JobCard {
                    playing: win.isPlaying && win.playingPath === output
                    onPlayToggled: (path) => win.togglePlay(path)
                }
                add: Transition { NumberAnimation { property: "opacity"; to: 1; duration: 250 } }
                displaced: Transition { NumberAnimation { properties: "y"; duration: 250; easing.type: Easing.OutCubic } }
                remove: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 200 } }
            }

            // ---- footer: engine state + overall progress -----------------------
            Item {
                id: footer
                anchors.bottom: parent.bottom
                width: parent.width
                height: 50

                Rectangle {
                    anchors.fill: parent
                    radius: 25
                    color: Theme.glass(0.5)
                    border.width: 1
                    border.color: Theme.glassBorder
                }
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 18
                    anchors.rightMargin: 8
                    spacing: 12

                    Rectangle {   // engine status dot
                        width: 10; height: 10; radius: 5
                        color: backend.engineModel !== "" ? Theme.mint : Theme.textSoft
                        SequentialAnimation on opacity {
                            running: backend.busy
                            loops: Animation.Infinite
                            NumberAnimation { to: 0.3; duration: 600 }
                            NumberAnimation { to: 1.0; duration: 600 }
                        }
                    }
                    Text {
                        text: backend.engineModel !== "" ? backend.engineModel + " on GPU" : "no model loaded"
                        font.pixelSize: 13; font.family: Theme.font; font.weight: Font.DemiBold
                        color: Theme.text
                    }
                    PillButton {
                        visible: backend.engineModel !== "" && !backend.busy
                        label: "Free GPU"; fontSize: 12; implicitHeight: 30
                        onClicked: backend.unloadEngine()
                    }
                    GlowBar {
                        Layout.fillWidth: true
                        implicitHeight: 12
                        visible: win.hasJobs
                        value: backend.overallProgress
                        active: backend.busy
                        from: Theme.warm
                        to: Theme.accent
                    }
                    Item { Layout.fillWidth: true; visible: !win.hasJobs }
                    Text {
                        visible: win.hasJobs
                        text: backend.doneCount + " / " + backend.jobCount
                        font.pixelSize: 13; font.weight: Font.Bold; font.family: Theme.font
                        color: Theme.textSoft
                    }
                    PillButton { visible: backend.failedCount > 0; label: "Retry failed"; fontSize: 12
                                 implicitHeight: 30; onClicked: backend.retryFailed() }
                    PillButton { visible: win.hasJobs; label: "Clear finished"; fontSize: 12
                                 implicitHeight: 30; onClicked: backend.clearFinished() }
                    PillButton { label: "Outputs ↗"; fontSize: 12; implicitHeight: 30
                                 onClicked: backend.revealOutputs() }
                }
            }
        }
    }

    // ---- toast -----------------------------------------------------------------
    Rectangle {
        id: toast
        property alias text: toastText.text
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height - 100 + (shown ? 0 : 30)
        opacity: shown ? 1 : 0
        property bool shown: false
        width: toastText.implicitWidth + 40
        height: 42
        radius: 21
        color: Qt.rgba(0.30, 0.10, 0.36, 0.94)
        Behavior on opacity { NumberAnimation { duration: 250 } }
        Behavior on y { NumberAnimation { duration: 300; easing.type: Easing.OutBack } }
        Text {
            id: toastText
            anchors.centerIn: parent
            color: "white"; font.pixelSize: 14; font.family: Theme.font
        }
        Timer { id: toastTimer; interval: 3500; onTriggered: toast.shown = false }
    }
    Connections {
        target: backend
        function onToast(msg) { toast.text = msg; toast.shown = true; toastTimer.restart() }
    }

    // ---- dialogs ---------------------------------------------------------------
    SettingsDialog { id: settings; objectName: "settingsDlg"; bgSource: bg }
    HistoryDialog { id: history; bgSource: bg }
}
