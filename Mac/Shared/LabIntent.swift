import AppIntents
import Foundation
import WidgetKit

enum LabMount {
    static let kind = "DriveGuardLabToggle"
    // Read mount metadata only. Do not scan volumes or require a shared preference container.
    static var mounted: Bool {
        var entries: UnsafeMutablePointer<statfs>?
        let count = getmntinfo_r_np(&entries, MNT_NOWAIT)
        guard count > 0, let entries else { return false }
        defer { free(entries) }
        for i in 0..<Int(count) where entries[i].f_owner == getuid() {
            var name = entries[i].f_mntonname
            let path = withUnsafeBytes(of: &name) {
                String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self)
            }
            if path.hasSuffix("/volume") && path.contains("/Library/Application Support/DriveGuard-Lab-05/generation-") {
                return true
            }
        }
        return false
    }
}

struct ChangeLab: SetValueIntent {
    static let title: LocalizedStringResource = "Switch DriveGuard Lab"
    static let description = IntentDescription("Mount or save the test volume. The startup disk stays unprotected.")
    static var supportedModes: IntentModes { .foreground(.immediate) }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresLocalDeviceAuthentication }
    @Parameter(title: "Lab volume") var value: Bool

    @MainActor func perform() async throws -> some IntentResult {
        #if CONTROL_WIDGET
        guard value == LabMount.mounted else { throw CocoaError(.featureUnsupported) }
        #else
        try Lab.shared.set(value)
        #endif
        return .result()
    }
}
