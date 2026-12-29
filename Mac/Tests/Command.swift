// macOS test harness. Run only via make mac-check with a fresh isolated HOME.
import AppIntents
import Foundation

@main struct CommandCheck {
    @MainActor static func waitFor(_ phase: Lab.Phase) async throws {
        let deadline = Date().addingTimeInterval(240)
        while Lab.shared.phase != phase {
            if Lab.shared.phase == .failed || Date() > deadline {
                throw CocoaError(.fileReadUnknown)
            }
            try await Task.sleep(for: .milliseconds(200))
        }
        print("PASS",phase.rawValue,Lab.shared.detail)
        fflush(stdout)
    }
    @MainActor static func main() async {
        do { try await run() } catch { print("FAIL",error, Lab.shared.phase, Lab.shared.detail); exit(1) }
    }
    @MainActor static func run() async throws {
        guard let home = ProcessInfo.processInfo.environment["HOME"],
              home.hasSuffix("/DGCommandHome"), !LabMount.mounted else { throw CocoaError(.fileWriteUnknown) }
        let change = ChangeLab()
        change.value = true
        _ = try await change.perform()
        try await waitFor(.on)
        guard LabMount.mounted else { throw CocoaError(.fileReadNoSuchFile) }
        Lab.shared.check()
        try await waitFor(.on)
        guard Lab.shared.detail.contains("Recovery passed") else { throw CocoaError(.fileWriteUnknown) }
        change.value = false
        _ = try await change.perform()
        try await waitFor(.off)
        guard !LabMount.mounted else { throw CocoaError(.fileWriteUnknown) }
        print("PASS host intent and mount state agree after switch-off")
    }
}
