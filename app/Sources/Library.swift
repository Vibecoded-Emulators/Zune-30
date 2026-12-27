// SPDX-License-Identifier: GPL-2.0-only
import AppKit

struct Song: Identifiable, Hashable, Decodable {
    let id: Int
    let title, artist, album, genre, path: String
    let seconds, track, album_id: Int
    var entry: String { String(id) }

    var albumID: Int { album_id }
    var artistName: String { artist.isEmpty ? "Unknown Artist" : artist }
    var time: String { String(format: "%d:%02d", seconds / 60, seconds % 60) }
    var trackText: String { track > 0 ? String(track) : "" }
}

struct Album: Identifiable {
    let id: Int
    let title, artist: String
    let songs: [Song]
}

struct Photo: Identifiable, Hashable, Decodable {
    let id: Int
    let title, folder, date: String
    var entry: String { "p\(id)" }
}

struct Video: Identifiable, Hashable, Decodable {
    let id: Int
    let title: String
    let seconds: Int
    var entry: String { "v\(id)" }
    var time: String {
        seconds >= 3600 ? String(format: "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
            : String(format: "%d:%02d", seconds / 60, seconds % 60)
    }
}

struct Playlist: Identifiable, Hashable, Decodable {
    let id: Int
    var title: String
    var songs: [Int]
    var entry: String { "l\(id)" }
}

/// What is on the Zune, read and changed through tools/zunemusic.py.
@MainActor
final class Library: ObservableObject {
    @Published private(set) var songs: [Song] = []
    @Published private(set) var photos: [Photo] = []
    @Published private(set) var videos: [Video] = []
    @Published private(set) var playlists: [Playlist] = []
    /// Pictures of albums ("12"), photos ("p12") and videos ("v12").
    @Published private(set) var covers: [String: NSImage] = [:]
    @Published private(set) var free: Int64 = 0
    @Published private(set) var total: Int64 = 0
    @Published private(set) var isReady = false
    /// The first list has arrived.
    @Published private(set) var isLoaded = false
    /// What is going on, for the status line; nil when idle.
    @Published private(set) var activity: String?
    @Published private(set) var progress: Double?
    /// "3 of 4", while several files are added
    @Published private(set) var position: String?
    /// How the last job went, shown for a while.
    @Published private(set) var message: String?
    @Published var problem: String?
    /// "off", "connecting" or "online".
    @Published private(set) var wifi = "off"

    private struct Event: Decodable {
        let event: String
        var done, total, added, exists, failed: Int?
        var part: Double?
        var free: Int64?
        var name, reason, jpeg, entry, state: String?
        var songs: [Song]?
        var photos: [Photo]?
        var videos: [Video]?
        var playlists: [Playlist]?
        var id: Int?

        private enum Key: String, CodingKey {
            case event, done, total, added, exists, failed, free, part
            case name, reason, jpeg, entry, state, songs, photos, videos, playlists, id
        }
        var capacity: Int64?
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Key.self)
            event = try c.decode(String.self, forKey: .event)
            done = try c.decodeIfPresent(Int.self, forKey: .done)
            capacity = try c.decodeIfPresent(Int64.self, forKey: .total)
            total = capacity.map { Int($0) }
            part = try c.decodeIfPresent(Double.self, forKey: .part)
            entry = try c.decodeIfPresent(String.self, forKey: .entry)
            photos = try c.decodeIfPresent([Photo].self, forKey: .photos)
            videos = try c.decodeIfPresent([Video].self, forKey: .videos)
            added = try c.decodeIfPresent(Int.self, forKey: .added)
            exists = try c.decodeIfPresent(Int.self, forKey: .exists)
            failed = try c.decodeIfPresent(Int.self, forKey: .failed)
            playlists = try c.decodeIfPresent([Playlist].self, forKey: .playlists)
            id = try c.decodeIfPresent(Int.self, forKey: .id)
            free = try c.decodeIfPresent(Int64.self, forKey: .free)
            name = try c.decodeIfPresent(String.self, forKey: .name)
            reason = try c.decodeIfPresent(String.self, forKey: .reason)
            state = try c.decodeIfPresent(String.self, forKey: .state)
            jpeg = try c.decodeIfPresent(String.self, forKey: .jpeg)
            songs = try c.decodeIfPresent([Song].self, forKey: .songs)
        }
    }

    private struct Job {
        let arguments: [String]
        let activity: String?
        let onEvent: (Event) -> Void
        let onEnd: () -> Void
        let canCancel: Bool
    }

    private var jobs: [Job] = []
    private var running: Process?
    private var generation = 0
    var isBusy: Bool { running != nil && activity != nil }
    var isEmpty: Bool { songs.isEmpty && photos.isEmpty && videos.isEmpty }
    /// Adding can be stopped, between files or within a video.
    @Published private(set) var canCancel = false

    var albums: [Album] {
        Dictionary(grouping: songs.filter { $0.albumID != 0 }, by: \.albumID).map { id, songs in
            let sorted = songs.sorted { ($0.track, $0.title) < ($1.track, $1.title) }
            let artists = Set(songs.map(\.artistName))
            return Album(id: id, title: sorted[0].album,
                         artist: artists.count == 1 ? sorted[0].artistName : "Various Artists", songs: sorted)
        }
        .sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
    }

    // MARK: Following the Zune

    func zuneStarted(ready: @escaping () -> Void) {
        reset()
        run(["wait"], activity: "Starting the Zune…") { [weak self] event in
            guard event.event == "ready" else { return }
            self?.isReady = true
            ready()
        } onEnd: { [weak self] in
            if self?.isReady == true { self?.reload() }
        }
    }

    func reset() {
        generation += 1
        jobs = []
        running?.terminate()
        running = nil
        (isReady, songs, photos, videos, playlists, covers) = (false, [], [], [], [], [:])
        wifi = "off"
        (activity, progress, message, canCancel, isLoaded) = (nil, nil, nil, false, false)
    }

    // MARK: Playlists

    /// Make a playlist; then is given its number.
    func makePlaylist(_ title: String, songs: [Int], then: @escaping (Int) -> Void = { _ in }) {
        guard isReady else { return }
        run(["playlist", "new", title] + songs.map(String.init), activity: nil) { event in
            if event.event == "playlist", let id = event.id { then(id) }
        } onEnd: { [weak self] in
            self?.reload()
        }
    }

    /// Change a playlist's title or songs.  Shown at once, then saved.
    func save(_ playlist: Playlist) {
        guard isReady, let index = playlists.firstIndex(where: { $0.id == playlist.id }),
              playlists[index] != playlist else { return }
        playlists[index] = playlist
        run(["playlist", "set", playlist.entry, playlist.title] + playlist.songs.map(String.init), activity: nil) { event in
            if event.event == "error" { self.reload() }
        }
    }

    func add(_ songs: [Int], to id: Int) {
        guard var playlist = playlists.first(where: { $0.id == id }) else { return }
        let new = songs.filter { !playlist.songs.contains($0) }
        guard !new.isEmpty else { return show("Already in “\(playlist.title)”") }
        playlist.songs += new
        save(playlist)
        show("Added \(new.count) \(new.count == 1 ? "song" : "songs") to “\(playlist.title)”")
    }

    // MARK: Wi-Fi

    func setWifi(_ on: Bool) {
        guard isReady else { return }
        run(["wifi", on ? "on" : "off"], activity: nil) { _ in
        } onEnd: { [weak self] in
            self?.wifi = on ? "connecting" : "off"
            if on { self?.followWifi(tries: 15) }
        }
    }

    /// Joining takes about 15 seconds.
    private func followWifi(tries: Int) {
        let mine = generation
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
            guard let self, self.generation == mine, self.wifi == "connecting" else { return }
            guard tries > 0 else { return self.wifi = "off" }
            self.run(["wifi", "status"], activity: nil) { event in
                if event.state == "online", self.wifi == "connecting" { self.wifi = "online" }
            } onEnd: {
                self.followWifi(tries: tries - 1)
            }
        }
    }

    // MARK: Jobs

    func reload() {
        run(["list"], activity: nil) { [weak self] event in
            guard let self, let songs = event.songs else { return }
            self.songs = songs.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
            self.photos = (event.photos ?? []).sorted {
                ($0.date, $0.title) < ($1.date, $1.title)
            }
            self.videos = (event.videos ?? []).sorted {
                $0.title.localizedStandardCompare($1.title) == .orderedAscending
            }
            self.playlists = (event.playlists ?? []).sorted {
                $0.title.localizedStandardCompare($1.title) == .orderedAscending
            }
            self.isLoaded = true
            self.free = event.free ?? 0
            self.total = event.capacity ?? 0
        } onEnd: { [weak self] in
            self?.loadCovers()
        }
    }

    private func loadCovers() {
        let albums = Set(songs.map(\.albumID)).subtracting([0]).sorted().map(String.init)
        let missing = (albums + videos.map(\.entry) + photos.map(\.entry)).filter { covers[$0] == nil }
        for part in stride(from: 0, to: missing.count, by: 24).map({ missing.dropFirst($0).prefix(24) }) {
            run(["art"] + part, activity: nil) { [weak self] event in
                if let id = event.entry, let text = event.jpeg, let data = Data(base64Encoded: text),
                   let image = NSImage(data: data) {
                    self?.covers[id] = image
                }
            }
        }
    }

    func add(_ urls: [URL]) {
        guard isReady else {
            problem = "The Zune is still starting. Try again in a moment."
            return
        }
        guard !urls.isEmpty else { return }
        var failures: [String] = []
        run(["add"] + urls.map(\.path), activity: "Adding…", canCancel: true) { [weak self] event in
            guard let self else { return }
            switch event.event {
            case "progress":
                let done = event.done ?? 0, total = max(event.total ?? 1, 1)
                activity = ((event.name ?? "") as NSString).deletingPathExtension
                position = total == 1 ? nil : "\(done + 1) of \(total)"
                progress = (Double(done) + (event.part ?? 0)) / Double(total)
            case "failed":
                failures.append("\(event.name ?? "A file"): \(event.reason ?? "it could not be added")")
            case "done":
                let added = event.added ?? 0, exists = event.exists ?? 0
                var parts: [String] = []
                if added > 0 { parts.append("Added \(added) \(added == 1 ? "item" : "items")") }
                if exists > 0 { parts.append("\(exists) already on the Zune") }
                show(parts.isEmpty ? nil : parts.joined(separator: ", "))
            default:
                break
            }
        } onEnd: { [weak self] in
            if failures.count > 8 {
                failures = Array(failures.prefix(8)) + ["…and \(failures.count - 8) more"]
            }
            if !failures.isEmpty { self?.problem = failures.joined(separator: "\n") }
            // An album may have got its cover only now.
            self?.covers = self?.covers.filter { Int($0.key) == nil } ?? [:]
            self?.reload()
        }
    }

    /// Entries: "12" is a song, "p12" a photo, "v12" a video.
    func remove(_ entries: Set<String>) {
        guard isReady, !entries.isEmpty else { return }
        var removed = 0
        // In parts, so the command line stays short and the Zune responsive.
        let parts = stride(from: 0, to: entries.count, by: 50).map { Array(entries.sorted().dropFirst($0).prefix(50)) }
        for (index, part) in parts.enumerated() {
            run(["remove"] + part, activity: "Deleting…") { [weak self] event in
                guard event.event == "removed", let entry = event.entry else { return }
                removed += 1
                self?.songs.removeAll { $0.entry == entry }
                self?.photos.removeAll { $0.entry == entry }
                self?.videos.removeAll { $0.entry == entry }
                self?.playlists.removeAll { $0.entry == entry }
                if Int(entry) == nil { self?.covers[entry] = nil }     // the number may be used again
            } onEnd: { [weak self] in
                guard index == parts.count - 1 else { return }
                self?.show("Deleted \(removed) \(removed == 1 ? "item" : "items")")
                self?.reload()
            }
        }
    }

    func cancel() {
        if canCancel { running?.terminate() }
    }

    private func show(_ text: String?) {
        message = text
        guard text != nil else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in
            if self?.message == text { self?.message = nil }
        }
    }

    private func run(_ arguments: [String], activity: String?, canCancel: Bool = false,
                     onEvent: @escaping (Event) -> Void, onEnd: @escaping () -> Void = {}) {
        jobs.append(Job(arguments: arguments, activity: activity, onEvent: onEvent, onEnd: onEnd,
                        canCancel: canCancel))
        next()
    }

    private func next() {
        guard running == nil, !jobs.isEmpty else { return }
        let job = jobs.removeFirst(), mine = generation
        activity = job.activity
        canCancel = job.canCancel
        position = nil
        progress = nil
        let tool = Process(), output = Pipe()
        tool.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        tool.arguments = ["-I", Paths.musicTool.path, "--json"] + job.arguments
        tool.environment = ProcessInfo.processInfo.environment.merging(
            ["ZUNE_SOCKET": Paths.musicSocket.path, "ZUNE_HELPERS": Paths.helpers.path,
             "PYTHONDONTWRITEBYTECODE": "1"]) { $1 }
        tool.standardInput = FileHandle.nullDevice
        tool.standardOutput = output
        tool.standardError = FileHandle.nullDevice
        do {
            try tool.run()
        } catch {
            problem = error.localizedDescription
            activity = nil
            return next()
        }
        running = tool
        let file = output.fileHandleForReading
        Thread.detachNewThread {
            var buffer = Data()
            while true {
                let data = file.availableData
                if data.isEmpty { break }
                buffer.append(data)
                while let end = buffer.firstIndex(of: 10) {
                    let line = Data(buffer[buffer.startIndex..<end])
                    buffer = Data(buffer[(end + 1)...])
                    DispatchQueue.main.async { [weak self] in
                        guard let self, self.generation == mine,
                              let event = try? JSONDecoder().decode(Event.self, from: line) else { return }
                        if event.event == "error" { self.problem = event.reason }
                        job.onEvent(event)
                    }
                }
            }
            tool.waitUntilExit()
            DispatchQueue.main.async { [weak self] in
                guard let self, self.generation == mine else { return }
                self.running = nil
                self.activity = nil
                self.canCancel = false
                self.progress = nil
                job.onEnd()
                self.next()
            }
        }
    }

    /// Before quitting: have the tool stop where it safely can, and wait for
    /// that, for at most this long.
    func finish(within seconds: Double) {
        jobs = []
        guard let tool = running, tool.isRunning else { return }
        tool.terminate()
        let end = Date().addingTimeInterval(seconds)
        while tool.isRunning && Date() < end { usleep(20_000) }
        if tool.isRunning { kill(tool.processIdentifier, SIGKILL) }
    }
}
