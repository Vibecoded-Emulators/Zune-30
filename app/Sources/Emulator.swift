// SPDX-License-Identifier: GPL-2.0-only
import AppKit

/// Where things are.  The app uses the emulator, firmware, disk and tools of
/// the project folder it was built from.
enum Paths {
    static let root: URL = {
        let saved = Bundle.main.object(forInfoDictionaryKey: "ZuneRoot") as? String
        return URL(fileURLWithPath: saved ?? ".")
    }()
    static let emulator = root.appendingPathComponent("qemu/src/build/qemu-system-arm")
    static let firmware = root.appendingPathComponent("firmware/v3.3/nk.bin")
    static let musicTool = root.appendingPathComponent("tools/zunemusic.py")
    static let helpers = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers")
    static let diskTool = root.appendingPathComponent("tools/mkdisk.py")
    static let disk = root.appendingPathComponent("disk/zune30.raw")
    /// Sockets, private to this user.
    static let run = URL(fileURLWithPath: NSTemporaryDirectory())
        .appendingPathComponent("zune-\(getpid())")
    static let screenSocket = run.appendingPathComponent("screen")
    static let controlSocket = run.appendingPathComponent("control")
    static let musicSocket = run.appendingPathComponent("music")
    static let radioSocket = run.appendingPathComponent("radio")
}

/// The Zune's buttons, by the emulator's key names.
enum ZuneButton: String {
    case up, down, left, right, select = "ret", back = "backspace", play = "spc"
}

func connectUnixSocket(_ url: URL) -> Int32? {
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    var address = sockaddr_un()
    address.sun_family = sa_family_t(AF_UNIX)
    let path = Array(url.path.utf8)
    guard fd >= 0, path.count < MemoryLayout.size(ofValue: address.sun_path) else { return nil }
    withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: path) }
    let size = socklen_t(MemoryLayout<sockaddr_un>.size)
    let result = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, size) }
    }
    var on: Int32 = 1
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size))
    if result != 0 {
        close(fd)
        return nil
    }
    return fd
}

@discardableResult
func sendAll(_ fd: Int32, _ bytes: [UInt8]) -> Bool {
    var sent = 0
    while sent < bytes.count {
        let n = bytes.withUnsafeBytes { write(fd, $0.baseAddress! + sent, bytes.count - sent) }
        if n < 0 && errno == EINTR { continue }
        if n <= 0 { return false }
        sent += n
    }
    return true
}

/// Runs the emulator as a hidden helper process and passes on its screen.
final class Emulator {
    enum State: Equatable {
        case off, starting, running
        case failed(String)
    }

    private(set) var state = State.off { didSet { if state != oldValue { onState?(state) } } }
    var onState: ((State) -> Void)?
    var onFrame: ((CGImage) -> Void)?

    private let battery = Battery()
    /// The charger is out so that the Zune can sleep.
    private var isUnplugged = false
    private var playHeld: DispatchWorkItem?
    let radio = Radio()
    private var process: Process?
    private var errors = Pipe()
    private var control: Int32 = -1
    private let controlQueue = DispatchQueue(label: "zune.control")
    private var stopping = false
    private var again = false
    private var retries = 0

    // MARK: Starting and stopping

    func start() {
        guard process == nil else { return }
        let files = FileManager.default
        for url in [Paths.emulator, Paths.firmware, Paths.musicTool]
        where !files.fileExists(atPath: url.path) {
            state = .failed("\(url.lastPathComponent) is missing from \(url.deletingLastPathComponent().path).")
            return
        }
        if let owner = Emulator.diskOwner() {
            state = .failed("Another Zune emulator (process \(owner)) is using this Zune’s disk. Quit it, then try again.")
            return
        }
        // Sockets left by an app that did not quit normally
        for old in (try? files.contentsOfDirectory(atPath: NSTemporaryDirectory())) ?? []
        where old.hasPrefix("zune-") {
            if let pid = Int32(old.dropFirst(5)), kill(pid, 0) != 0, errno == ESRCH {
                try? files.removeItem(atPath: NSTemporaryDirectory() + old)
            }
        }
        do {
            try files.createDirectory(at: Paths.run, withIntermediateDirectories: true,
                                      attributes: [.posixPermissions: 0o700])
            if !files.fileExists(atPath: Paths.disk.path) {
                try files.createDirectory(at: Paths.disk.deletingLastPathComponent(),
                                          withIntermediateDirectories: true)
                let make = Process()
                make.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                make.arguments = ["-I", Paths.diskTool.path, Paths.disk.path, "30"]
                try make.run()
                make.waitUntilExit()
            }
        } catch {
            state = .failed(error.localizedDescription)
            return
        }
        for socket in [Paths.screenSocket, Paths.controlSocket, Paths.musicSocket, Paths.radioSocket] {
            try? files.removeItem(at: socket)
        }

        func option(_ url: URL) -> String { url.path.replacingOccurrences(of: ",", with: ",,") }
        let emulator = Process()
        emulator.executableURL = Paths.emulator
        emulator.arguments = [
            "-M", "zune30,audiodev=snd",
            "-global", "driver=imx31.owire,property=battery,value=\(battery.state.percent)",
            "-global", "driver=imx31.owire,property=charger,value=\(battery.state.charger ? "on" : "off")",
            "-audiodev", "coreaudio,id=snd",
            // The radio's stations come from the internet, through this app
            "-chardev", "socket,id=radio,path=\(option(Paths.radioSocket)),server=on,wait=off",
            "-global", "si470x.chardev=radio",
            // With an output of its own: key clicks would hold up a shared one.
            // It may lag, so it keeps more in reserve (186 ms).
            "-audiodev", "coreaudio,id=fm,out.buffer-count=16",
            "-global", "si470x.audiodev=fm",
            "-kernel", Paths.firmware.path,
            "-drive", "file=\(option(Paths.disk)),if=ide,format=raw",
            "-nic", "user,model=ks7010",
            "-display", "none", "-serial", "null", "-monitor", "none",
            // A steady, quick rate: every frame of a 30 frames/s video
            "-vnc", "unix:\(option(Paths.screenSocket)),refresh-interval=8",
            "-qmp", "unix:\(option(Paths.controlSocket)),server=on,wait=off",
            "-gdb", "unix:\(option(Paths.musicSocket)),server=on,wait=off",
        ]
        errors = Pipe()
        emulator.standardInput = FileHandle.nullDevice
        emulator.standardOutput = FileHandle.nullDevice
        emulator.standardError = errors
        let output = errors
        emulator.terminationHandler = { [weak self] done in
            let text = String(decoding: output.fileHandleForReading.availableData, as: UTF8.self)
            DispatchQueue.main.async { self?.ended(status: done.terminationStatus, message: text) }
        }
        stopping = false
        isUnplugged = false
        state = .starting
        do {
            try emulator.run()
        } catch {
            state = .failed(error.localizedDescription)
            return
        }
        process = emulator
        UserDefaults.standard.set(Int(emulator.processIdentifier), forKey: "helper")
        Thread.detachNewThread { [weak self] in self?.readScreen(of: emulator) }
        // Once in a while the Zune gets stuck as it starts; then start again.
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self, self.process === emulator, self.state == .starting, self.retries < 2 else { return }
            self.retries += 1
            self.again = true
            emulator.terminate()
        }
        controlQueue.async { [weak self] in self?.openControl(of: emulator) }
        radio.connect(to: Paths.radioSocket) { emulator.isRunning }
    }

    /// Ask the emulator to quit, and wait: it writes out the Zune's disk.
    func stop() {
        guard let emulator = process else { return }
        stopping = true
        command("{\"execute\":\"quit\"}")
        controlQueue.sync {}
        let end = Date().addingTimeInterval(4)
        while emulator.isRunning && Date() < end { usleep(20_000) }
        if emulator.isRunning { emulator.terminate() }
        // Not waitUntilExit: it runs the main loop meanwhile.
        while emulator.isRunning { usleep(20_000) }
        try? FileManager.default.removeItem(at: Paths.run)
    }

    func markRunning() {
        if state == .starting { state = .running }
        retries = 0
    }

    private func ended(status: Int32, message: String) {
        process = nil
        UserDefaults.standard.removeObject(forKey: "helper")
        controlQueue.async { [self] in
            if control >= 0 { close(control) }
            control = -1
        }
        if again && !stopping {
            again = false
            state = .off
            return start()
        }
        again = false
        let last = message.split(separator: "\n").last.map(String.init) ?? "The emulator stopped (\(status))."
        state = stopping ? .off : .failed(last)
    }

    /// The process that has the disk open, if any.  A helper left over from
    /// a crash of this app is ended.
    private static func diskOwner() -> Int32? {
        func holder() -> Int32? {
            let lsof = Process(), out = Pipe()
            lsof.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
            lsof.arguments = ["-t", "--", Paths.disk.path]
            lsof.standardOutput = out
            lsof.standardError = FileHandle.nullDevice
            guard (try? lsof.run()) != nil else { return nil }
            let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            return text.split(separator: "\n").first.flatMap { Int32($0) }
        }
        guard let owner = holder() else { return nil }
        if Int(owner) == UserDefaults.standard.integer(forKey: "helper"), parent(of: owner) == 1 {
            kill(owner, SIGTERM)
            for _ in 0..<50 where kill(owner, 0) == 0 { usleep(100_000) }
            return holder()
        }
        return owner
    }

    private static func parent(of pid: Int32) -> Int32? {
        var info = proc_bsdinfo()
        let size = Int32(MemoryLayout<proc_bsdinfo>.size)
        return proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, size) == size ? Int32(info.pbi_ppid) : nil
    }

    // MARK: Buttons

    private func openControl(of emulator: Process) {
        while emulator.isRunning {
            if let fd = connectUnixSocket(Paths.controlSocket) {
                control = fd
                sendAll(fd, Array("{\"execute\":\"qmp_capabilities\"}\n".utf8))
                DispatchQueue.main.async { [weak self] in self?.followBattery() }
                Thread.detachNewThread {     // replies are not needed
                    var buffer = [UInt8](repeating: 0, count: 4096)
                    while read(fd, &buffer, buffer.count) > 0 {}
                }
                return
            }
            usleep(50_000)
        }
    }

    private func command(_ json: String) {
        controlQueue.async { [self] in
            if control >= 0 { sendAll(control, Array((json + "\n").utf8)) }
        }
    }

    /// The Zune's battery is this Mac's.
    private func followBattery() {
        battery.onChange = { [weak self] _ in self?.sendBattery() }
        sendBattery()
    }

    private func sendBattery() {
        let state = battery.state
        for (property, value) in [("battery", "\(state.percent)"), ("charger", "\(state.charger && !isUnplugged)")] {
            command("{\"execute\":\"qom-set\",\"arguments\":{\"path\":\"/machine/battery\",\"property\":\"\(property)\",\"value\":\(value)}}")
        }
    }

    /// Holding play puts the Zune to sleep, but not while it is charging:
    /// take the charger out then, until the next button.
    private func unplugForSleep(_ button: ZuneButton, down: Bool) {
        playHeld?.cancel()
        playHeld = nil
        if down && isUnplugged {
            isUnplugged = false
            sendBattery()
        }
        guard button == .play, down else { return }
        let held = DispatchWorkItem { [weak self] in
            self?.isUnplugged = true
            self?.sendBattery()
        }
        playHeld = held
        DispatchQueue.main.asyncAfter(deadline: .now() + 1, execute: held)
    }

    func set(_ button: ZuneButton, down: Bool) {
        unplugForSleep(button, down: down)
        command("""
            {"execute":"input-send-event","arguments":{"events":[{"type":"key","data":\
            {"down":\(down),"key":{"type":"qcode","data":"\(button.rawValue)"}}}]}}
            """)
    }

    func press(_ button: ZuneButton, for seconds: Double = 0.1) {
        set(button, down: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { self.set(button, down: false) }
    }

    // MARK: Screen (a small VNC client on a private socket)

    private func readScreen(of emulator: Process) {
        var fd: Int32?
        while fd == nil && emulator.isRunning {
            fd = connectUnixSocket(Paths.screenSocket)
            if fd == nil { usleep(50_000) }
        }
        guard let fd else { return }
        defer { close(fd) }

        func receive(_ count: Int) -> [UInt8]? {
            var bytes = [UInt8](repeating: 0, count: count)
            var got = 0
            while got < count {
                let n = bytes.withUnsafeMutableBytes { read(fd, $0.baseAddress! + got, count - got) }
                if n < 0 && errno == EINTR { continue }
                if n <= 0 { return nil }
                got += n
            }
            return bytes
        }
        func number(_ b: [UInt8], _ at: Int, _ size: Int) -> Int {
            b[at..<at + size].reduce(0) { $0 << 8 | Int($1) }
        }

        guard receive(12) != nil else { return }
        sendAll(fd, Array("RFB 003.008\n".utf8))
        guard let types = receive(1), receive(Int(types[0])) != nil else { return }
        sendAll(fd, [1])                                       // no authentication
        guard receive(4) != nil else { return }
        sendAll(fd, [1])
        guard let hello = receive(24), receive(number(hello, 20, 4)) != nil else { return }
        var width = number(hello, 0, 2), height = number(hello, 2, 2)
        // 32 bits, little endian, blue first; raw rectangles and resizing
        sendAll(fd, [0, 0, 0, 0, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0])
        sendAll(fd, [2, 0, 0, 2, 0, 0, 0, 0, 0xFF, 0xFF, 0xFF, 0x21])
        var pixels = [UInt8](repeating: 0, count: width * height * 4)

        func request(incremental: Bool) {
            sendAll(fd, [3, incremental ? 1 : 0, 0, 0, 0, 0, UInt8(width >> 8), UInt8(width & 255),
                         UInt8(height >> 8), UInt8(height & 255)])
        }
        request(incremental: false)
        while let kind = receive(1) {
            switch kind[0] {
            case 0:
                guard let head = receive(3) else { return }
                var resized = false
                for _ in 0..<number(head, 1, 2) {
                    guard let r = receive(12) else { return }
                    let x = number(r, 0, 2), y = number(r, 2, 2)
                    let w = number(r, 4, 2), h = number(r, 6, 2)
                    if number(r, 8, 4) == 0xFFFF_FF21 {
                        (width, height, resized) = (w, h, true)
                        pixels = [UInt8](repeating: 0, count: w * h * 4)
                        continue
                    }
                    guard let data = receive(w * h * 4) else { return }
                    guard x + w <= width, y + h <= height else { continue }
                    for row in 0..<h {
                        let to = ((y + row) * width + x) * 4
                        pixels.replaceSubrange(to..<to + w * 4, with: data[row * w * 4..<(row + 1) * w * 4])
                    }
                }
                if let image = picture(pixels, width, height) {
                    DispatchQueue.main.async { [weak self] in self?.onFrame?(image) }
                }
                request(incremental: !resized)
            case 1:
                guard let head = receive(5), receive(number(head, 3, 2) * 6) != nil else { return }
            case 2:
                break
            case 3:
                guard let head = receive(7), receive(number(head, 3, 4)) != nil else { return }
            default:
                return
            }
        }
    }

    private func picture(_ pixels: [UInt8], _ width: Int, _ height: Int) -> CGImage? {
        guard width > 0, height > 0, let data = CGDataProvider(data: Data(pixels) as CFData) else { return nil }
        let format = CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipFirst.rawValue
            | CGBitmapInfo.byteOrder32Little.rawValue)
        return CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                       bytesPerRow: width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: format, provider: data, decode: nil, shouldInterpolate: false,
                       intent: .defaultIntent)
    }
}
