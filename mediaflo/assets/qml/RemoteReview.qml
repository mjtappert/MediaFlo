import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// Reviewing matches for the selected files before using them, as Match selected does.
Rectangle {
    id: remoteReview
    property var ui: ({})
    objectName: "remoteReview"
    readonly property var review: remoteReview.ui.review
    anchors.fill: parent
    visible: review.open
    color: Qt.rgba(0, 0, 0, 0.45)
    MouseArea { anchors.fill: parent; onClicked: {} }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 860)
        height: Math.min(parent.height - 48, 660)
        color: theme.window
        radius: 14 * theme.corner
        border.color: theme.border
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Glyph { iconName: "wand"; ink: theme.accent; width: 20; height: 20 }
                Text { Layout.fillWidth: true; text: words.reviewTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Text { Layout.fillWidth: true; text: words.reviewHint; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
            MediaProgressBar {
                Layout.fillWidth: true
                visible: remoteReview.ui.review.running
                from: 0
                to: Math.max(1, remoteReview.ui.review.total)
                value: remoteReview.ui.review.done
            }
            ListPanel {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ListView {
                    id: reviewList
                    objectName: "remoteReviewList"
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 2
                    model: remoteReview.ui.review.items
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: reviewBar }
                    FastWheel { flickable: reviewList }
                    delegate: Item {
                        required property var modelData
                        width: reviewList.width - reviewBar.implicitWidth - 2
                        implicitHeight: reviewRow.implicitHeight + 16
                        RowLayout {
                            id: reviewRow
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                            spacing: 12
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text { Layout.fillWidth: true; text: modelData.name; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideMiddle }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.running ? words.searching : modelData.error || (modelData.matched ? [modelData.source, words.score + " " + modelData.score].filter(Boolean).join(" · ") : "")
                                    color: theme.muted
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                }
                            }
                            InspectorSelect {
                                objectName: "remoteReviewChoice"
                                Layout.preferredWidth: Math.min(380, reviewRow.width * 0.55)
                                enabled: !modelData.running && modelData.options.length > 1
                                options: modelData.options
                                selected: modelData.chosen
                                onChosen: value => remote.chooseReview(modelData.id, value)
                            }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                DialogButton { text: words.cancel; onClicked: remote.closeReview() }
                DialogButton {
                    objectName: "remoteReviewUse"
                    primary: true
                    text: words.useThese
                    enabled: !remoteReview.ui.review.running && remoteReview.ui.review.count > 0 && !remoteReview.ui.busy
                    onClicked: remote.useReview()
                }
            }
        }
    }
}
