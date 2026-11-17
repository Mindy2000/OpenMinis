import Foundation

enum PersonalFeatureDefaults {
    static let unavailableNativeTools: Set<String> = [
        "apple-alarm", "apple-clipboard", "apple-healthkit", "apple-homekit",
        "apple-location", "apple-nfc", "apple-photos", "apple-weather",
        "minis-scheduled"
    ]

    static func apply(to defaults: UserDefaults = .standard) {
        let revision = "personal.feature-selection.1"
        guard !defaults.bool(forKey: revision) else { return }
        defaults.set(true, forKey: "memory.global.enabled")
        defaults.set(true, forKey: "agent.tools.agents.enabled")
        defaults.set(false, forKey: "locationTrackingEnabled")
        defaults.set(false, forKey: "backgroundSpeakEnabled")
        defaults.set(false, forKey: "liveActivityEnabled")
        defaults.set(1, forKey: "offloadPermission.personal-scope.commands")
        defaults.set(1, forKey: "offloadPermission.personal-scope.browser")
        defaults.set(0, forKey: "offloadPermission.personal-scope.memory")
        defaults.set(true, forKey: revision)
    }
}
