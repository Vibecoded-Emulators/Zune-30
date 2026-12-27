// SPDX-License-Identifier: GPL-2.0-only
import AppKit
import Combine
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation {
    let emulator = Emulator()
    let library = Library()
    let stations = StationList()
    let screen = ScreenView(frame: NSRect(origin: .zero, size: ScreenView.size))
    private(set) var zuneWindow: NSWindow!
    private(set) var libraryWindow: NSWindow!
    private var watching: Set<AnyCancellable> = []
    private var restarting = false
    private var footer: NSHostingView<ProgressBanner>!
    private var isFooterShown = false

    // MARK: Life cycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = makeMenu()
        makeWindows()

        screen.onButton = { [emulator] in emulator.set($0, down: $1) }
        screen.onPress = { [emulator] in emulator.press($0) }
        screen.onDrop = { [weak self] in self?.add($0) }
        emulator.onFrame = { [screen] in screen.show($0) }
        emulator.onState = { [weak self] in self?.zuneChanged($0) }
        library.objectWillChange.receive(on: RunLoop.main)
            .sink { [weak self] in self?.updateFooter() }
            .store(in: &watching)
        library.$problem.receive(on: RunLoop.main).sink { [weak self] problem in
            guard let self, let problem, !self.libraryWindow.isVisible else { return }
            self.library.problem = nil
            self.alert("Some Items Were Not Added", problem)
        }.store(in: &watching)

        stations.onChange = { [emulator] in emulator.radio.use($0) }
        emulator.start()
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if !hasVisibleWindows { showZune(nil) }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if library.isBusy && library.isReady {
            let alert = NSAlert()
            alert.messageText = "Files are still being added"
            alert.informativeText = "If you quit now, the remaining files are not added."
            alert.addButton(withTitle: "Keep Adding")
            alert.addButton(withTitle: "Quit")
            if alert.runModal() == .alertFirstButtonReturn { return .terminateCancel }
        }
        return .terminateNow
    }

    func applicationWillTerminate(_ notification: Notification) {
        library.finish(within: 8)
        emulator.stop()
    }

    /// Music opened with the app, or dropped on its Dock icon.
    func application(_ application: NSApplication, open urls: [URL]) {
        guard !library.isReady else { return add(urls) }
        library.$isReady.first { $0 }.receive(on: RunLoop.main).sink { [weak self] _ in self?.add(urls) }
            .store(in: &watching)
    }

    private func zuneChanged(_ state: Emulator.State) {
        switch state {
        case .starting:
            screen.show(notice: "starting", isBusy: true)
            library.zuneStarted { [weak self] in
                self?.emulator.markRunning()
                if UserDefaults.standard.bool(forKey: "wifi") { self?.library.setWifi(true) }
            }
        case .running:
            screen.show(notice: nil)
        case .off:
            library.reset()
            screen.show(nil)
            if restarting {
                restarting = false
                emulator.start()
            } else {
                screen.show(notice: "off")
            }
        case .failed(let reason):
            library.reset()
            screen.show(nil)
            screen.show(notice: "the Zune could not start")
            alert("The Zune Could Not Start", reason)
        }
    }

    private func alert(_ title: String, _ text: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        if zuneWindow.isVisible {
            alert.beginSheetModal(for: zuneWindow)
        } else {
            alert.runModal()
        }
    }

    private func add(_ urls: [URL]) {
        if library.isReady {
            library.add(urls)
        } else {
            alert("The Zune Is Still Starting", "Try again in a moment.")
        }
    }

    // MARK: Windows

    private func makeWindows() {
        zuneWindow = NSWindow(contentRect: screen.frame, styleMask: [.titled, .closable, .miniaturizable],
                              backing: .buffered, defer: false)
        zuneWindow.title = "Zune"
        zuneWindow.appearance = NSAppearance(named: .darkAqua)
        zuneWindow.backgroundColor = .black
        zuneWindow.titlebarAppearsTransparent = true     // so it is black as well
        let content = NSView(frame: screen.frame)
        content.addSubview(screen)
        footer = NSHostingView(rootView: ProgressBanner(library: library, isZune: true))
        footer.sizingOptions = []
        footer.isHidden = true
        content.addSubview(footer)
        zuneWindow.contentView = content
        zuneWindow.isReleasedWhenClosed = false
        zuneWindow.delegate = self
        zuneWindow.initialFirstResponder = screen
        applySize()
        if !zuneWindow.setFrameUsingName("Zune") { zuneWindow.center() }
        applySize()
        zuneWindow.setFrameAutosaveName("Zune")
        zuneWindow.makeKeyAndOrderFront(nil)

        let view = LibraryView(library: library, stations: stations, chooseFiles: { [weak self] in self?.addMusic(nil) })
        libraryWindow = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 560),
                                 styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                                 backing: .buffered, defer: false)
        libraryWindow.title = "Zune Media"
        libraryWindow.contentViewController = NSHostingController(rootView: view)
        libraryWindow.setContentSize(NSSize(width: 900, height: 560))
        libraryWindow.isReleasedWhenClosed = false
        libraryWindow.toolbarStyle = .unified
        if !libraryWindow.setFrameUsingName("Library") { libraryWindow.center() }
        libraryWindow.setFrameAutosaveName("Library")
    }

    func windowDidResignKey(_ notification: Notification) { screen.releaseAll() }

    private var scale: CGFloat {
        let saved = UserDefaults.standard.double(forKey: "scale")
        return saved > 0 ? saved : 1
    }

    private func applySize() {
        let top = zuneWindow.frame.maxY, size = ScreenView.size
        let (width, height) = screen.isTurned ? (size.height, size.width) : (size.width, size.height)
        zuneWindow.setContentSize(NSSize(width: width * scale, height: height * scale))
        screen.frame = NSRect(x: 0, y: 0, width: width * scale, height: height * scale)
        footer.frame = NSRect(x: 0, y: isFooterShown ? 0 : -ProgressBanner.height,
                              width: width * scale, height: ProgressBanner.height)
        zuneWindow.setFrameTopLeftPoint(NSPoint(x: zuneWindow.frame.minX, y: top))
    }

    /// The footer slides over the foot of the screen; the window stays as it is.
    private func updateFooter() {
        let show = ProgressBanner.isNeeded(library)
        guard show != isFooterShown else { return }
        isFooterShown = show
        if show { footer.isHidden = false }
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.25
            context.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            footer.animator().setFrameOrigin(NSPoint(x: 0, y: show ? 0 : -ProgressBanner.height))
        } completionHandler: { [weak self] in
            guard let self, !self.isFooterShown else { return }
            self.footer.isHidden = true
        }
    }

    // MARK: Commands

    @objc func showZune(_ sender: Any?) { zuneWindow.makeKeyAndOrderFront(nil) }
    @objc func showLibrary(_ sender: Any?) { libraryWindow.makeKeyAndOrderFront(nil) }

    @objc func addMusic(_ sender: Any?) {
        let panel = NSOpenPanel()
        panel.message = "Choose music, photos, videos or folders to add to the Zune."
        panel.prompt = "Add"
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.allowedContentTypes = [.audio, .image, .movie, .folder]
        panel.begin { [weak self] in if $0 == .OK { self?.add(panel.urls) } }
    }

    @objc func pressButton(_ sender: NSMenuItem) {
        if let name = sender.representedObject as? String, let button = ZuneButton(rawValue: name) {
            emulator.press(button)
        }
    }

    @objc func toggleWifi(_ sender: Any?) {
        let on = !UserDefaults.standard.bool(forKey: "wifi")
        UserDefaults.standard.set(on, forKey: "wifi")
        library.setWifi(on)
    }

    @objc func sleepZune(_ sender: Any?) { emulator.press(.play, for: 4) }

    @objc func restartZune(_ sender: Any?) {
        library.finish(within: 8)
        if case .running = emulator.state {} else if case .starting = emulator.state {} else {
            return emulator.start()
        }
        restarting = true
        library.reset()
        emulator.stop()
    }

    @objc func setSize(_ sender: NSMenuItem) {
        UserDefaults.standard.set(Double(sender.tag) / 100, forKey: "scale")
        applySize()
    }

    @objc func turnScreen(_ sender: Any?) {
        screen.releaseAll()
        screen.isTurned.toggle()
        applySize()
    }

    @objc func showKeys(_ sender: Any?) {
        alert("Zune Controls", """
            Arrow keys or scrolling – move; Up and Down change the volume while playing
            Return or a click – select
            Delete or Esc – back
            Space – play or pause; hold for sleep

            Videos and photos play sideways, as on a real Zune. Choose View > Turn Screen \
            to see them upright; the arrow keys turn too.
            """)
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(addMusic):
            return library.isReady
        case #selector(pressButton), #selector(sleepZune):
            return emulator.state == .running
        case #selector(toggleWifi):
            let on = UserDefaults.standard.bool(forKey: "wifi")
            item.state = on ? .on : .off
            item.title = on && library.wifi == "connecting" ? "Wi-Fi (Connecting…)"
                : on && library.wifi == "online" ? "Wi-Fi (Online)" : "Wi-Fi"
            return library.isReady
        case #selector(turnScreen):
            item.state = screen.isTurned ? .on : .off
            return true
        case #selector(setSize):
            item.state = CGFloat(item.tag) / 100 == scale ? .on : .off
            return true
        default:
            return true
        }
    }

    private func makeMenu() -> NSMenu {
        let bar = NSMenu()
        func menu(_ title: String, _ items: [NSMenuItem]) {
            let holder = NSMenuItem(), menu = NSMenu(title: title)
            items.forEach(menu.addItem)
            holder.submenu = menu
            bar.addItem(holder)
            if title == "Window" { NSApp.windowsMenu = menu }
            if title == "Help" { NSApp.helpMenu = menu }
        }
        func item(_ title: String, _ action: Selector?, _ key: String = "",
                  _ modifiers: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
            item.keyEquivalentModifierMask = modifiers
            return item
        }
        func button(_ title: String, _ button: ZuneButton) -> NSMenuItem {
            let item = item(title, #selector(pressButton))
            item.representedObject = button.rawValue
            return item
        }
        func size(_ title: String, _ percent: Int, _ key: String) -> NSMenuItem {
            let item = item(title, #selector(setSize), key)
            item.tag = percent
            return item
        }
        menu("Zune", [
            item("About Zune", #selector(NSApplication.orderFrontStandardAboutPanel(_:))), .separator(),
            item("Hide Zune", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))), .separator(),
            item("Quit Zune", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("File", [
            item("Add to Zune…", #selector(addMusic), "o"), .separator(),
            item("Close Window", #selector(NSWindow.performClose(_:)), "w"),
        ])
        menu("Edit", [
            item("Cut", #selector(NSText.cut(_:)), "x"), item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        menu("Controls", [
            button("Play/Pause", .play), button("Select", .select), button("Back", .back), .separator(),
            button("Up", .up), button("Down", .down), button("Left", .left), button("Right", .right), .separator(),
            item("Wi-Fi", #selector(toggleWifi)), .separator(),
            item("Sleep", #selector(sleepZune)), item("Restart Zune", #selector(restartZune)),
        ])
        menu("View", [size("Small", 50, "1"), size("Normal", 100, "2"), size("Large", 200, "3"), .separator(),
                      item("Turn Screen", #selector(turnScreen), "r")])
        menu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"), .separator(),
            item("Zune", #selector(showZune), "0"), item("Zune Media", #selector(showLibrary), "l"), .separator(),
            item("Bring All to Front", #selector(NSApplication.arrangeInFront(_:))),
        ])
        menu("Help", [item("Zune Controls", #selector(showKeys))])
        return bar
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared, delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.regular)
    app.run()
}
