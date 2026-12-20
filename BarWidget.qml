import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "quaternion.kreta"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property string helper: String(Qt.resolvedUrl("kreta.py")).replace(/^file:\/\//, "")
  readonly property int refreshMinutes: Math.max(0, Number(setting("refreshMinutes", 30)) || 0)
  readonly property bool showAverage: setting("showAverage", true) !== false

  // Also the state `omarchy agent look plugin --set` can fill in.
  property bool signedIn: false
  property var report: null
  property string institute: ""
  property string errorCode: ""
  property string errorMessage: ""
  property var schools: []
  property bool popupOpen: false
  readonly property bool opened: popupOpen
  readonly property bool busy: worker.running

  function open() { view.tab = 0; popupOpen = true; refresh(300) }
  function close() { popupOpen = false }
  function toggle() { if (popupOpen) close(); else open() }
  function refresh(maxAge) { run(["fetch", "--max-age", String(maxAge || 0)], null) }

  function run(args, input) {
    if (worker.running) {
      // A click during a background refresh runs after it; extra refreshes drop.
      if (args[0] !== "fetch") { worker.nextArgs = args; worker.nextInput = input }
      return false
    }
    worker.command_ = args[0]
    worker.input = input ? JSON.stringify(input) + "\n" : ""
    worker.command = ["python3", "-I", root.helper].concat(args)
    worker.stdinEnabled = true
    worker.running = true
    return true
  }

  function searchSchools(query) {
    if (finder.running) { finder.pending = query; return }
    finder.pending = null
    finder.input = JSON.stringify({ query: query }) + "\n"
    finder.stdinEnabled = true
    finder.running = true
  }

  function apply(text) {
    var result
    try { result = JSON.parse(text) } catch (e) { errorCode = "unexpected"; errorMessage = ""; return }
    if (result.url) {
      errorCode = ""
      Quickshell.execDetached(["xdg-open", result.url])
      view.browserStep = true
      return
    }
    errorCode = result.error || ""
    errorMessage = result.message || ""
    if (result.signedIn === undefined) return
    if (result.signedIn && !signedIn) view.resetLogin()
    var switched = signedIn !== result.signedIn || worker.command_ === "logout"
    signedIn = result.signedIn
    institute = result.institute || ""
    // The other monitors' widgets follow a sign-in or sign-out.
    if (switched && worker.command_ !== "fetch") Qt.callLater(root.broadcast, "sync")
    report = result.signedIn ? (result.report || report) : null
  }

  Process {
    id: worker
    property string input: ""
    property string command_: ""
    property var nextArgs: null
    property var nextInput: null
    onExited: if (nextArgs !== null) Qt.callLater(function() {
      var args = worker.nextArgs
      if (args === null) return
      worker.nextArgs = null
      root.run(args, worker.nextInput)
      worker.nextInput = null
    })
    onStarted: {
      if (input !== "") write(input)
      input = ""
      stdinEnabled = false
    }
    stdout: StdioCollector { onStreamFinished: root.apply(text) }
  }

  Process {
    id: finder
    property string input: ""
    property var pending: null
    command: ["python3", "-I", root.helper, "schools"]
    onStarted: {
      write(input)
      stdinEnabled = false
    }
    onExited: if (pending !== null) Qt.callLater(root.searchSchools, pending)
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          const result = JSON.parse(text)
          root.schools = result.schools || []
          if (result.error) root.errorCode = result.error
        } catch (e) { root.schools = [] }
      }
    }
  }

  // Cheap when the cache is fresh: the helper only goes online when it is older.
  Timer {
    interval: Math.max(5, root.refreshMinutes) * 60000
    running: root.refreshMinutes > 0 && root.signedIn
    repeat: true
    onTriggered: root.refresh(Math.max(5, root.refreshMinutes) * 60 - 30)
  }

  // Show what is cached (or the signed-out state) once the bar has settled.
  Timer {
    interval: 1500
    running: true
    onTriggered: root.refresh(root.refreshMinutes > 0 ? root.refreshMinutes * 60 : 86400)
  }

  function openWeb(url) {
    Quickshell.execDetached(["xdg-open", url])
    close()
  }

  function sync() { refresh(3600) }

  ShellIpc {
    target: "quaternion.kreta"
    function open(): void { root.open() }
    function close(): void { root.close() }
    function toggle(): void { root.toggle() }
    function refresh(): void { root.refresh(0) }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.showAverage && !root.vertical && root.report && root.report.overall
      ? "󰑴 " + Commons.I18n.formatNumber(root.report.overall, 2) : "󰑴"
    active: view.urgentChanges > 0
    tooltipText: !root.signedIn ? strings.t("tooltip.signedOut")
      : view.urgentChanges > 0 ? strings.tn("tooltip.changes", view.urgentChanges).arg(Commons.I18n.formatNumber(view.urgentChanges))
      : strings.t("tooltip.signedIn")
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) root.refresh(0)
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    focusTarget: view
    contentWidth: popup.fittedContentWidth(Style.space(580))
    contentHeight: popup.fittedContentHeight(view.implicitHeight)

    View {
      id: view
      anchors.fill: parent
      signedIn: root.signedIn
      report: root.report
      busy: root.busy
      errorCode: root.errorCode
      errorMessage: root.errorMessage
      schools: root.schools
      onCloseRequested: root.close()
      onDktRequested: root.openWeb("https://dkttanulo.e-kreta.hu/")
      onDashboardRequested: {
        // The code becomes part of the address, so only a plain host label passes.
        if (/^[a-z0-9][a-z0-9-]{1,63}$/.test(root.institute))
          root.openWeb("https://" + root.institute + ".e-kreta.hu/")
      }
      onRefreshRequested: root.refresh(0)
      onLogoutRequested: root.run(["logout"], null)
      onSchoolQuery: function(query) { root.searchSchools(query) }
      onLoginRequested: function(institute, username, password) {
        root.errorCode = ""
        root.run(["login"], { institute: institute, username: username, password: password })
      }
      onBrowserStartRequested: root.run(["browser-start"], null)
      onBrowserFinishRequested: function(redirect) { root.run(["browser-finish"], { redirect: redirect }) }
    }
  }
}
