// GRIT Film Studio: the native Mac window.
// A small AppKit app around Apple's own WebKit. It starts the studio (a local Python server) through start.sh,
// waits until it answers, then shows it in a real Mac window with a Dock icon, menus and Cmd+Q.
// The studio runs only while the app is open (or finishing a video you chose to keep making). Quitting stops it.
// A deleted and reinstalled app starts brand new; Settings › Remove from this Mac clears everything.
import Cocoa
import WebKit
import UniformTypeIdentifiers
import UserNotifications
import Darwin

let port = ProcessInfo.processInfo.environment["FILM_STUDIO_PORT"] ?? "8795"
let home = URL(string: "http://127.0.0.1:\(port)/")!
let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

let dataDir = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".grit-film-studio")
let installMark = dataDir.appendingPathComponent("install.bookmark")
let keychainService = "GRIT Film Studio"
let defaultVideos = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Movies/GRIT Film Studio")

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate, WKScriptMessageHandler,
                         UNUserNotificationCenterDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var started = false
    var beat: Timer?
    var quitting = false
    var awake: NSObjectProtocol?

    func applicationDidFinishLaunching(_ note: Notification) {
        if ProcessInfo.processInfo.environment["FILM_STUDIO_NO_MOVE"] == nil, offerMoveToApplications() { return }
        // No App Nap: in the background (paying in the browser, a long render) macOS would slow the heartbeat
        // below, and the studio stops itself when it hears nothing from the window for a while.
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep,
                                                      reason: "GRIT Film Studio keeps its studio running")
        buildMenu()
        UNUserNotificationCenter.current().delegate = self
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "studio")       // Quit and Remove from this Mac, from the page
        config.websiteDataStore = .default()                      // keeps the theme choice (localStorage)
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")
        config.mediaTypesRequiringUserActionForPlayback = []
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        web.setValue(false, forKey: "drawsBackground")             // no white flash while loading

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1360, height: 880),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "GRIT Film Studio"
        window.minSize = NSSize(width: 960, height: 640)
        window.backgroundColor = NSColor(red: 0.063, green: 0.071, blue: 0.067, alpha: 1)   // #101211
        window.contentView = web
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("GRITFilmStudioWindow")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        web.loadHTMLString(loadingPage("Opening GRIT Film Studio…"), baseURL: nil)
        prepareInstall {
            self.startStudio()
            self.beat = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { _ in self.heartbeat() }
            DispatchQueue.main.asyncAfter(deadline: .now() + 20) { self.checkUpdateNotice() }
            self.updateTimer = Timer.scheduledTimer(withTimeInterval: 1800, repeats: true) { _ in self.checkUpdateNotice() }
        }
    }

    // ---------------------------------------------------------------- "a new version is ready" as this app's notification
    // Posted by the app itself (not a script), so clicking it opens the studio, not Script Editor.
    var updateTimer: Timer?
    func checkUpdateNotice() {
        DispatchQueue.global().async {
            guard let d = self.http("GET", "api/update", nil),
                  let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                  (o["available"] as? Bool) == true, let v = o["latest"] as? String, !v.isEmpty,
                  UserDefaults.standard.string(forKey: "notifiedVersion") != v else { return }
            let center = UNUserNotificationCenter.current()
            center.requestAuthorization(options: [.alert, .sound]) { granted, err in
                if !granted { self.log("update notice not shown (notifications off: \(err?.localizedDescription ?? "not allowed"))"); return }
                let c = UNMutableNotificationContent()
                c.title = "GRIT Film Studio update"
                c.body = "Version \(v) is ready. Click to open the studio, then click Update now."
                center.add(UNNotificationRequest(identifier: "update-\(v)", content: c, trigger: nil)) { e in
                    if e == nil { UserDefaults.standard.set(v, forKey: "notifiedVersion") }
                }
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        DispatchQueue.main.async {
            self.window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            if self.started { self.web.load(URLRequest(url: home)) }   // fresh page: the Update now bar is on it
        }
        done()
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .sound])
    }

    // ---------------------------------------------------------------- a deleted and reinstalled app starts brand new
    // The app remembers which copy of itself was opened last (a Finder bookmark follows the app when it's moved).
    // If that copy has since gone to the Bin or been deleted, this is a reinstall: everything the studio saved is
    // cleared first (sign-ins, keys, settings, history, tools, window data). Finished videos in Movies stay.
    // A new version opened while the old copy is still installed (an update) keeps everything.
    func prepareInstall(_ done: @escaping () -> Void) {
        let me = originalURL(Bundle.main.bundleURL)
        var fresh = false
        var why = "same app"
        let updating = dataDir.appendingPathComponent("updating")   // left by the studio's own updater (Update now)
        if FileManager.default.fileExists(atPath: updating.path) {
            try? FileManager.default.removeItem(at: updating)
            why = "updated inside the app"
        } else if FileManager.default.fileExists(atPath: installMark.path) {
            switch previousCopy() {
            case .installed(let p): why = "previous copy still installed at " + p
            case .gone(let r): fresh = true; why = "previous copy " + r
            }
        } else if FileManager.default.fileExists(atPath: dataDir.path) {
            fresh = true; why = "data from an older version or a removed copy"
        } else {
            why = "first install"
        }
        let note = "open \(appVersion) from \(me.path): \(fresh ? "START FRESH" : "keep data") (\(why))"
        let finish = {
            try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
            if let b = try? me.bookmarkData(options: [], includingResourceValuesForKeys: nil, relativeTo: nil) {
                try? b.write(to: installMark)
            }
            self.openedFrom = me.path
            self.log(note)
            done()
        }
        if fresh { clearEverything(alsoVideos: false) { finish() } } else { finish() }
    }

    // Everything the studio keeps on this Mac, except your finished videos (unless asked).
    func clearEverything(alsoVideos: Bool, _ done: @escaping () -> Void) {
        DispatchQueue.global().async {
            self.stopServer()
            var videos = defaultVideos
            if let d = try? Data(contentsOf: dataDir.appendingPathComponent("settings.json")),
               let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any], let lib = o["library"] as? String, !lib.isEmpty {
                videos = URL(fileURLWithPath: (lib as NSString).expandingTildeInPath)
            }
            try? FileManager.default.removeItem(at: dataDir)
            for _ in 0..<30 {                                         // every key the studio saved in the Keychain
                if self.run("/usr/bin/security", ["delete-generic-password", "-s", keychainService]) != 0 { break }
            }
            let agent = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/LaunchAgents/io.grittech.filmstudio.plist")
            if FileManager.default.fileExists(atPath: agent.path) {   // older versions' "start at login"
                _ = self.run("/bin/launchctl", ["unload", agent.path])
                try? FileManager.default.removeItem(at: agent)
            }
            if alsoVideos, FileManager.default.fileExists(atPath: videos.path) {
                try? FileManager.default.trashItem(at: videos, resultingItemURL: nil)
            }
            DispatchQueue.main.async {
                if let id = Bundle.main.bundleIdentifier { UserDefaults.standard.removePersistentDomain(forName: id) }
                WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) { done() }
            }
        }
    }

    enum Previous { case installed(String), gone(String) }

    // Where is the copy that was opened last? Still installed (here or moved), or in the Bin / deleted.
    func previousCopy() -> Previous {
        guard let d = try? Data(contentsOf: installMark) else { return .gone("unknown") }
        var stale = false
        do {
            let u = try URL(resolvingBookmarkData: d, options: [.withoutUI, .withoutMounting], relativeTo: nil, bookmarkDataIsStale: &stale)
            let p = u.standardizedFileURL.path
            if p.contains("/.Trash/") { return .gone("is in the Bin") }
            if !FileManager.default.fileExists(atPath: p) { return .gone("no longer exists") }
            return .installed(p)
        } catch {
            return .gone("can't be found (deleted)")
        }
    }

    func log(_ s: String) {
        let line = "\(Date()) app: \(s)\n"
        try? FileManager.default.createDirectory(at: dataDir, withIntermediateDirectories: true)
        let f = dataDir.appendingPathComponent("launcher.log")
        if let h = try? FileHandle(forWritingTo: f) { h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); h.closeFile() }
        else { try? line.write(to: f, atomically: true, encoding: .utf8) }
    }

    // Stop any studio that is running (this version or an older one).
    func stopServer() {
        _ = http("POST", "api/app/quit", "{\"force\": true}")
        for _ in 0..<20 { if pingVersion() == nil { return }; Thread.sleep(forTimeInterval: 0.25) }
        let p = Process(); let out = Pipe()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof"); p.arguments = ["-ti", "tcp:\(port)", "-sTCP:LISTEN"]
        p.standardOutput = out; p.standardError = FileHandle.nullDevice
        try? p.run(); p.waitUntilExit()
        let pids = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        for pid in pids.split(separator: "\n") {
            let q = Process(); let o = Pipe()
            q.executableURL = URL(fileURLWithPath: "/bin/ps"); q.arguments = ["-o", "command=", "-p", String(pid)]
            q.standardOutput = o; try? q.run(); q.waitUntilExit()
            let cmd = String(data: o.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            if cmd.contains(".grit-film-studio") || cmd.contains("GRIT Film Studio"), let n = Int32(pid) { kill(n, SIGKILL) }
        }
    }

    // ---------------------------------------------------------------- the studio lives only while the app does
    var openedFrom = ""
    func heartbeat() {
        // Deleted while open (moved to the Bin): stop everything and quit; the next install starts fresh.
        // Moved somewhere else (e.g. into Applications): carry on and remember the new place.
        if openedFrom.isEmpty { openedFrom = originalURL(Bundle.main.bundleURL).path }
        if !FileManager.default.fileExists(atPath: openedFrom) {
            switch previousCopy() {
            case .installed(let p):
                openedFrom = p
            case .gone(let r):
                log("app \(r) while open: stopping")
                quitting = true
                beat?.invalidate()
                DispatchQueue.global().async { self.stopServer(); DispatchQueue.main.async { NSApp.terminate(nil) } }
                return
            }
        }
        DispatchQueue.global().async { _ = self.http("POST", "api/app/beat", "{}") }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting { return .terminateNow }
        var making = false
        if let d = http("GET", "api/busy", nil), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
            making = (o["making"] as? Bool) ?? false
        }
        if making {
            let a = NSAlert()
            a.messageText = "A video is still being made"
            a.informativeText = "Keep making it in the background? It stops by itself when the video is finished."
            a.addButton(withTitle: "Keep Making It")
            a.addButton(withTitle: "Stop It and Quit")
            a.addButton(withTitle: "Cancel")
            switch a.runModal() {
            case .alertFirstButtonReturn: return .terminateNow        // the studio finishes, then stops (no window → no heartbeat)
            case .alertSecondButtonReturn: _ = http("POST", "api/app/quit", "{\"force\": true}"); return .terminateNow
            default: return .terminateCancel
            }
        }
        _ = http("POST", "api/app/quit", "{\"force\": true}")
        return .terminateNow
    }

    // ---------------------------------------------------------------- from the page: Quit, Remove from this Mac
    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let what = message.body as? String else { return }
        if what == "quit" { NSApp.terminate(nil) }
        if what == "uninstall" { uninstall() }
    }

    func uninstall() {
        let a = NSAlert()
        a.messageText = "Remove GRIT Film Studio from this Mac?"
        a.informativeText = "This deletes everything the studio saved: AI sign-ins, keys in your Keychain, settings, history and its tools. The app goes to the Bin."
        let box = NSButton(checkboxWithTitle: "Also move my finished videos (Movies › GRIT Film Studio) to the Bin", target: nil, action: nil)
        a.accessoryView = box
        a.addButton(withTitle: "Remove")
        a.addButton(withTitle: "Cancel")
        guard a.runModal() == .alertFirstButtonReturn else { return }
        quitting = true
        beat?.invalidate()
        web.loadHTMLString(loadingPage("Removing GRIT Film Studio…"), baseURL: nil)
        clearEverything(alsoVideos: box.state == .on) {
            try? FileManager.default.trashItem(at: self.originalURL(Bundle.main.bundleURL), resultingItemURL: nil)
            NSApp.terminate(nil)
        }
    }

    @discardableResult
    func http(_ method: String, _ path: String, _ body: String?) -> Data? {
        var result: Data? = nil
        let sem = DispatchSemaphore(value: 0)
        var req = URLRequest(url: home.appendingPathComponent(path))
        req.httpMethod = method
        req.timeoutInterval = 3
        if let b = body {
            req.httpBody = b.data(using: .utf8)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.setValue("http://127.0.0.1:\(port)", forHTTPHeaderField: "Origin")
        }
        URLSession.shared.dataTask(with: req) { d, r, _ in
            if (r as? HTTPURLResponse)?.statusCode == 200 { result = d }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 4)
        return result
    }

    // Re-open the window when the Dock icon is clicked after it was closed.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { window.makeKeyAndOrderFront(nil) }
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // ---------------------------------------------------------------- start the studio server
    func startStudio() {
        DispatchQueue.global().async {
            // Start (or replace) the studio unless this exact version is already running.
            // An older version still running is asked to quit by start.sh, so the window never shows an old studio.
            if !self.isCurrent(self.pingVersion()) {
                let script = Bundle.main.path(forResource: "start", ofType: "sh")!
                let p = Process()
                p.executableURL = URL(fileURLWithPath: "/bin/bash")
                p.arguments = [script]
                p.standardOutput = FileHandle.nullDevice
                p.standardError = FileHandle.nullDevice
                try? p.run()
                p.waitUntilExit()
            }
            for _ in 0..<240 {                                     // up to 60 s (the first run may fetch Python)
                if self.isCurrent(self.pingVersion()) { DispatchQueue.main.async { self.open() }; return }
                Thread.sleep(forTimeInterval: 0.25)
            }
            DispatchQueue.main.async {
                self.web.loadHTMLString(self.loadingPage("GRIT Film Studio couldn't start. Quit and open it again. " +
                    "If it keeps happening, the details are in ~/.grit-film-studio/launcher.log"), baseURL: nil)
            }
        }
    }

    func isCurrent(_ v: String?) -> Bool {
        guard let v = v else { return false }
        return appVersion.isEmpty || v == appVersion
    }

    // The running studio's version, or nil when none answers.
    func pingVersion() -> String? {
        var found: String? = nil
        let sem = DispatchSemaphore(value: 0)
        var req = URLRequest(url: home.appendingPathComponent("api/ping"))
        req.timeoutInterval = 1.5
        URLSession.shared.dataTask(with: req) { data, _, _ in
            if let d = data, let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
               (o["app"] as? String) == "grit-film-studio" {
                found = (o["version"] as? String) ?? "?"
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 2)
        return found
    }

    // ---------------------------------------------------------------- first open: offer to move into Applications
    // Returns true when the app is being moved (this copy quits and the moved one opens).
    func offerMoveToApplications() -> Bool {
        let here = originalURL(Bundle.main.bundleURL)
        let apps = URL(fileURLWithPath: "/Applications")
        if here.path.hasPrefix(apps.path + "/") || here.path.hasPrefix(NSHomeDirectory() + "/Applications/") { return false }
        if UserDefaults.standard.bool(forKey: "skipMoveToApplications") { return false }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "Move GRIT Film Studio to your Applications folder?"
        a.informativeText = "It will open from Applications from now on, and updates replace it in one place."
        a.addButton(withTitle: "Move to Applications")
        a.addButton(withTitle: "Not Now")
        a.showsSuppressionButton = true
        a.suppressionButton?.title = "Don't ask again"
        let r = a.runModal()
        if a.suppressionButton?.state == .on { UserDefaults.standard.set(true, forKey: "skipMoveToApplications") }
        if r != .alertFirstButtonReturn { return false }
        let dest = apps.appendingPathComponent(here.lastPathComponent)
        let fm = FileManager.default
        // An update (the copy opened last is still installed) keeps everything; remember that before replacing it.
        var update = false
        if let d = try? Data(contentsOf: installMark) {
            var stale = false
            if let prev = try? URL(resolvingBookmarkData: d, options: [.withoutUI, .withoutMounting], relativeTo: nil, bookmarkDataIsStale: &stale),
               !prev.standardizedFileURL.path.contains("/.Trash/") { update = true }
        }
        do {
            if fm.fileExists(atPath: dest.path) {              // an older copy: to the Bin (recoverable), not deleted
                stopRunningCopies(at: dest)
                try fm.trashItem(at: dest, resultingItemURL: nil)
            }
            do { try fm.moveItem(at: here, to: dest) } catch { try fm.copyItem(at: here, to: dest) }
        } catch {
            let e = NSAlert()
            e.messageText = "Couldn't move it automatically"
            e.informativeText = "Drag GRIT Film Studio into the Applications folder in Finder, then open it from there."
            e.runModal()
            return false
        }
        _ = run("/usr/bin/xattr", ["-dr", "com.apple.quarantine", dest.path])
        if update, let b = try? dest.bookmarkData(options: [], includingResourceValuesForKeys: nil, relativeTo: nil) {
            try? b.write(to: installMark)
        }
        let o = Process()
        o.executableURL = URL(fileURLWithPath: "/bin/sh")
        o.arguments = ["-c", "sleep 1; /usr/bin/open -n \"$0\"", dest.path]
        try? o.run()
        NSApp.terminate(nil)
        return true
    }

    // An app opened from Downloads may run from a hidden read-only copy (App Translocation); find the real one.
    func originalURL(_ url: URL) -> URL {
        guard url.path.contains("/AppTranslocation/") else { return url }
        typealias F = @convention(c) (CFURL, UnsafeMutablePointer<Unmanaged<CFError>?>?) -> Unmanaged<CFURL>?
        if let h = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_LAZY),
           let sym = dlsym(h, "SecTranslocateCreateOriginalPathForURL") {
            let f = unsafeBitCast(sym, to: F.self)
            if let r = f(url as CFURL, nil) { return r.takeRetainedValue() as URL }
        }
        return url
    }

    func stopRunningCopies(at url: URL) {
        for app in NSWorkspace.shared.runningApplications where app.bundleURL?.standardizedFileURL == url.standardizedFileURL {
            app.terminate()
        }
    }

    @discardableResult
    func run(_ path: String, _ args: [String]) -> Int32 {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return -1 }
        p.waitUntilExit()
        return p.terminationStatus
    }

    func open() {
        started = true
        web.load(URLRequest(url: home))
    }

    func loadingPage(_ text: String) -> String {
        return """
        <html><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
        background:#101211;color:#788078;font:500 14px -apple-system,sans-serif;letter-spacing:.02em">\(text)</body></html>
        """
    }

    // ---------------------------------------------------------------- links: the studio stays in the window, the web opens in the browser
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = action.request.url, let host = url.host, url.scheme?.hasPrefix("http") == true,
           host != "127.0.0.1", host != "localhost" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if url.host == "127.0.0.1" || url.host == "localhost" { webView.load(URLRequest(url: url)) }
            else { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    // If the server stops (Quit the studio, or a restart), show a clear message instead of a blank window.
    // If the studio stopped by itself, start it again (at most once every 30 seconds, so it can never loop).
    var lastRestart = Date.distantPast
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard started, !quitting else { return }
        // "Update now" stops the studio on purpose (its script leaves the "updating" mark first): wait, don't restart
        if FileManager.default.fileExists(atPath: dataDir.appendingPathComponent("updating").path) {
            web.loadHTMLString(loadingPage("Updating GRIT Film Studio… it opens again by itself."), baseURL: nil)
            return
        }
        if Date().timeIntervalSince(lastRestart) > 30 {
            lastRestart = Date()
            log("studio not answering: starting it again")
            started = false
            web.loadHTMLString(loadingPage("Starting the studio again…"), baseURL: nil)
            startStudio()
            return
        }
        web.loadHTMLString(loadingPage("The studio isn't running. Quit and open GRIT Film Studio again. " +
            "If it keeps happening, the details are in ~/.grit-film-studio/server.log"), baseURL: nil)
    }

    // ---------------------------------------------------------------- alert() / confirm() / prompt() as Mac dialogs
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = message; a.addButton(withTitle: "OK")
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = message
        a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert(); a.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24)); field.stringValue = defaultText ?? ""
        a.accessoryView = field
        a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    // ---------------------------------------------------------------- <input type="file"> as the Mac's Open panel
    // WebKit shows no file picker on its own: without this, "Choose audio file" does nothing.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.allowedContentTypes = [.audio, .movie]  // the only file the studio asks for is your own audio (or a video's sound)
        panel.directoryURL = FileManager.default.urls(for: .desktopDirectory, in: .userDomainMask).first
        panel.message = "Choose a voiceover, a song or a video"
        panel.prompt = "Use this file"
        panel.beginSheetModal(for: window) { r in completionHandler(r == .OK ? panel.urls : nil) }
    }

    // ---------------------------------------------------------------- menus (Edit is needed for copy and paste in text fields)
    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let app = NSMenu()
        app.addItem(withTitle: "About GRIT Film Studio", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(NSMenuItem.separator())
        app.addItem(withTitle: "Visit grittech.io", action: #selector(visitSite), keyEquivalent: "")
        app.addItem(NSMenuItem.separator())
        app.addItem(withTitle: "Hide GRIT Film Studio", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let others = app.addItem(withTitle: "Hide Others", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        others.keyEquivalentModifierMask = [.command, .option]
        app.addItem(withTitle: "Show All", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        app.addItem(NSMenuItem.separator())
        app.addItem(withTitle: "Quit GRIT Film Studio", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = app

        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(NSMenuItem.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let viewItem = NSMenuItem(); main.addItem(viewItem)
        let view = NSMenu(title: "View")
        view.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r")
        let fs = view.addItem(withTitle: "Enter Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        fs.keyEquivalentModifierMask = [.command, .control]
        viewItem.submenu = view

        let winItem = NSMenuItem(); main.addItem(winItem)
        let win = NSMenu(title: "Window")
        win.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        win.addItem(withTitle: "Show Studio", action: #selector(showWindow), keyEquivalent: "1")
        winItem.submenu = win
        NSApp.windowsMenu = win
        NSApp.mainMenu = main
    }

    @objc func reload() { if started { _ = web.load(URLRequest(url: home)) } else { startStudio() } }
    @objc func showWindow() { window.makeKeyAndOrderFront(nil) }
    @objc func visitSite() { NSWorkspace.shared.open(URL(string: "https://grittech.io/")!) }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
