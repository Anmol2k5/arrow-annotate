import AppKit
import CoreGraphics
import Darwin
import Foundation
import UniformTypeIdentifiers

private enum AnnotateError: LocalizedError {
    case badImage, noInstruction

    var errorDescription: String? {
        switch self {
        case .badImage: return "Arrow could not read or render this image."
        case .noInstruction: return "Type a short instruction first."
        }
    }
}

private final class Canvas: NSView {
    var screenshot: NSBitmapImageRep? {
        didSet { strokes = []; drawing = false; needsDisplay = true }
    }
    private var strokes = [[CGPoint]]()
    private let ink = NSColor(srgbRed: 1, green: 0.29, blue: 0.20, alpha: 1)
    private var drawing = false

    override var isFlipped: Bool { false }
    private var imageBounds: CGRect {
        guard let pic = screenshot, bounds.width > 0, bounds.height > 0 else { return .zero }
        let w = CGFloat(pic.pixelsWide)
        let h = CGFloat(pic.pixelsHigh)
        let ratio = min(bounds.width / w, bounds.height / h)
        let size = CGSize(width: w * ratio, height: h * ratio)
        return CGRect(x: (bounds.width - size.width) / 2, y: (bounds.height - size.height) / 2,
                      width: size.width, height: size.height)
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.windowBackgroundColor.setFill()
        NSBezierPath(rect: dirtyRect).fill()
        let frame = imageBounds
        guard let pic = screenshot, !frame.isEmpty else {
            let text = "Capture a region or open an image" as NSString
            let attrs: [NSAttributedString.Key: Any] = [.foregroundColor: NSColor.secondaryLabelColor,
                                                         .font: NSFont.systemFont(ofSize: 15)]
            let size = text.size(withAttributes: attrs)
            text.draw(at: CGPoint(x: bounds.midX - size.width / 2, y: bounds.midY - size.height / 2),
                      withAttributes: attrs)
            return
        }
        render(pic, in: frame)
    }

    private func render(_ pic: NSBitmapImageRep, in frame: CGRect) {
        pic.draw(in: frame)
        let pen = max(2, min(frame.width, frame.height) * 0.008)
        NSGraphicsContext.saveGraphicsState()
        NSBezierPath(rect: frame).addClip()
        defer { NSGraphicsContext.restoreGraphicsState() }
        ink.setStroke()
        ink.setFill()
        func project(_ p: CGPoint) -> CGPoint {
            CGPoint(x: frame.minX + p.x * frame.width, y: frame.minY + p.y * frame.height)
        }
        for stroke in strokes {
            guard let first = stroke.first else { continue }
            let start = project(first)
            if stroke.count == 1 {
                NSBezierPath(ovalIn: CGRect(x: start.x - pen / 2, y: start.y - pen / 2,
                                            width: pen, height: pen)).fill()
                continue
            }
            let path = NSBezierPath()
            path.lineWidth = pen
            path.lineCapStyle = .round
            path.lineJoinStyle = .round
            path.move(to: start)
            for p in stroke.dropFirst() { path.line(to: project(p)) }
            path.stroke()
        }
    }

    private func normalized(_ event: NSEvent, clamp: Bool = false) -> CGPoint? {
        let pos = convert(event.locationInWindow, from: nil)
        let rect = imageBounds
        guard !rect.isEmpty, clamp || rect.contains(pos) else { return nil }
        return CGPoint(x: min(1, max(0, (pos.x - rect.minX) / rect.width)),
                       y: min(1, max(0, (pos.y - rect.minY) / rect.height)))
    }

    override func mouseDown(with event: NSEvent) {
        if let point = normalized(event) { beginMark(point) }
    }

    override func mouseDragged(with event: NSEvent) {
        if let point = normalized(event, clamp: true) { extendMark(point) }
    }

    override func mouseUp(with event: NSEvent) { endMark() }

    func beginMark(_ normalizedPoint: CGPoint) {
        strokes.append([normalizedPoint])
        drawing = true
        needsDisplay = true
    }

    func extendMark(_ normalizedPoint: CGPoint) {
        guard drawing, !strokes.isEmpty else { return }
        strokes[strokes.count - 1].append(normalizedPoint)
        needsDisplay = true
    }

    func endMark() { drawing = false }

    func loadImage(_ url: URL) throws {
        let data = try Data(contentsOf: url)
        guard let rep = NSBitmapImageRep(data: data), rep.pixelsWide > 0, rep.pixelsHigh > 0 else {
            throw AnnotateError.badImage
        }
        screenshot = rep
    }

    func undoStroke() {
        _ = strokes.popLast()
        needsDisplay = true
    }

    func png() throws -> Data {
        guard let pic = screenshot,
              let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pic.pixelsWide,
                                         pixelsHigh: pic.pixelsHigh, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                         bytesPerRow: 0, bitsPerPixel: 0),
              let context = NSGraphicsContext(bitmapImageRep: rep) else { throw AnnotateError.badImage }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        render(pic, in: CGRect(x: 0, y: 0, width: CGFloat(pic.pixelsWide), height: CGFloat(pic.pixelsHigh)))
        NSGraphicsContext.restoreGraphicsState()
        guard let encoded = rep.representation(using: .png, properties: [:]) else { throw AnnotateError.badImage }
        return encoded
    }
}

private final class App: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private let canvas = Canvas()
    private let instruction = NSTextView()
    private let status = NSTextField(labelWithString: "Captures start only when you select Capture Region.")
    private var captureTask: Process?
    private var lastSaved: (png: Data, prompt: String)?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let content = NSView()
        let toolbar = NSStackView(views: [
            button("Capture Region", #selector(capture), key: "r"),
            button("Open Image…", #selector(openImage), key: "o"),
            button("Undo Mark", #selector(undo)),
            button("Save & Copy", #selector(save), key: "s")
        ])
        toolbar.orientation = .horizontal
        toolbar.spacing = 8
        let savedActions = NSStackView(views: [
            button("Open Saved Captures", #selector(openSaved)),
            button("Copy Saved Image", #selector(copyImage)),
            button("Copy Saved Prompt", #selector(copyPrompt))
        ])
        savedActions.orientation = .horizontal
        savedActions.spacing = 8
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        scroll.documentView = instruction
        instruction.isRichText = false
        instruction.font = .systemFont(ofSize: 14)
        instruction.isHorizontallyResizable = false
        instruction.isVerticallyResizable = true
        instruction.minSize = .zero
        instruction.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
        instruction.autoresizingMask = [.width]
        instruction.textContainer?.widthTracksTextView = true
        instruction.textContainerInset = CGSize(width: 8, height: 8)
        let vertical = NSStackView(views: [toolbar, canvas, NSTextField(labelWithString: "Instruction"), scroll, savedActions, status])
        vertical.orientation = .vertical
        vertical.alignment = .leading
        vertical.spacing = 9
        content.addSubview(vertical)
        vertical.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            vertical.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 16),
            vertical.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -16),
            vertical.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            vertical.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
            canvas.widthAnchor.constraint(equalTo: vertical.widthAnchor),
            canvas.heightAnchor.constraint(greaterThanOrEqualToConstant: 180),
            scroll.widthAnchor.constraint(equalTo: vertical.widthAnchor),
            scroll.heightAnchor.constraint(equalToConstant: 86),
            status.widthAnchor.constraint(equalTo: vertical.widthAnchor)
        ])
        status.lineBreakMode = .byTruncatingTail
        window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 920, height: 630),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Arrow Annotate"
        window.contentMinSize = CGSize(width: 610, height: 440)
        window.contentView = content
        window.center()
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        let applicationMenu = NSMenu()
        applicationMenu.addItem(withTitle: "Quit Arrow Annotate", action: #selector(NSApplication.terminate(_:)),
                                keyEquivalent: "q")
        appItem.submenu = applicationMenu
        let editItem = NSMenuItem()
        menu.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        editItem.submenu = edit
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApplication.shared.mainMenu = menu
        window.makeKeyAndOrderFront(nil)
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    private func button(_ title: String, _ action: Selector, key: String = "") -> NSButton {
        let control = NSButton(title: title, target: self, action: action)
        control.keyEquivalent = key
        if !key.isEmpty { control.keyEquivalentModifierMask = [.command] }
        return control
    }

    @objc private func openImage() {
        let dialog = NSOpenPanel()
        dialog.allowedContentTypes = [.png, .jpeg, .tiff]
        guard dialog.runModal() == .OK, let url = dialog.url else { return }
        do { try loadImage(url) } catch { status.stringValue = error.localizedDescription }
    }

    private func loadImage(_ url: URL) throws {
        try canvas.loadImage(url)
        status.stringValue = "Draw on the image, then type an instruction."
    }

    @objc private func capture() {
        guard captureTask == nil else { return }
        if !CGPreflightScreenCaptureAccess() {
            _ = CGRequestScreenCaptureAccess()
            if !CGPreflightScreenCaptureAccess() {
                let alert = NSAlert()
                alert.messageText = "Screen Recording permission"
                alert.informativeText = "Allow Arrow Annotate under System Settings → Privacy & Security → Screen Recording, then reopen the app and retry. You can also annotate a saved screenshot with Open Image."
                alert.runModal()
                return
            }
        }
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent("ArrowAnnotate-\(UUID().uuidString)", isDirectory: true)
        let output = temp.appendingPathComponent("capture.png")
        do { try FileManager.default.createDirectory(at: temp, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700]) }
        catch { status.stringValue = error.localizedDescription; return }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        process.arguments = ["-i", "-s", "-x", "-t", "png", output.path]
        captureTask = process
        process.terminationHandler = { [weak self] task in
            let success = task.terminationStatus == 0
            DispatchQueue.main.async {
                defer { try? FileManager.default.removeItem(at: temp) }
                guard let self else { return }
                self.captureTask = nil
                self.window.makeKeyAndOrderFront(nil)
                NSApplication.shared.activate(ignoringOtherApps: true)
                if !success || !FileManager.default.fileExists(atPath: output.path) {
                    self.status.stringValue = "No screenshot captured. Try again or open a saved image."
                    return
                }
                do { try self.loadImage(output) } catch { self.status.stringValue = error.localizedDescription }
            }
        }
        window.orderOut(nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(180)) { [weak self] in
            guard let self else { return }
            do { try process.run() } catch {
                self.captureTask = nil
                self.window.makeKeyAndOrderFront(nil)
                try? FileManager.default.removeItem(at: temp)
                self.status.stringValue = error.localizedDescription
            }
        }
    }

    @objc private func undo() { canvas.undoStroke() }

    private func capturesRoot() throws -> URL {
        let home = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                appropriateFor: nil, create: true)
        return home.appendingPathComponent("ArrowAnnotateNative", isDirectory: true)
    }

    @objc private func openSaved() {
        do {
            let root = try capturesRoot()
            guard FileManager.default.fileExists(atPath: root.path) else {
                status.stringValue = "No saved captures yet. Use Save & Copy first."
                return
            }
            guard NSWorkspace.shared.open(root) else {
                status.stringValue = "Could not open the saved captures folder."
                return
            }
            status.stringValue = "Opened saved captures in Finder."
        } catch { status.stringValue = error.localizedDescription }
    }

    @objc private func copyImage() {
        guard let saved = lastSaved else {
            status.stringValue = "Use Save & Copy first to make an image available."
            return
        }
        let clipboard = NSPasteboard.general
        clipboard.clearContents()
        status.stringValue = clipboard.setData(saved.png, forType: .png)
            ? "Copied the most recently saved image." : "Could not copy the saved image."
    }

    @objc private func copyPrompt() {
        guard let saved = lastSaved else {
            status.stringValue = "Use Save & Copy first to make a prompt available."
            return
        }
        let clipboard = NSPasteboard.general
        clipboard.clearContents()
        status.stringValue = clipboard.setString(saved.prompt, forType: .string)
            ? "Copied the most recently saved prompt." : "Could not copy the saved prompt."
    }

    @objc private func save() {
        do {
            let text = try CaptureBundle.validatedInstruction(instruction.string)
            let bytes = try canvas.png()
            let (folder, prompt) = try CaptureBundle.write(png: bytes, instruction: text, root: capturesRoot())
            lastSaved = (png: bytes, prompt: prompt)

            let item = NSPasteboardItem()
            guard item.setData(bytes, forType: .png), item.setString(prompt, forType: .string) else {
                status.stringValue = "Capture saved, but not copied. Open: \(folder.path)"
                return
            }
            let clipboard = NSPasteboard.general
            clipboard.clearContents()
            guard clipboard.writeObjects([item]) else {
                status.stringValue = "Capture saved, but not copied. Open: \(folder.path)"
                return
            }
            status.stringValue = "Saved image and prompt, and copied both to the clipboard."
        } catch { status.stringValue = error.localizedDescription }
    }
}

private enum CaptureBundle {
    static func validatedInstruction(_ instruction: String) throws -> String {
        let text = instruction.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { throw AnnotateError.noInstruction }
        return text
    }

    static func write(png: Data, instruction: String, root: URL) throws -> (folder: URL, prompt: String) {
        let text = try validatedInstruction(instruction)
        let fm = FileManager.default
        try fm.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let id = UUID().uuidString
        let folder = root.appendingPathComponent(id, isDirectory: true)
        let pending = root.appendingPathComponent(".pending-\(id)", isDirectory: true)
        let filename = "annotated.png"
        let prompt = "# Arrow Annotate\n\nImage: \(folder.appendingPathComponent(filename).path)\n\n## Instruction\n\(text)\n"
        try fm.createDirectory(at: pending, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? fm.removeItem(at: pending) }
        try png.write(to: pending.appendingPathComponent(filename), options: .atomic)
        try Data(prompt.utf8).write(to: pending.appendingPathComponent("prompt.md"), options: .atomic)
        try fm.moveItem(at: pending, to: folder)
        return (folder, prompt)
    }
}

private struct SmokeFailure: LocalizedError {
    let detail: String
    var errorDescription: String? { detail }

    static func require(_ condition: Bool, _ detail: String) throws {
        if !condition { throw Self(detail: detail) }
    }
}

@MainActor
private func runSmokeTest() throws {
    let fm = FileManager.default
    let workspace = fm.temporaryDirectory.appendingPathComponent("Arrow Smoke \(UUID().uuidString)", isDirectory: true)
    try fm.createDirectory(at: workspace, withIntermediateDirectories: false,
                           attributes: [.posixPermissions: 0o700])
    defer { try? fm.removeItem(at: workspace) }

    let width = 96, height = 64
    guard let fixture = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                         isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0,
                                         bitsPerPixel: 0) else { throw AnnotateError.badImage }
    for y in 0..<height {
        for x in 0..<width { fixture.setColor(.black, atX: x, y: y) }
    }
    guard let fixturePNG = fixture.representation(using: .png, properties: [:]) else { throw AnnotateError.badImage }
    let input = workspace.appendingPathComponent("fixture.png")
    try fixturePNG.write(to: input, options: .atomic)
    // Use the same view methods as the interactive editor, without giving the app a window.
    let canvas = Canvas(frame: CGRect(x: 0, y: 0, width: 360, height: 260))
    try canvas.loadImage(input)
    canvas.beginMark(CGPoint(x: 0.2, y: 0.5))
    canvas.extendMark(CGPoint(x: 0.8, y: 0.5))
    canvas.endMark()
    let png = try canvas.png()

    func hasMark(_ bitmap: NSBitmapImageRep) -> Bool {
        (30...34).contains { row in
            guard let c = bitmap.colorAt(x: 48, y: row)?.usingColorSpace(.deviceRGB) else { return false }
            return c.redComponent > 0.55 && c.redComponent > c.greenComponent * 1.4
        }
    }
    guard let annotated = NSBitmapImageRep(data: png) else { throw AnnotateError.badImage }
    try SmokeFailure.require(annotated.pixelsWide == width && annotated.pixelsHigh == height, "export changed pixel dimensions")
    try SmokeFailure.require(hasMark(annotated), "annotated export does not contain ink")
    canvas.undoStroke()
    guard let clean = NSBitmapImageRep(data: try canvas.png()) else { throw AnnotateError.badImage }
    try SmokeFailure.require(!hasMark(clean), "undo did not clear the last stroke")

    let line = "Explain the marked region — कोई नेटवर्क नहीं.\nKeep the original dimensions."
    let captures = workspace.appendingPathComponent("captures", isDirectory: true)
    let saved = try CaptureBundle.write(png: png, instruction: " \n" + line + "\n ", root: captures)
    let pngPath = saved.folder.appendingPathComponent("annotated.png")
    let promptPath = saved.folder.appendingPathComponent("prompt.md")
    let diskPNG = try Data(contentsOf: pngPath)
    let diskPrompt = try String(contentsOf: promptPath, encoding: .utf8)
    try SmokeFailure.require(diskPNG == png, "saved image bytes differ from export")
    try SmokeFailure.require(diskPrompt == saved.prompt && diskPrompt.contains(pngPath.path)
                             && diskPrompt.hasSuffix(line + "\n"), "saved prompt lost path, text, or encoding")
    let captureNames = try fm.contentsOfDirectory(atPath: captures.path)
    try SmokeFailure.require(captureNames == [saved.folder.lastPathComponent], "capture was not committed cleanly")
    print("PASS: Arrow Annotate macOS import, markup, PNG export and capture bundle")
}

if CommandLine.arguments.dropFirst().contains("--smoke-test") {
    do { try MainActor.assumeIsolated { try runSmokeTest() } } catch {
        FileHandle.standardError.write(Data("FAIL: Arrow Annotate macOS smoke: \(error.localizedDescription)\n".utf8))
        exit(1)
    }
} else {
    let app = NSApplication.shared
    let delegate = App()
    app.delegate = delegate
    app.setActivationPolicy(.regular)
    app.run()
    // NSApplication holds its delegate weakly; keep it alive across the event loop.
    withExtendedLifetime(delegate) {}
}
