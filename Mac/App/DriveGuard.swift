import AppKit
import SwiftUI
import WidgetKit

@MainActor final class Lab: ObservableObject {
    static let shared = Lab()
    enum Phase: String {
        case off = "Off", starting = "Opening", on = "On", checking = "Checking"
        case stopping = "Saving", busy = "In use", failed = "Needs review"
    }
    @Published var phase: Phase = .off
    @Published var detail = "Start a private, writable APFS test volume."
    @Published var generation = ""
    private var process: Process?
    private var input: FileHandle?
    private var saved = false
    var active: Bool { [.on, .checking, .busy, .stopping].contains(phase) }
    var working: Bool { [.starting, .checking, .stopping].contains(phase) }
    var canQuit: Bool { process == nil }

    func set(_ enabled: Bool) throws {
        guard !working else { throw CocoaError(.fileWriteFileExists) }
        if enabled == active { return }
        if !enabled {
            try send("OFF")
            phase = .stopping
            detail = "Closing the volume and verifying the saved copy…"
            return
        }
        guard process == nil, !LabMount.mounted, let resources = Bundle.main.resourceURL else {
            throw CocoaError(.fileWriteFileExists)
        }
        let task = Process(), commands = Pipe(), output = Pipe()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        task.currentDirectoryURL = resources
        task.arguments = ["-I","-B","-u","-c",
            "import runpy,sys,os;sys.path.insert(0,os.getcwd());runpy.run_module('worker',run_name='__main__')"]
        task.standardInput = commands
        task.standardOutput = output
        task.standardError = FileHandle.nullDevice
        try task.run()
        process = task
        input = commands.fileHandleForWriting
        phase = .starting
        detail = "Validating the previous session and opening a new copy…"
        saved = false
        Task {
            do {
                for try await line in output.fileHandleForReading.bytes.lines { receive(line) }
            } catch { try? input?.close() }
            while task.isRunning { try? await Task.sleep(for: .milliseconds(80)) }
            input = nil
            process = nil
            if saved && task.terminationStatus == 0 {
                phase = .off
                detail = "Session saved. The next start opens a separate copy."
            } else {
                phase = .failed
                detail = "Stopped without a verified save. Copies are retained. Check the session folder before retrying."
            }
            reload()
        }
    }
    func reload() { ControlCenter.shared.reloadControls(ofKind: LabMount.kind) }
    func receive(_ line: String) {
        let words = line.split(separator: " ")
        switch words.first {
        case "READY" where words.count == 3:
            phase = .on
            generation = "Session " + words[1]
            detail = words[2] == "0" ? "Test volume online. Earlier copies are preserved." : "Recovered \(words[2]) pending blocks on a new copy."
        case "BUSY":
            phase = .busy
            detail = "Close files on the lab volume and switch it off again. Ejection was not forced."
        case "VERIFIED":
            phase = .on
            detail = "Recovery passed. Two missing blocks restored, zero duplicate writes."
        case "SAVED": saved = true
        default: break
        }
        reload()
    }
    func send(_ command: String) throws {
        guard let input, process?.isRunning == true else { throw CocoaError(.fileWriteUnknown) }
        try input.write(contentsOf: Data((command + "\n").utf8))
    }
    func check() {
        guard phase == .on else { return }
        do {
            try send("CHECK")
            phase = .checking
            detail = "Testing a three-block write on generated data…"
        } catch { detail = "Could not start the recovery test." }
    }
}

struct Panel: View {
    @ObservedObject var lab: Lab
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                Image(systemName: "externaldrive").font(.title2).foregroundStyle(.tint)
                    .frame(width: 38, height: 38).background(.tint.opacity(0.13), in: RoundedRectangle(cornerRadius: 11))
                VStack(alignment: .leading, spacing: 3) {
                    Text("DriveGuard Lab").font(.headline)
                    Text(lab.generation.isEmpty ? "APFS  ·  128 MiB" : lab.generation + "  ·  APFS")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Toggle("Lab volume", isOn: Binding(get: { lab.active }, set: { value in
                    do { try lab.set(value) }
                    catch { lab.detail = "Could not switch the lab. Check for another mounted session." }
                })).toggleStyle(.switch).labelsHidden().disabled(lab.working)
            }
            Divider()
            HStack(spacing: 7) {
                if lab.working { ProgressView().controlSize(.small) }
                else { Circle().fill(lab.phase == .on ? Color.green : lab.phase == .off ? .secondary : .orange).frame(width: 8, height: 8) }
                Text(lab.phase.rawValue).fontWeight(.semibold)
            }
            Text(lab.detail).fixedSize(horizontal: false, vertical: true)
            Button("Test write recovery",systemImage:"arrow.triangle.2.circlepath") { lab.check() }
                .buttonStyle(.bordered).disabled(lab.phase != .on)
            Label("Test volume only. Keep the startup SSD connected.", systemImage: "exclamationmark.triangle")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Divider()
            HStack {
                Button("Session folder") {
                    let root = FileManager.default.homeDirectoryForCurrentUser
                        .appendingPathComponent("Library/Application Support/DriveGuard-Lab-05")
                    NSWorkspace.shared.open(root)
                }.disabled(lab.generation.isEmpty && lab.phase != .failed)
                Spacer()
                Button("Quit") { NSApp.terminate(nil) }.disabled(!lab.canQuit)
                    .help("Switch off the test volume before quitting.")
            }
        }.padding(17).frame(width: 326)
    }
}

@main
struct DriveGuardApp: App {
    @StateObject private var lab = Lab.shared
    var body: some Scene {
        MenuBarExtra {
            Panel(lab: lab)
        } label: {
            Image(systemName: lab.active ? "externaldrive.fill" : "externaldrive")
                .accessibilityLabel("DriveGuard Lab, " + lab.phase.rawValue)
        }.menuBarExtraStyle(.window)
    }
}
