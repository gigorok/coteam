// The coteam Mac app: starts `coteam ui`, shows the page in its own window, stops everything on quit.
import AppKit
import UserNotifications
import WebKit

let env = ProcessInfo.processInfo.environment
let port = Int(env["COTEAM_APP_PORT"] ?? "") ?? 7777
let script = env["COTEAM_APP_SCRIPT"] ?? Bundle.main.object(forInfoDictionaryKey: "CoteamScript") as? String ?? "coteam"
let base = URL(string: "http://127.0.0.1:\(port)/")!
let logFile = FileManager.default.temporaryDirectory.appendingPathComponent("coteam-app-\(port).log")

/// Runs coteam through the user's shell: a launched app's PATH lacks claude and what members use.
/// -i as well as -l: PATH for homebrew, node and the like is often only set in .zshrc. exec makes the pid coteam's own.
func coteam(_ args: String...) throws -> Process {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/zsh")
    p.arguments = ["-ilc", "exec \"$0\" \"$@\"", script] + args
    p.standardInput = FileHandle.nullDevice
    if !FileManager.default.fileExists(atPath: logFile.path) { FileManager.default.createFile(atPath: logFile.path, contents: nil) }
    let log = try FileHandle(forWritingTo: logFile)
    log.seekToEndOfFile()
    p.standardOutput = log
    p.standardError = log
    try p.run()
    return p
}

func output(_ tool: String, _ args: [String]) -> String {
    let p = Process(), pipe = Pipe()
    p.executableURL = URL(fileURLWithPath: tool)
    p.arguments = args
    p.standardOutput = pipe
    p.standardError = FileHandle.nullDevice
    guard (try? p.run()) != nil else { return "" }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
}

func listeners() -> [Int32] {
    output("/usr/sbin/lsof", ["-nP", "-t", "-iTCP:\(port)", "-sTCP:LISTEN"]).split(separator: "\n").compactMap { Int32($0) }
}

/// Polls until the condition stops holding; false if it still holds after the limit.
func wait(seconds: Double, while cond: () -> Bool) -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while cond() {
        if Date() > end { return false }
        usleep(100_000)
    }
    return true
}

/// How many members are working across all teams, or nil if the server doesn't answer.
func workingCount() -> Int? {
    var count: Int?
    let done = DispatchSemaphore(value: 0)
    let overview = URLRequest(url: base.appendingPathComponent("api/overview"), cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 2)
    URLSession.shared.dataTask(with: overview) { data, _, _ in
        let json = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        count = (json?["teams"] as? [[String: Any]])?
            .flatMap { $0["members"] as? [[String: Any]] ?? [] }
            .filter { $0["state"] as? String == "working" }.count
        done.signal()
    }.resume()
    done.wait()
    return count
}

func isExternal(_ url: URL) -> Bool { url.host != base.host || url.port != base.port }

/// Files and links go to the default browser, which also handles downloads. Only web links: page text comes from agents.
func openInBrowser(_ url: URL?) {
    if let url = url, ["http", "https"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
}

class App: NSObject, NSApplicationDelegate, NSWindowDelegate, NSSearchFieldDelegate, WKUIDelegate, WKNavigationDelegate,
           WKScriptMessageHandlerWithReply, UNUserNotificationCenterDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var stopping = false
    var titleWatch: NSKeyValueObservation?
    let findField = NSSearchField(), findBar = NSStackView()

    func applicationDidFinishLaunching(_ note: Notification) {
        NSApp.mainMenu = menuBar()
        UNUserNotificationCenter.current().delegate = self
        let config = WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "notify")
        web = WKWebView(frame: .zero, configuration: config)
        web.uiDelegate = self
        web.navigationDelegate = self
        // The page puts the unread count in its title as "(N) ..."; show it as the Dock badge.
        // The page stops polling while it's hidden (covered, minimized, Cmd-H), so refresh the overview every 10 s then:
        // that also sends its notifications.
        // shortcut: the badge and notifications can lag 10 s (more if App Nap slows the timer) while the window isn't
        // visible; upgrade if that matters.
        Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { _ in
            if !self.stopping && (NSApp.isHidden || !self.window.occlusionState.contains(.visible)) { self.web.evaluateJavaScript("loadOverview()") }
        }
        titleWatch = web.observe(\.title) { web, _ in
            let n = web.title?.range(of: "^\\(\\d+\\) ", options: .regularExpression).map { String(web.title![$0].dropFirst().dropLast(2)) }
            NSApp.dockTile.badgeLabel = n
        }
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false  // we still use it while quitting
        window.delegate = self
        window.title = "coteam"
        findField.delegate = self
        findField.target = self
        findField.action = #selector(findChanged)
        findField.sendsSearchStringImmediately = true
        findField.widthAnchor.constraint(equalToConstant: 260).isActive = true
        let steps = NSSegmentedControl(images: ["chevron.left", "chevron.right"].map { NSImage(systemSymbolName: $0, accessibilityDescription: nil)! },
                                       trackingMode: .momentary, target: self, action: #selector(findStep(_:)))
        let done = NSButton(title: "Done", target: self, action: #selector(hideFind))
        findBar.setViews([NSView(), findField, steps, done], in: .leading)  // the empty view takes the slack, so the rest sits right
        findBar.edgeInsets = NSEdgeInsets(top: 6, left: 8, bottom: 6, right: 8)
        findBar.isHidden = true
        // Not a titlebar accessory: its vibrant appearance makes an NSSearchField draw as a white box in dark mode.
        let column = NSStackView(views: [findBar, web])
        column.orientation = .vertical
        column.spacing = 0
        web.setContentHuggingPriority(.init(1), for: .vertical)  // the page takes the height the bar leaves
        window.contentView = column
        window.center()
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.global().async { self.start() }
    }

    func start() {
        // Something already on the port: replace it if it's a coteam ui (reopening picks up new code), else touch nothing.
        let pids = listeners()
        for pid in pids {
            let command = output("/bin/ps", ["-ww", "-o", "command=", "-p", "\(pid)"])
            if command.range(of: "(^|[ /])coteam ui( |$)", options: .regularExpression) == nil {
                return fail("Port \(port) is in use by another program, so coteam can't start.\n\n\(command)")
            }
        }
        for pid in pids { kill(pid, SIGTERM) }
        _ = wait(seconds: 5) { !listeners().isEmpty }

        try? FileManager.default.removeItem(at: logFile)
        guard let server = try? coteam("ui", "--port", "\(port)") else { return fail("Couldn't run \(script).") }
        // shortcut: if the server dies later the page just shows errors; reopen the app. Upgrade when that really happens.
        DispatchQueue.main.sync { self.server = server }
        var answered = false
        let inTime = wait(seconds: 30) {
            answered = (try? Data(contentsOf: base)) != nil
            return !answered && server.isRunning
        }
        guard inTime, answered else {
            server.terminate()
            DispatchQueue.main.sync { self.server = nil }
            let log = (try? String(contentsOf: logFile, encoding: .utf8)) ?? ""
            return fail("The coteam server didn't start.\n\n\(log.suffix(1500))")
        }
        DispatchQueue.main.async { self.web.load(URLRequest(url: base)) }
    }

    func fail(_ text: String) {
        DispatchQueue.main.async {
            let alert = NSAlert()
            alert.messageText = "coteam"
            alert.informativeText = text
            alert.alertStyle = .critical
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    // Closing means quitting; the window stays open unless the quit goes ahead.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func confirmQuit() -> Bool {
        // macOS is logging out or restarting: an alert here would hold that up.
        if NSAppleEventManager.shared().currentAppleEvent?.attributeDescriptor(forKeyword: kAEQuitReason) != nil { return true }
        let working = workingCount()
        if working == 0 { return true }
        let alert = NSAlert()
        alert.messageText = working.map { $0 == 1 ? "1 agent is working." : "\($0) agents are working." } ?? "Agents may be working."
        alert.informativeText = "Quitting stops all running agents now; their current work is lost, and queued messages run when you reopen."
        // A button has one key: NSAlert would give "Cancel" only Esc, so Cancel takes Return and Esc is added here.
        let cancel = alert.addButton(withTitle: "Cancel")
        cancel.keyEquivalent = "\r"
        alert.addButton(withTitle: "Quit and stop agents").keyEquivalent = ""
        let esc = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard event.keyCode == 53 else { return event }
            cancel.performClick(nil)
            return nil
        }
        defer { esc.map(NSEvent.removeMonitor) }
        return alert.runModal() == .alertSecondButtonReturn
    }

    // The window stays up while agents stop, so the Dock doesn't say "Running in Background" and it doesn't look hung.
    func showStopping() {
        stopping = true
        let spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.startAnimation(nil)
        let label = NSTextField(labelWithString: "Stopping agents…")
        label.font = .systemFont(ofSize: 18)
        let box = NSStackView(views: [spinner, label])
        box.orientation = .vertical
        box.spacing = 16
        let view = NSView()
        view.addSubview(box)
        box.translatesAutoresizingMaskIntoConstraints = false
        box.centerXAnchor.constraint(equalTo: view.centerXAnchor).isActive = true
        box.centerYAnchor.constraint(equalTo: view.centerYAnchor).isActive = true
        window.contentView = view
    }

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        if stopping { return .terminateLater }  // another close or quit click while stopping
        guard let server = server else { return .terminateNow }  // we started nothing, so we stop nothing
        guard confirmQuit() else { return .terminateCancel }
        showStopping()
        DispatchQueue.global().async {
            if let stop = try? coteam("shutdown") { _ = wait(seconds: 30) { stop.isRunning } }
            server.terminate()
            _ = wait(seconds: 5) { server.isRunning }
            DispatchQueue.main.async { NSApp.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    // target=_blank
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        openInBrowser(action.request.url)
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, isExternal(url), url.absoluteString != "about:blank" else { return decisionHandler(.allow) }
        openInBrowser(url)
        decisionHandler(.cancel)
    }

    // Anything the view can't show (a download) in the page's own frame.
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if response.canShowMIMEType { return decisionHandler(.allow) }
        openInBrowser(response.response.url)
        decisionHandler(.cancel)
    }

    // The page's toasts, as {title, body, hash}. The reply says whether macOS took it: if not, the page draws its own card.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let from = message.frameInfo.securityOrigin  // only our server's page
        guard message.frameInfo.isMainFrame, from.protocol == base.scheme, from.host == base.host, from.port == base.port, let post = message.body as? [String: Any], let title = post["title"] as? String,
              let body = post["body"] as? String, let hash = post["hash"] as? String else { return replyHandler(false, nil) }
        func reply(_ shown: Bool, _ error: Error?) {
            if let error = error { NSLog("coteam: notification not shown: %@", String(describing: error)) }
            DispatchQueue.main.async { replyHandler(shown, nil) }
        }
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert]) { granted, error in  // asks only the first time
            guard granted else { return reply(false, error) }
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body
            content.userInfo = ["hash": hash]
            DispatchQueue.main.async {  // stopping is the main thread's
                if self.stopping { return reply(false, nil) }
                center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { reply($0 == nil, $0) }
            }
        }
    }

    // Without this nothing is shown while coteam is the active app.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list])
    }

    // A click on a notification. shortcut: one clicked after coteam quit only reopens it; upgrade if anyone misses that.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let hash = response.notification.request.content.userInfo["hash"] as? String
        DispatchQueue.main.async {
            if !self.stopping {
                NSApp.activate(ignoringOtherApps: true)
                self.window.deminiaturize(nil)
                self.window.makeKeyAndOrderFront(nil)
                // an argument, never pasted into the script
                if let hash = hash { self.web.callAsyncJavaScript("location.hash = hash", arguments: ["hash": hash], in: nil, in: .page) }
            }
            completionHandler()
        }
    }

    @objc func reload() { web.reload() }

    // The find bar: WKWebView has no system one. shortcut: matches inside collapsed elements are not found.
    // On a chat the page searches the whole log itself, so it is asked first (coteamFind, chat.js).
    @objc func showFind() {
        web.evaluateJavaScript("window.coteamFind?.()") { opened, _ in
            if opened as? Bool == true { return self.hideFind() }  // the keys go to the page's field
            self.findBar.isHidden = false; self.window.makeFirstResponder(self.findField)
        }
    }
    @objc func hideFind() { findBar.isHidden = true; window.makeFirstResponder(web) }
    @objc func findChanged() { find(false) }
    @objc func findStep(_ sender: NSSegmentedControl) { find(sender.selectedSegment == 0) }
    @objc func findNext() { find(false) }
    @objc func findPrevious() { find(true) }
    func setFindColor(_ color: NSColor) { findField.textColor = color; (findField.currentEditor() as? NSTextView)?.textColor = color }  // the live editor keeps its own color
    func find(_ backwards: Bool) {
        setFindColor(.labelColor)
        guard !findField.stringValue.isEmpty else { return }
        let config = WKFindConfiguration()
        config.backwards = backwards
        config.wraps = true
        web.find(findField.stringValue, configuration: config) { if !$0.matchFound { self.setFindColor(.systemRed) } }  // no count: WKWebView gives none
    }
    func control(_ control: NSControl, textView: NSTextView, doCommandBy command: Selector) -> Bool {
        if command == #selector(NSResponder.insertNewline(_:)) { find(NSApp.currentEvent?.modifierFlags.contains(.shift) ?? false); return true }
        if command != #selector(NSResponder.cancelOperation(_:)) { return false }
        hideFind()
        return true
    }

    // Cmd-C and Cmd-V only reach a WKWebView through menu items.
    func menuBar() -> NSMenu {
        func menu(_ title: String, _ items: [(String, Selector, String)]) -> NSMenuItem {
            let sub = NSMenu(title: title)
            for (name, action, key) in items { sub.addItem(withTitle: name, action: action, keyEquivalent: key) }
            let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            item.submenu = sub
            return item
        }
        let bar = NSMenu()
        bar.addItem(menu("coteam", [("Hide coteam", #selector(NSApplication.hide(_:)), "h"),
                                    ("Quit coteam", #selector(NSApplication.terminate(_:)), "q")]))
        bar.addItem(menu("Edit", [("Undo", Selector(("undo:")), "z"), ("Redo", Selector(("redo:")), "Z"),
                                  ("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"),
                                  ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a"),
                                  ("Find…", #selector(showFind), "f"), ("Find Next", #selector(findNext), "g"),
                                  ("Find Previous", #selector(findPrevious), "G")]))
        let view = menu("View", [("Reload", #selector(reload), "r")])
        view.submenu?.items[0].target = self  // explicit, so it works whatever has focus
        bar.addItem(view)
        let windows = menu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
                                      ("Close", #selector(NSWindow.performClose(_:)), "w")])
        bar.addItem(windows)
        NSApp.windowsMenu = windows.submenu
        return bar
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
