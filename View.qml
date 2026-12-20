import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Popup content. It only shows what it is given and emits what the user asks
// for; BarWidget.qml talks to the helper.
PanelKeyCatcher {
  id: root

  property bool signedIn: false
  property var report: null
  property bool busy: false
  property string errorCode: ""
  property string errorMessage: ""
  property var schools: []

  property int tab: 0
  property string expanded: ""
  property string institute: ""
  property bool browserStep: false

  signal dktRequested()
  signal dashboardRequested()
  signal refreshRequested()
  signal logoutRequested()
  signal schoolQuery(string query)
  signal loginRequested(string institute, string username, string password)
  signal browserStartRequested()
  signal browserFinishRequested(string redirect)

  readonly property color fg: Commons.Color.popups.text
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.62)
  readonly property color urgent: Commons.Color.urgent

  readonly property var subjects: report && report.subjects ? report.subjects : []
  readonly property var months: report && report.months ? report.months : []
  readonly property var homework: report && report.homework ? report.homework : []
  readonly property var changes: report && report.changes ? report.changes : []
  readonly property var nextDay: report && report.day ? report.day : []
  readonly property var warnings: report && report.warnings ? report.warnings : []

  readonly property var absences: report && report.absences ? report.absences : null
  readonly property var dueHomework: homework.filter(function(h) { return !h.past }).slice(0, 3)
  readonly property var recentGrades: {
    const all = []
    for (let i = 0; i < subjects.length; i++)
      for (let j = 0; j < subjects[i].grades.length; j++) {
        const g = subjects[i].grades[j]
        all.push({ subject: subjects[i].name, date: g.date, value: g.value, text: g.text })
      }
    return all.sort(function(a, b) { return b.date.localeCompare(a.date) }).slice(0, 5)
  }

  // Changes today or tomorrow turn the bar icon urgent.
  readonly property int urgentChanges: {
    var limit = isoDay(1), today = isoDay(0), count = 0
    for (let i = 0; i < changes.length; i++)
      if (changes[i].date >= today && changes[i].date <= limit) count++
    return count
  }

  implicitHeight: Math.min(column.implicitHeight, Style.space(600))
  blocked: schoolField.activeFocus || userField.activeFocus || passwordField.activeFocus || redirectField.activeFocus

  onMoveRequested: function(dx, dy) {
    if (dx !== 0 && signedIn) tab = (tab + dx + 5) % 5
    if (dy !== 0) scroller.contentY = Math.max(0, Math.min(scroller.contentHeight - scroller.height, scroller.contentY + dy * Style.space(48)))
  }
  onTabRequested: function(direction) { if (signedIn) tab = (tab + direction + 5) % 5 }
  onTextKey: function(t) { if (t === "r" && signedIn) refreshRequested() }
  onTabChanged: scroller.contentY = 0

  function isoDay(offset) {
    var d = new Date()
    d.setDate(d.getDate() + offset)
    return d.getFullYear() + "-" + String(d.getMonth() + 101).slice(1) + "-" + String(d.getDate() + 100).slice(1)
  }
  function formatDay(iso, format) {
    var p = String(iso).split("-")
    if (p.length < 2) return ""
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2] || 1)).toLocaleDateString(Qt.locale(Commons.I18n.formatLocale), format)
  }
  function num(value) { return value === null || value === undefined ? "–" : Commons.I18n.formatNumber(value, 2) }
  function whole(value) { return Commons.I18n.formatNumber(value) }
  function resetLogin() {
    passwordField.text = ""
    redirectField.text = ""
    browserStep = false
    tab = 0
    root.forceActiveFocus()
  }
  function submit() {
    var code = institute !== "" ? institute : schoolField.text.trim().toLowerCase()
    if (busy || userField.text === "" || passwordField.text === "") return
    loginRequested(code, userField.text, passwordField.text)
    passwordField.text = ""
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    wrapMode: Text.Wrap
    horizontalAlignment: Text.AlignLeft
  }
  component Muted: PlainText {
    color: root.dim
    font.pixelSize: Style.font.bodySmall
  }
  component Heading: PlainText {
    font.pixelSize: Style.font.subtitle
    font.bold: true
    topPadding: Style.space(8)
  }
  component Field: TextField {
    width: parent.width
    foreground: root.fg
    Keys.onEscapePressed: root.closeRequested()
  }

  // A label with its value at the far side.
  component Pair: Item {
    property string label: ""
    property string value: ""
    property color tint: root.fg
    width: parent.width
    height: Math.max(left.implicitHeight, right.implicitHeight)
    PlainText { id: left; anchors.left: parent.left; anchors.right: right.left; anchors.rightMargin: Style.space(10); text: parent.label }
    PlainText { id: right; anchors.right: parent.right; text: parent.value; color: parent.tint }
  }

  component LessonRow: Row {
    id: lessonRow
    property var lesson
    width: parent.width
    spacing: Style.space(10)

    Muted {
      id: when
      width: Style.space(92)
      text: (lessonRow.lesson.number !== null ? root.whole(lessonRow.lesson.number) + ".  " : "") + lessonRow.lesson.start
    }
    Column {
      width: lessonRow.width - when.width - lessonRow.spacing
      PlainText {
        width: parent.width
        text: lessonRow.lesson.subject
        font.strikeout: lessonRow.lesson.cancelled
      }
      Muted {
        width: parent.width
        visible: text !== ""
        color: lessonRow.lesson.cancelled || lessonRow.lesson.substitute !== "" ? root.urgent : root.dim
        text: lessonRow.lesson.cancelled ? strings.t("lesson.cancelled")
          : lessonRow.lesson.substitute !== "" ? strings.t("lesson.substitute").arg(lessonRow.lesson.substitute)
          : [lessonRow.lesson.teacher, lessonRow.lesson.room].filter(function(s) { return s !== "" }).join(" · ")
      }
    }
  }

  Flickable {
    id: scroller
    anchors.fill: parent
    contentWidth: width
    contentHeight: column.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    interactive: contentHeight > height

    Column {
      id: column
      width: scroller.width
      spacing: Style.space(8)

      PlainText {
        width: parent.width
        visible: root.errorCode !== ""
        color: root.urgent
        text: root.errorCode === "bad_credentials" && root.errorMessage !== "" ? root.errorMessage
          : strings.t("error." + root.errorCode, strings.t("error.unexpected"))
            + (root.errorCode === "unexpected" && root.errorMessage !== "" ? " (" + root.errorMessage + ")" : "")
      }

      // ---- Signed out
      Column {
        width: parent.width
        spacing: Style.space(8)
        visible: !root.signedIn

        Heading { text: strings.t("login.title"); topPadding: 0 }
        Muted { width: parent.width; text: strings.t("login.privacy") }

        Muted { text: strings.t("login.school") }
        Field {
          id: schoolField
          placeholderText: strings.t("login.schoolHint")
          KeyNavigation.tab: userField
          onTextEdited: { root.institute = ""; searchDelay.restart() }
          onAccepted: userField.forceActiveFocus()
          Timer { id: searchDelay; interval: 350; onTriggered: root.schoolQuery(schoolField.text) }
        }
        Column {
          width: parent.width
          visible: root.institute === "" && schoolField.text.length >= 3
          Repeater {
            model: root.schools
            delegate: Rectangle {
              id: school
              required property var modelData
              width: parent.width
              height: schoolName.implicitHeight + Style.space(10)
              radius: Style.cornerRadius
              color: schoolMouse.containsMouse ? Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.1) : "transparent"
              PlainText {
                id: schoolName
                anchors.verticalCenter: parent.verticalCenter
                x: Style.space(8)
                width: parent.width - Style.space(16)
                text: school.modelData.name
                font.pixelSize: Style.font.bodySmall
              }
              MouseArea {
                id: schoolMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                  root.institute = school.modelData.code
                  schoolField.text = school.modelData.name
                  userField.forceActiveFocus()
                }
              }
            }
          }
        }

        Muted { text: strings.t("login.username") }
        Field {
          id: userField
          KeyNavigation.tab: passwordField
          KeyNavigation.backtab: schoolField
          onAccepted: passwordField.forceActiveFocus()
        }
        Muted { text: strings.t("login.password") }
        Field {
          id: passwordField
          password: true
          KeyNavigation.backtab: userField
          onAccepted: root.submit()
        }
        Row {
          spacing: Style.space(8)
          Button {
            text: root.busy ? strings.t("login.working") : strings.t("login.submit")
            foreground: root.fg
            bordered: true
            onClicked: root.submit()
          }
          Button {
            text: strings.t("login.browser")
            foreground: root.fg
            onClicked: root.browserStartRequested()
          }
        }
        Column {
          width: parent.width
          spacing: Style.space(8)
          visible: root.browserStep
          Muted { width: parent.width; text: strings.t("login.browserHelp") }
          Field {
            id: redirectField
            placeholderText: "https://mobil.e-kreta.hu/…?code=…"
            onAccepted: root.browserFinishRequested(text)
          }
          Button {
            text: strings.t("login.finish")
            foreground: root.fg
            bordered: true
            onClicked: root.browserFinishRequested(redirectField.text)
          }
        }
      }

      // ---- Signed in
      Column {
        width: parent.width
        spacing: Style.space(8)
        visible: root.signedIn

        Item {
          width: parent.width
          height: actions.implicitHeight
          PlainText {
            anchors.left: parent.left
            anchors.right: actions.left
            anchors.verticalCenter: parent.verticalCenter
            text: root.report && root.report.student ? root.report.student.name || "KRÉTA" : "KRÉTA"
            font.pixelSize: Style.font.subtitle
            font.bold: true
          }
          Row {
            id: actions
            anchors.right: parent.right
            Button { text: strings.t("action.openDkt"); foreground: root.fg; onClicked: root.dktRequested() }
            Button { text: strings.t("action.openBrowser"); foreground: root.fg; onClicked: root.dashboardRequested() }
            Button { text: "󰑐"; foreground: root.fg; tooltipText: strings.t("action.refresh"); onClicked: root.refreshRequested() }
            Button { text: "󰍃"; foreground: root.fg; tooltipText: strings.t("action.logout"); onClicked: root.logoutRequested() }
          }
        }
        Muted {
          width: parent.width
          text: root.busy ? strings.t("status.loading")
            : root.report ? strings.t("status.updated").arg(new Date(root.report.fetchedAt * 1000).toLocaleString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat))
            : strings.t("status.noData")
        }
        Muted {
          width: parent.width
          visible: root.warnings.filter(function(w) { return w !== "dkt" }).length > 0
          color: root.urgent
          text: strings.t("status.partial")
        }

        Flow {
          width: parent.width
          spacing: Style.space(6)
          Repeater {
            model: ["tab.overview", "tab.subjects", "tab.homework", "tab.changes", "tab.absences"]
            delegate: Button {
              required property string modelData
              required property int index
              text: strings.t(modelData)
              foreground: root.fg
              active: root.tab === index
              bordered: true
              onClicked: root.tab = index
            }
          }
        }

        // ---- Overview
        Column {
          width: parent.width
          spacing: Style.space(6)
          visible: root.tab === 0

          Row {
            spacing: Style.space(10)
            PlainText {
              text: root.num(root.report ? root.report.overall : null)
              font.pixelSize: Style.font.subtitle * 2
              font.bold: true
            }
            Muted { anchors.verticalCenter: parent.verticalCenter; text: strings.t("grades.overall") }
          }
          Muted {
            width: parent.width
            visible: root.absences !== null
            color: root.absences && root.absences.unjustified > 0 ? root.urgent : root.dim
            text: root.absences ? strings.t("overview.absences")
              .arg(root.whole(root.absences.total)).arg(root.whole(root.absences.unjustified)).arg(root.whole(root.absences.pending)) : ""
          }

          Heading { visible: root.recentGrades.length > 0; text: strings.t("overview.latest") }
          Repeater {
            model: root.recentGrades
            delegate: Pair {
              required property var modelData
              label: modelData.subject + "  ·  " + root.formatDay(modelData.date, "MMM d.")
              value: modelData.value > 0 ? root.whole(modelData.value) : modelData.text
            }
          }

          Heading { visible: root.months.length > 0; text: strings.t("grades.monthly") }
          Repeater {
            model: root.months
            delegate: Pair {
              required property var modelData
              label: root.formatDay(modelData.month, "MMMM yyyy")
              value: strings.tn("grades.count", modelData.count).arg(root.whole(modelData.count)) + "   " + root.num(modelData.average)
            }
          }

          Heading { text: strings.t("changes.title") }
          Muted { width: parent.width; visible: root.changes.length === 0; text: strings.t("changes.none") }
          Repeater {
            model: root.changes.slice(0, 3)
            delegate: Column {
              id: soon
              required property var modelData
              width: parent.width
              Muted { text: root.formatDay(soon.modelData.date, "dddd, MMM d."); font.bold: true }
              LessonRow { lesson: soon.modelData }
            }
          }

          Heading { text: strings.t("overview.homework") }
          Muted { visible: root.dueHomework.length === 0; text: strings.t("homework.none") }
          Repeater {
            model: root.dueHomework
            delegate: Pair {
              required property var modelData
              label: modelData.subject
              value: root.formatDay(modelData.due, "ddd, MMM d.")
            }
          }
        }

        // ---- Subjects
        Column {
          width: parent.width
          spacing: Style.space(6)
          visible: root.tab === 1

          Muted { visible: root.subjects.length === 0; text: strings.t("grades.none") }
          Repeater {
            model: root.subjects
            delegate: Column {
              id: subject
              required property var modelData
              readonly property bool unfolded: root.expanded === modelData.name
              width: parent.width
              spacing: Style.space(2)

              Item {
                width: parent.width
                height: title.implicitHeight + recent.implicitHeight + Style.space(6)
                PlainText { id: title; anchors.left: parent.left; anchors.right: average.left; text: subject.modelData.name }
                Muted {
                  id: recent
                  anchors.top: title.bottom
                  anchors.left: parent.left
                  anchors.right: average.left
                  elide: Text.ElideRight
                  wrapMode: Text.NoWrap
                  text: subject.modelData.grades.slice(0, 12).map(function(g) { return g.value > 0 ? root.whole(g.value) : g.text }).join("  ")
                }
                PlainText {
                  id: average
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  text: root.num(subject.modelData.average)
                  font.bold: true
                  color: subject.modelData.average !== null && subject.modelData.average < 2 ? root.urgent : root.fg
                }
                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.expanded = subject.unfolded ? "" : subject.modelData.name
                }
              }

              Column {
                width: parent.width
                visible: subject.unfolded
                spacing: Style.space(4)
                bottomPadding: Style.space(6)
                Muted {
                  visible: subject.modelData.halfYear > 0
                  text: strings.t("grades.halfYear").arg(root.whole(subject.modelData.halfYear))
                }
                Muted {
                  visible: subject.modelData.endYear > 0
                  text: strings.t("grades.endYear").arg(root.whole(subject.modelData.endYear))
                }
                Repeater {
                  model: subject.unfolded ? subject.modelData.grades : []
                  delegate: Muted {
                    required property var modelData
                    width: parent.width
                    leftPadding: Style.space(10)
                    text: [modelData.value > 0 ? root.whole(modelData.value) : modelData.text,
                      root.formatDay(modelData.date, "MMM d."),
                      modelData.weight !== 100 ? root.whole(modelData.weight) + "%" : "",
                      modelData.topic].filter(function(s) { return s !== "" }).join(" · ")
                  }
                }
              }
            }
          }
        }

        // ---- Homework
        Column {
          width: parent.width
          spacing: Style.space(10)
          visible: root.tab === 2

          Muted { visible: root.homework.length === 0; text: strings.t("homework.none") }
          Muted { width: parent.width; visible: root.warnings.indexOf("dkt") >= 0; text: strings.t("homework.noDkt") }
          Repeater {
            model: root.homework
            delegate: Column {
              id: task
              required property var modelData
              width: parent.width
              opacity: modelData.past ? 0.55 : 1
              PlainText { width: parent.width; text: task.modelData.subject; font.bold: true }
              Muted { width: parent.width; text: strings.t("homework.due").arg(root.formatDay(task.modelData.due, "ddd, MMM d.")) }
              PlainText { width: parent.width; text: task.modelData.text; maximumLineCount: 8; elide: Text.ElideRight }
            }
          }
        }

        // ---- Timetable changes
        Column {
          width: parent.width
          spacing: Style.space(6)
          visible: root.tab === 3

          Heading { text: strings.t("changes.title"); topPadding: 0 }
          Muted { width: parent.width; visible: root.changes.length === 0; text: strings.t("changes.none") }
          Repeater {
            model: root.changes
            delegate: Column {
              id: change
              required property var modelData
              required property int index
              width: parent.width
              spacing: Style.space(2)
              Muted {
                visible: change.index === 0 || root.changes[change.index - 1].date !== change.modelData.date
                text: root.formatDay(change.modelData.date, "dddd, MMM d.")
                font.bold: true
              }
              LessonRow { lesson: change.modelData }
            }
          }

          Heading {
            visible: root.nextDay.length > 0
            text: root.nextDay.length > 0 ? root.formatDay(root.nextDay[0].date, "dddd, MMM d.") : ""
          }
          Repeater {
            model: root.nextDay
            delegate: LessonRow {
              required property var modelData
              lesson: modelData
            }
          }
        }

        // ---- Absences
        Column {
          width: parent.width
          spacing: Style.space(4)
          visible: root.tab === 4

          Muted { visible: root.absences === null; text: strings.t("status.noData") }
          Pair { visible: root.absences !== null; label: strings.t("absence.total"); value: root.absences ? root.whole(root.absences.total) : "" }
          Pair { visible: root.absences !== null; label: strings.t("absence.justified"); value: root.absences ? root.whole(root.absences.justified) : "" }
          Pair { visible: root.absences !== null; label: strings.t("absence.pending"); value: root.absences ? root.whole(root.absences.pending) : "" }
          Pair {
            visible: root.absences !== null
            label: strings.t("absence.unjustified")
            value: root.absences ? root.whole(root.absences.unjustified) : ""
            tint: root.absences && root.absences.unjustified > 0 ? root.urgent : root.fg
          }
          Pair {
            visible: root.absences !== null && root.absences.lates > 0
            label: strings.t("absence.lates")
            value: root.absences ? strings.t("absence.lateTotal").arg(root.whole(root.absences.lates)).arg(root.whole(root.absences.lateMinutes)) : ""
          }

          Muted { visible: root.absences !== null && root.absences.items.length === 0; text: strings.t("absence.none") }
          Repeater {
            model: root.tab === 4 && root.absences ? root.absences.items : []
            delegate: Column {
              id: absence
              required property var modelData
              required property int index
              width: parent.width
              Muted {
                visible: absence.index === 0 || root.absences.items[absence.index - 1].date !== absence.modelData.date
                topPadding: Style.space(8)
                text: root.formatDay(absence.modelData.date, "yyyy MMMM d., dddd")
                font.bold: true
              }
              Pair {
                label: (absence.modelData.number !== null ? root.whole(absence.modelData.number) + ".  " : "") + absence.modelData.subject
                value: strings.t("absence." + absence.modelData.state)
                tint: absence.modelData.state === "unjustified" ? root.urgent : root.fg
              }
              Muted {
                width: parent.width
                visible: text !== ""
                text: [absence.modelData.late ? strings.t("absence.late").arg(root.whole(absence.modelData.minutes)) : "",
                  absence.modelData.reason].filter(function(s) { return s !== "" }).join(" · ")
              }
            }
          }
        }
      }
    }
  }
}
