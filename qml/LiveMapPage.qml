import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: mapRoot
    color: root.bg

    readonly property real tileSize: 256
    readonly property real fallbackLat: 28.593973
    readonly property real fallbackLon: 77.025512

    property int mapZoom: 16
    property var tileUrls: []
    property real markerX: 0
    property real markerY: 0
    property bool mapReady: false
    property int gridCols: 3
    property int gridRows: 3
    property int lastTcx: -999
    property int lastTcy: -999
    property int lastZoom: -1
    property int lastGridCols: -1
    property int lastGridRows: -1

    // Map center / pan (defaults to Fit view showing entire Plan vs Actual)
    property bool followGps: false
    property real viewLat: fallbackLat
    property real viewLon: fallbackLon
    property bool didAutoFitPlan: false
    property bool pendingFitAfterFilter: false

    // Date range filter & dropdown calendar state
    property string selectedFromDate: ""
    property string selectedToDate: ""
    property string quickFilterLabel: "Today"
    property string calendarTarget: "from"
    property int calYear: 2026
    property int calMonth: 0
    property var calCells: []

    // Plan vs Actual overlay data (always shown; filtered by date range)
    property bool showPlan: true
    property bool showActual: true
    property var plannedPolylines: []
    property var backendActualTrack: []
    property var localTrackPoints: []

    function pad2(n) {
        return n < 10 ? ("0" + n) : ("" + n)
    }

    function formatYmd(y, m0, d) {
        return y + "-" + pad2(m0 + 1) + "-" + pad2(d)
    }

    function todayYmd() {
        var now = new Date()
        return formatYmd(now.getFullYear(), now.getMonth(), now.getDate())
    }

    function offsetYmd(offsetDays) {
        var d = new Date()
        d.setHours(12, 0, 0, 0)
        d.setDate(d.getDate() + offsetDays)
        return formatYmd(d.getFullYear(), d.getMonth(), d.getDate())
    }

    function applyQuickFilter(key, label) {
        quickFilterPopup.close()
        quickFilterLabel = label
        if (key === "today") {
            selectedFromDate = offsetYmd(0)
            selectedToDate = offsetYmd(0)
        } else if (key === "yesterday") {
            selectedFromDate = offsetYmd(-1)
            selectedToDate = offsetYmd(-1)
        } else if (key === "last3") {
            selectedFromDate = offsetYmd(-2)
            selectedToDate = offsetYmd(0)
        } else if (key === "tomorrow") {
            selectedFromDate = offsetYmd(1)
            selectedToDate = offsetYmd(1)
        }
        applyDateFilter()
    }

    function monthName(m0) {
        var names = [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December"
        ]
        return names[Math.max(0, Math.min(11, m0))]
    }

    function rebuildCalendarCells() {
        var first = new Date(calYear, calMonth, 1)
        var startDow = first.getDay()
        var daysInMonth = new Date(calYear, calMonth + 1, 0).getDate()
        var daysInPrev = new Date(calYear, calMonth, 0).getDate()
        var today = todayYmd()
        var activeVal = (calendarTarget === "from") ? selectedFromDate : selectedToDate
        var cells = []
        for (var i = 0; i < 42; i++) {
            var y = calYear
            var m = calMonth
            var d = 1
            var inMonth = true
            if (i < startDow) {
                d = daysInPrev - startDow + 1 + i
                m = calMonth - 1
                if (m < 0) { m = 11; y = calYear - 1 }
                inMonth = false
            } else if (i >= startDow + daysInMonth) {
                d = i - startDow - daysInMonth + 1
                m = calMonth + 1
                if (m > 11) { m = 0; y = calYear + 1 }
                inMonth = false
            } else {
                d = i - startDow + 1
            }
            var ymd = formatYmd(y, m, d)
            cells.push({
                ymd: ymd,
                day: d,
                inMonth: inMonth,
                isToday: ymd === today,
                isSelected: ymd === activeVal
            })
        }
        calCells = cells
    }

    function openCalendar(target, anchorItem) {
        calendarTarget = target
        var cur = (target === "from") ? selectedFromDate : selectedToDate
        var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(cur || "")
        if (m) {
            calYear = parseInt(m[1], 10)
            calMonth = parseInt(m[2], 10) - 1
        } else {
            var now = new Date()
            calYear = now.getFullYear()
            calMonth = now.getMonth()
        }
        rebuildCalendarCells()
        var pos = anchorItem.mapToItem(mapRoot, 0, anchorItem.height + 4)
        var px = Math.max(8, Math.min(pos.x, mapRoot.width - calendarPopup.width - 8))
        var py = Math.max(8, Math.min(pos.y, mapRoot.height - calendarPopup.height - 8))
        calendarPopup.x = px
        calendarPopup.y = py
        calendarPopup.open()
    }

    function stepCalendarMonth(delta) {
        var m = calMonth + delta
        var y = calYear
        if (m < 0) { m = 11; y-- }
        else if (m > 11) { m = 0; y++ }
        calYear = y
        calMonth = m
        rebuildCalendarCells()
    }

    function pickCalendarDate(ymd) {
        if (calendarTarget === "from") {
            selectedFromDate = ymd
            if (!selectedToDate || selectedFromDate > selectedToDate)
                selectedToDate = ymd
        } else {
            selectedToDate = ymd
            if (!selectedFromDate || selectedToDate < selectedFromDate)
                selectedFromDate = ymd
        }
        quickFilterLabel = "Custom"
        calendarPopup.close()
    }

    function applyDateFilter() {
        var fd = selectedFromDate || gpsController.planFromDate || todayYmd()
        var td = selectedToDate || fd
        pendingFitAfterFilter = true
        gpsController.setPlanDateRange(fd, td)
    }

    // Current movement heading in degrees (0 = North/Up, 90 = East/Right)
    property real currentHeadingDeg: 0
    property bool lastArrowFixValid: false

    function calcBearing(lat1, lon1, lat2, lon2) {
        var r1 = lat1 * Math.PI / 180.0
        var r2 = lat2 * Math.PI / 180.0
        var dL = (lon2 - lon1) * Math.PI / 180.0
        var y = Math.sin(dL) * Math.cos(r2)
        var x = Math.cos(r1) * Math.sin(r2) - Math.sin(r1) * Math.cos(r2) * Math.cos(dL)
        var brng = Math.atan2(y, x) * 180.0 / Math.PI
        return (brng + 360.0) % 360.0
    }

    function approxDistMeters(lat1, lon1, lat2, lon2) {
        var R = 6371000.0
        var x = (lon2 - lon1) * Math.PI / 180.0 * Math.cos(((lat1 + lat2) / 2.0) * Math.PI / 180.0)
        var y = (lat2 - lat1) * Math.PI / 180.0
        return Math.sqrt(x * x + y * y) * R
    }

    function headingFromTrack(pts, latKey, lonKey) {
        if (!Array.isArray(pts) || pts.length < 2)
            return -1
        var last = pts[pts.length - 1]
        var lat2 = Number(last[latKey])
        var lon2 = Number(last[lonKey] !== undefined ? last[lonKey] : last.lon)
        if (!isValidLatLon(lat2, lon2))
            return -1
        for (var i = pts.length - 2; i >= 0; i--) {
            var prev = pts[i]
            var lat1 = Number(prev[latKey])
            var lon1 = Number(prev[lonKey] !== undefined ? prev[lonKey] : prev.lon)
            if (!isValidLatLon(lat1, lon1))
                continue
            if (approxDistMeters(lat1, lon1, lat2, lon2) >= 1.5) {
                return calcBearing(lat1, lon1, lat2, lon2)
            }
        }
        return -1
    }

    function updateHeading() {
        if (gpsController.fixValid && gpsController.speedKmh >= 1.0 && gpsController.course > 0.1) {
            currentHeadingDeg = (gpsController.course + 360.0) % 360.0
            return
        }
        var h = headingFromTrack(localTrackPoints, "latitude", "longitude")
        if (h < 0)
            h = headingFromTrack(backendActualTrack, "lat", "lng")
        if (h >= 0)
            currentHeadingDeg = h
    }

    function isValidLatLon(lat, lon) {
        return isFinite(lat) && isFinite(lon)
            && Math.abs(lat) > 0.0001 && Math.abs(lon) > 0.0001
            && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
    }

    function worldPixel(lat, lon, z) {
        var scale = tileSize * Math.pow(2, z)
        var x = (lon + 180.0) / 360.0 * scale
        var cLat = Math.max(-85.0511, Math.min(85.0511, lat))
        var s = Math.sin(cLat * Math.PI / 180.0)
        var y = (0.5 - Math.log((1.0 + s) / (1.0 - s)) / (4.0 * Math.PI)) * scale
        return { x: x, y: y }
    }

    function pixelToLatLon(px, py, z) {
        var scale = tileSize * Math.pow(2, z)
        var lon = px / scale * 360.0 - 180.0
        var n = Math.PI - 2.0 * Math.PI * py / scale
        var lat = 180.0 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)))
        return { lat: lat, lon: lon }
    }

    function latLonToScreen(lat, lon) {
        var z = lastZoom > 0 ? lastZoom : mapZoom
        var wp = worldPixel(lat, lon, z)
        var halfX = Math.floor(gridCols / 2)
        var halfY = Math.floor(gridRows / 2)
        var originX = (lastTcx - halfX) * tileSize
        var originY = (lastTcy - halfY) * tileSize
        return {
            x: tileLayer.x + (wp.x - originX),
            y: tileLayer.y + (wp.y - originY)
        }
    }

    function tileSource(z, tx, ty) {
        return gpsController.mapTileLocalUrl(z, tx, ty) || ""
    }

    function ensureGridCover(viewW, viewH) {
        if (viewW < 32 || viewH < 32)
            return
        var c = Math.ceil(viewW / tileSize)
        var r = Math.ceil(viewH / tileSize)
        if (c % 2 === 0)
            c++
        if (r % 2 === 0)
            r++
        c = Math.max(3, Math.min(c, 9))
        r = Math.max(3, Math.min(r, 9))
        if (c !== gridCols || r !== gridRows) {
            gridCols = c
            gridRows = r
            refreshMap()
        }
    }

    function rebuildTileList(z, tcx, tcy) {
        var halfX = Math.floor(gridCols / 2)
        var halfY = Math.floor(gridRows / 2)
        var tiles = []
        for (var dy = -halfY; dy <= halfY; dy++) {
            for (var dx = -halfX; dx <= halfX; dx++) {
                var tx = tcx + dx
                var ty = tcy + dy
                tiles.push({
                    px: (dx + halfX) * tileSize,
                    py: (dy + halfY) * tileSize,
                    z: z,
                    x: tx,
                    y: ty,
                    url: tileSource(z, tx, ty)
                })
            }
        }
        tileUrls = tiles
        var prefetchR = Math.max(halfX, halfY)
        gpsController.prefetchMapTilesRadius(z, tcx, tcy, prefetchR)
    }

    function parsePlanData() {
        var data = null
        try {
            data = JSON.parse(gpsController.planJson || "{}")
        } catch (e) {
            data = null
        }
        if (data && typeof data === "object") {
            plannedPolylines = Array.isArray(data.plannedPolylines) ? data.plannedPolylines : []
            backendActualTrack = Array.isArray(data.actualTrack) ? data.actualTrack : []
        } else {
            plannedPolylines = []
            backendActualTrack = []
        }
        updateHeading()
        routeCanvas.requestPaint()
        if (!didAutoFitPlan && mapArea.width > 64 && mapArea.height > 64
                && (plannedPolylines.length > 0 || backendActualTrack.length > 0 || localTrackPoints.length > 0)) {
            didAutoFitPlan = true
            fitToRoutes()
        }
    }

    function reloadLocalTrack() {
        try {
            var arr = JSON.parse(gpsController.trackPointsJson() || "[]")
            localTrackPoints = Array.isArray(arr) ? arr : []
        } catch (e) {
            localTrackPoints = []
        }
        updateHeading()
        routeCanvas.requestPaint()
    }

    function fitToRoutes() {
        var minLat = 999, maxLat = -999, minLon = 999, maxLon = -999
        var found = false

        function addPt(lat, lon) {
            if (!isValidLatLon(lat, lon))
                return
            if (lat < minLat) minLat = lat
            if (lat > maxLat) maxLat = lat
            if (lon < minLon) minLon = lon
            if (lon > maxLon) maxLon = lon
            found = true
        }

        if (showPlan) {
            for (var i = 0; i < plannedPolylines.length; i++) {
                var line = plannedPolylines[i]
                if (!Array.isArray(line)) continue
                for (var j = 0; j < line.length; j++) {
                    var p = line[j]
                    addPt(Number(p.lat), Number(p.lng !== undefined ? p.lng : p.lon))
                }
            }
        }

        if (showActual) {
            for (var b = 0; b < backendActualTrack.length; b++) {
                var bp = backendActualTrack[b]
                addPt(Number(bp.lat), Number(bp.lng !== undefined ? bp.lng : bp.lon))
            }
            for (var l = 0; l < localTrackPoints.length; l++) {
                var lp = localTrackPoints[l]
                addPt(Number(lp.latitude), Number(lp.longitude))
            }
        }

        if (gpsController.hasCoordinates) {
            addPt(gpsController.latitude, gpsController.longitude)
        }

        if (!found) {
            followGps = true
            refreshMap()
            return
        }

        var cLat = (minLat + maxLat) / 2.0
        var cLon = (minLon + maxLon) / 2.0
        var targetW = Math.max(120, mapArea.width - 70)
        var targetH = Math.max(120, mapArea.height - 70)
        var bestZ = 16
        for (var z = 18; z >= 10; z--) {
            var p1 = worldPixel(maxLat, minLon, z)
            var p2 = worldPixel(minLat, maxLon, z)
            if (Math.abs(p2.x - p1.x) <= targetW && Math.abs(p2.y - p1.y) <= targetH) {
                bestZ = z
                break
            }
            bestZ = z
        }

        followGps = false
        viewLat = cLat
        viewLon = cLon
        mapZoom = bestZ
        refreshMap()
        updateGpsDotPos()
    }

    function refreshMap() {
        var lat = viewLat
        var lon = viewLon
        if (followGps) {
            if (gpsController.hasCoordinates) {
                lat = gpsController.latitude
                lon = gpsController.longitude
            } else {
                lat = fallbackLat
                lon = fallbackLon
            }
            viewLat = lat
            viewLon = lon
        }

        var z = mapZoom
        var wp = worldPixel(lat, lon, z)
        var tcx = Math.floor(wp.x / tileSize)
        var tcy = Math.floor(wp.y / tileSize)
        var fx = wp.x - tcx * tileSize
        var fy = wp.y - tcy * tileSize

        markerX = (gridCols * tileSize) / 2 + (fx - tileSize / 2)
        markerY = (gridRows * tileSize) / 2 + (fy - tileSize / 2)

        var needTiles = (tcx !== lastTcx || tcy !== lastTcy || z !== lastZoom
            || gridCols !== lastGridCols || gridRows !== lastGridRows)

        if (needTiles) {
            rebuildTileList(z, tcx, tcy)
            lastTcx = tcx
            lastTcy = tcy
            lastZoom = z
            lastGridCols = gridCols
            lastGridRows = gridRows
        }
        mapReady = true
        routeCanvas.requestPaint()
    }

    function updateGpsDotPos() {
        if (!mapReady || lastTcx < 0)
            return
        var lat = gpsController.hasCoordinates ? gpsController.latitude : fallbackLat
        var lon = gpsController.hasCoordinates ? gpsController.longitude : fallbackLon
        var pt = latLonToScreen(lat, lon)
        gpsArrow.x = pt.x - gpsArrow.width / 2
        gpsArrow.y = pt.y - gpsArrow.height / 2
        if (lastArrowFixValid !== gpsController.fixValid) {
            lastArrowFixValid = gpsController.fixValid
            gpsArrow.requestPaint()
        }
    }

    Timer {
        interval: 1500
        running: mapReady
        repeat: true
        onTriggered: {
            if (lastTcx >= 0) {
                var hx = Math.floor(gridCols / 2)
                var hy = Math.floor(gridRows / 2)
                gpsController.prefetchMapTilesRadius(mapZoom, lastTcx, lastTcy, Math.max(hx, hy))
            }
        }
    }

    Connections {
        target: gpsController
        onFixChanged: {
            reloadLocalTrack()
            refreshMap()
            updateGpsDotPos()
        }
        onPlanChanged: {
            parsePlanData()
            if (!calendarPopup.visible) {
                if (gpsController.planFromDate)
                    selectedFromDate = gpsController.planFromDate
                if (gpsController.planToDate)
                    selectedToDate = gpsController.planToDate
            }
            if (pendingFitAfterFilter && !gpsController.planFetching && mapArea.width > 64 && mapArea.height > 64) {
                pendingFitAfterFilter = false
                fitToRoutes()
            }
        }
    }

    Timer {
        interval: 1500
        running: mapReady
        repeat: true
        onTriggered: {
            reloadLocalTrack()
            if (followGps)
                refreshMap()
            updateGpsDotPos()
        }
    }

    Component.onCompleted: {
        selectedFromDate = gpsController.planFromDate || todayYmd()
        selectedToDate = gpsController.planToDate || selectedFromDate
        parsePlanData()
        reloadLocalTrack()
        refreshMap()
        updateGpsDotPos()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                Layout.fillWidth: true
                text: "Map"
                color: root.iconColor
                font.pixelSize: 18
                font.bold: true
                elide: Text.ElideRight
            }

            Button {
                id: quickFilterBtn
                implicitHeight: 32
                implicitWidth: 102
                onClicked: {
                    var pos = quickFilterBtn.mapToItem(mapRoot, 0, quickFilterBtn.height + 4)
                    quickFilterPopup.x = Math.max(8, Math.min(pos.x, mapRoot.width - quickFilterPopup.width - 8))
                    quickFilterPopup.y = Math.max(8, Math.min(pos.y, mapRoot.height - quickFilterPopup.height - 8))
                    quickFilterPopup.open()
                }
                contentItem: Text {
                    text: quickFilterLabel + " ▾"
                    color: "#e9d5ff"
                    font.pixelSize: 11
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    color: "#2e1065"
                    border.color: quickFilterPopup.visible ? "#c084fc" : "#7c3aed"
                    border.width: 1
                    radius: 4
                }
            }

            Text {
                text: "From"
                color: root.textDim
                font.pixelSize: 10
            }

            Button {
                id: fromDateBtn
                implicitHeight: 32
                implicitWidth: 112
                onClicked: openCalendar("from", fromDateBtn)
                contentItem: Text {
                    text: (selectedFromDate || "YYYY-MM-DD") + " ▾"
                    color: root.text
                    font.pixelSize: 11
                    font.family: root.fontMono
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    color: root.bgCard
                    border.color: (calendarPopup.visible && calendarTarget === "from") ? "#a855f7" : root.border
                    border.width: 1
                    radius: 4
                }
            }

            Text {
                text: "To"
                color: root.textDim
                font.pixelSize: 10
            }

            Button {
                id: toDateBtn
                implicitHeight: 32
                implicitWidth: 112
                onClicked: openCalendar("to", toDateBtn)
                contentItem: Text {
                    text: (selectedToDate || "YYYY-MM-DD") + " ▾"
                    color: root.text
                    font.pixelSize: 11
                    font.family: root.fontMono
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    color: root.bgCard
                    border.color: (calendarPopup.visible && calendarTarget === "to") ? "#a855f7" : root.border
                    border.width: 1
                    radius: 4
                }
            }

            Button {
                text: "Go"
                implicitHeight: 32
                implicitWidth: 44
                onClicked: applyDateFilter()
                contentItem: Text {
                    text: parent.text
                    color: "#ffffff"
                    font.pixelSize: 11
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    color: parent.down ? "#6d28d9" : "#7c3aed"
                    radius: 4
                }
            }

            Button {
                text: "↻"
                implicitWidth: 36
                implicitHeight: 32
                onClicked: gpsController.refreshPlanVsActual()
            }
        }

        // Plan vs Actual stats strip
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 28
            color: root.bgCard
            border.color: gpsController.hasPlan ? "#7c3aed" : root.border
            border.width: 1
            radius: 4

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 10

                Text {
                    Layout.fillWidth: true
                    text: gpsController.planSummaryText
                    color: gpsController.hasPlan ? "#e9d5ff" : root.textDim
                    font.pixelSize: 11
                    font.bold: gpsController.hasPlan
                    elide: Text.ElideRight
                }

                Text {
                    text: gpsController.planStatusText
                    color: gpsController.planOnline ? root.accentGreen : root.accentOrange
                    font.pixelSize: 10
                }
            }
        }

        // Live GPS coordinates row
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: gpsController.hasCoordinates
                    ? (gpsController.latitude.toFixed(6) + ", " + gpsController.longitude.toFixed(6)
                        + (gpsController.isLastKnown ? "  (Last saved)" : "  (Live)"))
                    : (fallbackLat.toFixed(6) + ", " + fallbackLon.toFixed(6) + "  (No GPS saved yet)")
                color: gpsController.fixValid ? root.accentGreen : root.accentOrange
                font.pixelSize: 11
                font.family: root.fontMono
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                text: gpsController.fixValid
                    ? (gpsController.speedKmh.toFixed(1) + " km/h")
                    : (gpsController.isLastKnown
                        ? ("Last saved: " + (gpsController.lastTimestamp || "—"))
                        : (gpsController.statusText || "GPS disconnected — showing map"))
                color: root.textDim
                font.pixelSize: 11
                elide: Text.ElideLeft
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 240
            color: "#243447"
            border.color: root.border
            border.width: 1
            radius: 4
            clip: true

            Item {
                id: mapArea
                anchors.fill: parent

                onWidthChanged: {
                    ensureGridCover(width, height)
                    if (!didAutoFitPlan && width > 64 && height > 64
                            && (plannedPolylines.length > 0 || backendActualTrack.length > 0 || localTrackPoints.length > 0)) {
                        didAutoFitPlan = true
                        fitToRoutes()
                    }
                    updateGpsDotPos()
                    routeCanvas.requestPaint()
                }
                onHeightChanged: {
                    ensureGridCover(width, height)
                    if (!didAutoFitPlan && width > 64 && height > 64
                            && (plannedPolylines.length > 0 || backendActualTrack.length > 0 || localTrackPoints.length > 0)) {
                        didAutoFitPlan = true
                        fitToRoutes()
                    }
                    updateGpsDotPos()
                    routeCanvas.requestPaint()
                }

                Component.onCompleted: ensureGridCover(width, height)

                Item {
                    id: tileLayer
                    width: mapRoot.tileSize * mapRoot.gridCols
                    height: mapRoot.tileSize * mapRoot.gridRows
                    visible: mapReady
                    x: mapArea.width / 2 - markerX
                    y: mapArea.height / 2 - markerY

                    Repeater {
                        model: tileUrls
                        delegate: Image {
                            id: tileImg
                            property int tileZ: modelData.z
                            property int tileX: modelData.x
                            property int tileY: modelData.y
                            property string baseUrl: modelData.url
                            property int loadGen: 0
                            property bool tileLoaded: gpsController.isMapTileReady(tileZ, tileX, tileY)
                            x: modelData.px
                            y: modelData.py
                            width: mapRoot.tileSize
                            height: mapRoot.tileSize
                            source: baseUrl + (loadGen > 0 ? "?r=" + loadGen : "")
                            asynchronous: true
                            cache: false
                            fillMode: Image.Stretch

                            function checkAndReload() {
                                if (!tileImg.tileLoaded && gpsController.isMapTileReady(tileImg.tileZ, tileImg.tileX, tileImg.tileY)) {
                                    tileImg.tileLoaded = true
                                    tileImg.loadGen += 1
                                }
                            }

                            Timer {
                                interval: 1500
                                running: tileImg.visible
                                    && baseUrl.length > 0
                                    && !tileImg.tileLoaded
                                repeat: true
                                onTriggered: tileImg.checkAndReload()
                            }

                            Connections {
                                target: gpsController
                                onMapTilesChanged: tileImg.checkAndReload()
                            }
                        }
                    }
                }

                // Plan vs Actual polyline overlay
                Canvas {
                    id: routeCanvas
                    anchors.fill: parent
                    visible: mapReady

                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.reset()
                        if (!mapReady || lastTcx < 0)
                            return

                        function drawPolyline(pts, latKey, lonKey, color, lineWidth, drawEnds) {
                            if (!Array.isArray(pts) || pts.length < 1)
                                return
                            if (pts.length === 1) {
                                var pOnly = pts[0]
                                var sOnly = latLonToScreen(Number(pOnly[latKey]), Number(pOnly[lonKey]))
                                ctx.fillStyle = color
                                ctx.beginPath()
                                ctx.arc(sOnly.x, sOnly.y, 5, 0, Math.PI * 2)
                                ctx.fill()
                                return
                            }
                            ctx.strokeStyle = color
                            ctx.lineWidth = lineWidth
                            ctx.lineCap = "round"
                            ctx.lineJoin = "round"
                            ctx.beginPath()
                            var started = false
                            var firstPt = null
                            var lastPt = null
                            for (var k = 0; k < pts.length; k++) {
                                var raw = pts[k]
                                var lat = Number(raw[latKey])
                                var lon = Number(raw[lonKey] !== undefined ? raw[lonKey] : raw.lon)
                                if (!isValidLatLon(lat, lon))
                                    continue
                                var sc = latLonToScreen(lat, lon)
                                if (!started) {
                                    ctx.moveTo(sc.x, sc.y)
                                    firstPt = sc
                                    started = true
                                } else {
                                    ctx.lineTo(sc.x, sc.y)
                                }
                                lastPt = sc
                            }
                            if (started) {
                                ctx.stroke()
                                if (drawEnds && firstPt) {
                                    ctx.fillStyle = "#ffffff"
                                    ctx.beginPath()
                                    ctx.arc(firstPt.x, firstPt.y, 4.5, 0, Math.PI * 2)
                                    ctx.fill()
                                    ctx.fillStyle = color
                                    ctx.beginPath()
                                    ctx.arc(firstPt.x, firstPt.y, 3, 0, Math.PI * 2)
                                    ctx.fill()
                                }
                            }
                        }

                        // 1) Planned route (purple/violet — drawn underneath actual track)
                        if (showPlan && plannedPolylines.length > 0) {
                            for (var i = 0; i < plannedPolylines.length; i++) {
                                var line = plannedPolylines[i]
                                // Subtle dark outline for contrast over light map tiles
                                drawPolyline(line, "lat", "lng", "rgba(15,23,42,0.55)", 7.5, false)
                                drawPolyline(line, "lat", "lng", "#a855f7", 4.5, true)
                            }
                        }

                        // 2) Actual GPS track (green — backend track + live local HMI track)
                        if (showActual) {
                            if (backendActualTrack.length > 0) {
                                drawPolyline(backendActualTrack, "lat", "lng", "rgba(0,0,0,0.45)", 5.5, false)
                                drawPolyline(backendActualTrack, "lat", "lng", "#16a34a", 3.2, true)
                            }
                            if (gpsController.planIncludesToday && localTrackPoints.length > 0) {
                                drawPolyline(localTrackPoints, "latitude", "longitude", "#00e676", 2.8, false)
                            }
                        }
                    }
                }

                // Touch/drag panning
                MouseArea {
                    id: panArea
                    anchors.fill: parent
                    property real lastX: 0
                    property real lastY: 0

                    onPressed: {
                        lastX = mouse.x
                        lastY = mouse.y
                    }

                    onPositionChanged: {
                        if (!pressed || !mapReady)
                            return
                        var dx = mouse.x - lastX
                        var dy = mouse.y - lastY
                        lastX = mouse.x
                        lastY = mouse.y
                        if (Math.abs(dx) < 1 && Math.abs(dy) < 1)
                            return
                        followGps = false
                        var wp = worldPixel(viewLat, viewLon, mapZoom)
                        var nextLL = pixelToLatLon(wp.x - dx, wp.y - dy, mapZoom)
                        viewLat = nextLL.lat
                        viewLon = nextLL.lon
                        refreshMap()
                        updateGpsDotPos()
                    }
                }

                // Directional triangle arrow for current GPS location & movement heading
                Canvas {
                    id: gpsArrow
                    width: 44
                    height: 44
                    visible: mapReady
                    z: 5
                    rotation: mapRoot.currentHeadingDeg
                    transformOrigin: Item.Center

                    SequentialAnimation on opacity {
                        running: mapRoot.visible && mapReady
                        loops: Animation.Infinite
                        NumberAnimation { from: 1.0; to: 0.25; duration: 450; easing.type: Easing.InOutQuad }
                        NumberAnimation { from: 0.25; to: 1.0; duration: 450; easing.type: Easing.InOutQuad }
                    }

                    Behavior on rotation {
                        RotationAnimation {
                            duration: 250
                            direction: RotationAnimation.Shortest
                        }
                    }

                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.reset()
                        var cx = width / 2
                        // Subtle shadow
                        ctx.fillStyle = "rgba(0,0,0,0.35)"
                        ctx.beginPath()
                        ctx.moveTo(cx, 5)
                        ctx.lineTo(width - 5, height - 3)
                        ctx.lineTo(cx, height - 11)
                        ctx.lineTo(5, height - 3)
                        ctx.closePath()
                        ctx.fill()

                        // Navigation triangle arrow pointing UP (0 deg = North)
                        ctx.beginPath()
                        ctx.moveTo(cx, 3)
                        ctx.lineTo(width - 6, height - 5)
                        ctx.lineTo(cx, height - 13)
                        ctx.lineTo(6, height - 5)
                        ctx.closePath()
                        ctx.fillStyle = "#ef4444"
                        ctx.fill()
                        ctx.lineWidth = 2.5
                        ctx.strokeStyle = "#ffffff"
                        ctx.lineJoin = "round"
                        ctx.stroke()
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: !mapReady
                width: parent.width - 24
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                color: root.textDim
                font.pixelSize: 12
                text: "Loading map…"
            }

            // Legend badge
            Rectangle {
                anchors.left: parent.left
                anchors.bottom: parent.bottom
                anchors.margins: 8
                radius: 4
                color: "#aa0f172a"
                implicitWidth: legendRow.implicitWidth + 14
                implicitHeight: legendRow.implicitHeight + 8

                RowLayout {
                    id: legendRow
                    anchors.centerIn: parent
                    spacing: 10

                    RowLayout {
                        spacing: 4
                        Rectangle { width: 14; height: 4; radius: 2; color: "#a855f7" }
                        Text { text: "Planned"; color: "#f1f5f9"; font.pixelSize: 9 }
                    }
                    RowLayout {
                        spacing: 4
                        Rectangle { width: 14; height: 4; radius: 2; color: "#00e676" }
                        Text { text: "Actual"; color: "#f1f5f9"; font.pixelSize: 9 }
                    }
                    RowLayout {
                        spacing: 4
                        Canvas {
                            width: 12
                            height: 12
                            property bool isLive: gpsController.fixValid
                            onIsLiveChanged: requestPaint()
                            onPaint: {
                                var ctx = getContext("2d")
                                ctx.reset()
                                ctx.beginPath()
                                ctx.moveTo(6, 1)
                                ctx.lineTo(11, 11)
                                ctx.lineTo(6, 8)
                                ctx.lineTo(1, 11)
                                ctx.closePath()
                                ctx.fillStyle = "#ef4444"
                                ctx.fill()
                            }
                        }
                        Text {
                            text: gpsController.fixValid ? "Live GPS" : "Last saved"
                            color: "#f1f5f9"; font.pixelSize: 9
                        }
                    }
                }
            }

            // Google Maps-style floating semi-transparent zoom controls (bottom-right)
            Rectangle {
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 12
                width: 40
                radius: 8
                color: "#880f172a"
                border.color: "#55ffffff"
                border.width: 1
                z: 10
                implicitHeight: zoomCol.implicitHeight

                Column {
                    id: zoomCol
                    anchors.fill: parent

                    Rectangle {
                        width: 40
                        height: 38
                        radius: 8
                        color: zoomInMouse.pressed ? "#55ffffff" : "transparent"

                        Text {
                            anchors.centerIn: parent
                            text: "+"
                            color: "#ffffff"
                            font.pixelSize: 22
                            font.bold: true
                        }

                        MouseArea {
                            id: zoomInMouse
                            anchors.fill: parent
                            onClicked: {
                                if (mapZoom < 19) {
                                    mapZoom++
                                    refreshMap()
                                    updateGpsDotPos()
                                }
                            }
                        }
                    }

                    Rectangle {
                        width: 28
                        height: 1
                        anchors.horizontalCenter: parent.horizontalCenter
                        color: "#44ffffff"
                    }

                    Text {
                        width: 40
                        height: 18
                        text: "Z" + mapZoom
                        color: "#e2e8f0"
                        font.pixelSize: 9
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }

                    Rectangle {
                        width: 28
                        height: 1
                        anchors.horizontalCenter: parent.horizontalCenter
                        color: "#44ffffff"
                    }

                    Rectangle {
                        width: 40
                        height: 38
                        radius: 8
                        color: zoomOutMouse.pressed ? "#55ffffff" : "transparent"

                        Text {
                            anchors.centerIn: parent
                            text: "−"
                            color: "#ffffff"
                            font.pixelSize: 22
                            font.bold: true
                        }

                        MouseArea {
                            id: zoomOutMouse
                            anchors.fill: parent
                            onClicked: {
                                if (mapZoom > 10) {
                                    mapZoom--
                                    refreshMap()
                                    updateGpsDotPos()
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Quick date preset dropdown popup
    Popup {
        id: quickFilterPopup
        width: 136
        padding: 4
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color: "#111827"
            border.color: "#7c3aed"
            border.width: 1.5
            radius: 6
        }

        contentItem: Column {
            spacing: 2
            Repeater {
                model: [
                    { key: "today", label: "Today" },
                    { key: "yesterday", label: "Yesterday" },
                    { key: "last3", label: "Last 3 days" },
                    { key: "tomorrow", label: "Tomorrow" }
                ]
                delegate: Rectangle {
                    width: 128
                    height: 32
                    radius: 4
                    color: (quickFilterLabel === modelData.label)
                        ? "#7c3aed"
                        : (qfMouse.pressed ? "#334155" : "transparent")
                    Text {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        verticalAlignment: Text.AlignVCenter
                        text: modelData.label
                        color: "#f8fafc"
                        font.pixelSize: 11
                        font.bold: quickFilterLabel === modelData.label
                    }
                    MouseArea {
                        id: qfMouse
                        anchors.fill: parent
                        onClicked: applyQuickFilter(modelData.key, modelData.label)
                    }
                }
            }
        }
    }

    // Touch-friendly dropdown Calendar Popup (zero extra Qt dependencies)
    Popup {
        id: calendarPopup
        width: 266
        height: 292
        padding: 10
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color: "#111827"
            border.color: "#7c3aed"
            border.width: 1.5
            radius: 8
        }

        contentItem: ColumnLayout {
            spacing: 6

            RowLayout {
                Layout.fillWidth: true
                spacing: 4

                Button {
                    text: "‹"
                    implicitWidth: 32
                    implicitHeight: 28
                    onClicked: stepCalendarMonth(-1)
                    contentItem: Text {
                        text: parent.text
                        color: "#f8fafc"
                        font.pixelSize: 16
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        color: parent.down ? "#374151" : "#1f2937"
                        radius: 4
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: monthName(calMonth) + " " + calYear
                    color: "#f8fafc"
                    font.pixelSize: 13
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                }

                Button {
                    text: "›"
                    implicitWidth: 32
                    implicitHeight: 28
                    onClicked: stepCalendarMonth(1)
                    contentItem: Text {
                        text: parent.text
                        color: "#f8fafc"
                        font.pixelSize: 16
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        color: parent.down ? "#374151" : "#1f2937"
                        radius: 4
                    }
                }
            }

            // Weekday labels
            Row {
                spacing: 2
                Repeater {
                    model: ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]
                    delegate: Text {
                        width: 33
                        height: 20
                        text: modelData
                        color: "#94a3b8"
                        font.pixelSize: 10
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }

            // Day grid (6 rows x 7 cols)
            Grid {
                columns: 7
                spacing: 2

                Repeater {
                    model: calCells
                    delegate: Rectangle {
                        width: 33
                        height: 28
                        radius: 4
                        color: modelData.isSelected
                            ? "#7c3aed"
                            : (dayMouse.pressed ? "#334155" : "transparent")
                        border.color: modelData.isToday ? "#a855f7" : "transparent"
                        border.width: modelData.isToday ? 1.5 : 0

                        Text {
                            anchors.centerIn: parent
                            text: modelData.day
                            font.pixelSize: 11
                            font.bold: modelData.isSelected || modelData.isToday
                            color: modelData.isSelected
                                ? "#ffffff"
                                : (modelData.inMonth ? "#e2e8f0" : "#475569")
                        }

                        MouseArea {
                            id: dayMouse
                            anchors.fill: parent
                            onClicked: pickCalendarDate(modelData.ymd)
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    Layout.fillWidth: true
                    text: calendarTarget === "from" ? "Select From date" : "Select To date"
                    color: "#94a3b8"
                    font.pixelSize: 10
                }

                Button {
                    text: "Today"
                    implicitHeight: 26
                    implicitWidth: 56
                    onClicked: pickCalendarDate(todayYmd())
                    contentItem: Text {
                        text: parent.text
                        color: "#e9d5ff"
                        font.pixelSize: 10
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        color: parent.down ? "#4c1d95" : "#2e1065"
                        border.color: "#7c3aed"
                        radius: 4
                    }
                }

                Button {
                    text: "Close"
                    implicitHeight: 26
                    implicitWidth: 50
                    onClicked: calendarPopup.close()
                    contentItem: Text {
                        text: parent.text
                        color: "#cbd5e1"
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        color: parent.down ? "#334155" : "#1f2937"
                        radius: 4
                    }
                }
            }
        }
    }
}
