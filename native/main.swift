// GRIT Film Studio: the native Mac window.
// A small AppKit app around Apple's own WebKit. It starts the studio (a local Python server) through start.sh,
// waits until it answers, then shows it in a real Mac window with a Dock icon, menus and Cmd+Q.
// Closing the window or quitting leaves the studio server running, so videos keep being made in the background.
import Cocoa
import WebKit
import Darwin

let port = ProcessInfo.processInfo.environment["FILM_STUDIO_PORT"] ?? "8795"
let home = URL(string: "http://127.0.0.1:\(port)/")!
let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var started = false

    func applicationDidFinishLaunching(_ note: Notification) {
        if offerMoveToApplications() { return }
        buildMenu()
        let config = WKWebViewConfiguration()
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
        startStudio()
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
        run("/usr/bin/xattr", ["-dr", "com.apple.quarantine", dest.path])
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

    func run(_ path: String, _ args: [String]) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        try? p.run()
        p.waitUntilExit()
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
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard started else { return }
        web.loadHTMLString(loadingPage("The studio isn't running. Quit and open GRIT Film Studio again."), baseURL: nil)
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
