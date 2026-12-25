import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The poster fitted into the window, with the square that will be saved over it. Python keeps the square in image
// pixels (dialog.state x, y, side) and clamps it; dragging, the corner handles, the wheel, and the slider ask it to move.
DialogPage {
    id: page
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Rectangle {
            id: well
            objectName: "squareCropArea"
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 12 * theme.corner
            color: theme.sunken
            border.color: theme.border
            clip: true

            Image {
                id: poster
                objectName: "squareCropPoster"
                anchors.fill: parent
                anchors.margins: 12
                source: dialog.state.source || ""
                fillMode: Image.PreserveAspectFit
                cache: false
                smooth: true
                mipmap: true
                Accessible.name: words.poster
            }

            // Where the picture is drawn inside the well, and how much smaller than the real image it is.
            Item {
                id: shown
                readonly property real scale: dialog.state.imageWidth > 0 ? poster.paintedWidth / dialog.state.imageWidth : 1
                x: poster.x + (poster.width - poster.paintedWidth) / 2
                y: poster.y + (poster.height - poster.paintedHeight) / 2
                width: poster.paintedWidth
                height: poster.paintedHeight

                Item {
                    id: square
                    objectName: "squareCropSquare"
                    x: (dialog.state.x || 0) * shown.scale
                    y: (dialog.state.y || 0) * shown.scale
                    width: (dialog.state.side || 0) * shown.scale
                    height: width
                }

                // The dimmed poster outside the square.
                Rectangle { color: "#96000000"; x: 0; y: 0; width: parent.width; height: square.y }
                Rectangle { color: "#96000000"; x: 0; y: square.y + square.height; width: parent.width; height: parent.height - y }
                Rectangle { color: "#96000000"; x: 0; y: square.y; width: square.x; height: square.height }
                Rectangle { color: "#96000000"; x: square.x + square.width; y: square.y; width: parent.width - x; height: square.height }

                Rectangle {
                    x: square.x; y: square.y; width: square.width; height: square.height
                    color: "transparent"
                    border.color: "white"
                    border.width: 2
                    // Thirds, as a guide for where faces sit well.
                    Repeater {
                        model: 2
                        Rectangle { required property int index; x: parent.width * (index + 1) / 3; y: 0; width: 1; height: parent.height; color: "#5affffff" }
                    }
                    Repeater {
                        model: 2
                        Rectangle { required property int index; y: parent.height * (index + 1) / 3; x: 0; height: 1; width: parent.width; color: "#5affffff" }
                    }
                }

                MouseArea {
                    id: mover
                    objectName: "squareCropMove"
                    x: square.x; y: square.y; width: square.width; height: square.height
                    cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                    property point start
                    property point corner
                    onPressed: mouse => {
                        start = mapToItem(shown, mouse.x, mouse.y)
                        corner = Qt.point(dialog.state.x, dialog.state.y)
                    }
                    onPositionChanged: mouse => {
                        if (!pressed) return
                        const now = mapToItem(shown, mouse.x, mouse.y)
                        dialog.set_square(corner.x + (now.x - start.x) / shown.scale, corner.y + (now.y - start.y) / shown.scale, dialog.state.side)
                    }
                }

                // A handle on each corner resizes the square, keeping the opposite corner still.
                Repeater {
                    model: [{h: 0, v: 0}, {h: 1, v: 0}, {h: 0, v: 1}, {h: 1, v: 1}]
                    delegate: Rectangle {
                        id: handle
                        required property var modelData
                        objectName: "squareCropHandle" + modelData.h + modelData.v
                        width: 14; height: 14; radius: 7
                        x: square.x + modelData.h * square.width - width / 2
                        y: square.y + modelData.v * square.height - height / 2
                        color: "white"
                        border.color: theme.accent
                        border.width: 2
                        MouseArea {
                            anchors.fill: parent
                            anchors.margins: -6
                            cursorShape: handle.modelData.h === handle.modelData.v ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor
                            property point fixed
                            onPressed: {
                                const left = dialog.state.x, top = dialog.state.y, side = dialog.state.side
                                fixed = Qt.point(handle.modelData.h ? left : left + side, handle.modelData.v ? top : top + side)
                            }
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                const now = mapToItem(shown, mouse.x, mouse.y)
                                const px = now.x / shown.scale, py = now.y / shown.scale
                                const side = Math.max(Math.abs(px - fixed.x), Math.abs(py - fixed.y))
                                dialog.set_square(handle.modelData.h ? fixed.x : fixed.x - side, handle.modelData.v ? fixed.y : fixed.y - side, side)
                            }
                        }
                    }
                }
            }

            WheelHandler {
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onWheel: event => dialog.resize_square(dialog.state.side * (1 - 0.05 * event.angleDelta.y / 120))
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Text {
                text: words.size
                color: theme.text
                font.pixelSize: 13
            }
            Slider {
                id: sizeSlider
                objectName: "squareCropSize"
                Layout.fillWidth: true
                from: 25
                to: 100
                stepSize: 1
                focus: true
                value: dialog.state.size || 100
                Accessible.name: words.size
                onMoved: dialog.set_size(Math.round(value))
                background: Rectangle {
                    x: sizeSlider.leftPadding
                    y: sizeSlider.topPadding + sizeSlider.availableHeight / 2 - height / 2
                    implicitWidth: 200
                    implicitHeight: 4
                    width: sizeSlider.availableWidth
                    height: implicitHeight
                    radius: 2
                    color: theme.border
                    Rectangle { width: sizeSlider.visualPosition * parent.width; height: parent.height; radius: 2 * theme.corner; color: theme.accent }
                }
                handle: Rectangle {
                    x: sizeSlider.leftPadding + sizeSlider.visualPosition * (sizeSlider.availableWidth - width)
                    y: sizeSlider.topPadding + sizeSlider.availableHeight / 2 - height / 2
                    implicitWidth: 18; implicitHeight: 18; radius: theme.corner > 0 ? 9 : 2
                    color: sizeSlider.pressed ? theme.accent : theme.raised
                    border.color: sizeSlider.activeFocus ? theme.accent : theme.border
                    border.width: sizeSlider.activeFocus ? 2 : 1
                }
            }
            Text {
                Layout.preferredWidth: 40
                horizontalAlignment: Text.AlignRight
                text: (dialog.state.size || 100) + "%"
                color: theme.muted
                font.pixelSize: 12
            }
        }
    }

    Shortcut {
        sequences: ["Return", "Enter"]
        enabled: !autoButton.activeFocus && !cancelButton.activeFocus
        onActivated: dialog.accept_dialog()
    }
    footerStart: DialogButton {
        id: autoButton
        objectName: "squareCropAuto"
        text: words.auto
        tip: words.autoTip
        onClicked: dialog.auto()
    }
    footer: [
        DialogButton {
            id: cancelButton
            objectName: "squareCropCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "squareCropUse"
            text: words.use
            primary: true
            onClicked: dialog.accept_dialog()
        }
    ]
}
