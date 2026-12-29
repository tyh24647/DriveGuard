import AppIntents
import SwiftUI
import WidgetKit

struct LabValue: ControlValueProvider {
    var previewValue: Bool { false }
    func currentValue() async throws -> Bool { LabMount.mounted }
}

@main
struct LabControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: LabMount.kind, provider: LabValue()) { on in
            ControlWidgetToggle("DriveGuard Lab", isOn: on, action: ChangeLab()) { value in
                Label(value ? "On" : "Off", systemImage: value ? "externaldrive.fill.badge.checkmark" : "externaldrive")
            }
        }
        .displayName("DriveGuard Lab")
        .description("Mount or save the test volume. Does not protect the startup disk.")
    }
}
