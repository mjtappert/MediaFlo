import QtQuick

// Mouse-wheel scrolling that moves a useful distance per notch. Put one inside a Flickable or ListView and set
// `target` to it; the default Qt Quick step is a few pixels, which makes long lists feel stuck.
WheelHandler {
    id: wheel
    property Flickable flickable: parent
    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
    onWheel: event => {
        var view = wheel.flickable
        var delta = event.pixelDelta.y
        if (delta === 0)
            delta = event.angleDelta.y / 120 * 240
        else
            delta *= 2
        var top = view.originY
        var bottom = view.originY + Math.max(0, view.contentHeight - view.height)
        view.contentY = Math.max(top, Math.min(bottom, view.contentY - delta))
        event.accepted = true
    }
}
