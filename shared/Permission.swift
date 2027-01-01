// The Accessibility permission for the two helper apps (peek, jump).
//
// With --agent, as install.py starts them: ask once, wait until you have switched it on, wait again if you switch it off, and stay when cmux
// quits. Without it, for a program that has the permission already and starts the helper itself: no permission means exit 3.
import Cocoa

let agentMode = CommandLine.arguments.contains("--agent")

enum Permission {
    private static var waiting: Timer?

    /// Runs `then` once the permission is there.
    static func whenGranted(log: @escaping (String) -> Void, then: @escaping () -> Void) {
        if AXIsProcessTrusted() { then(); return }
        guard agentMode else { log("no Accessibility permission for the program that started me; exiting"); exit(3) }
        let build = (try? FileManager.default.attributesOfItem(atPath: Bundle.main.executablePath ?? ""))?[.modificationDate] as? Date
        let stamp = String(build?.timeIntervalSince1970 ?? 0)
        if UserDefaults.standard.string(forKey: "asked") != stamp {  // once for each build: a new build has to be allowed again
            UserDefaults.standard.set(stamp, forKey: "asked")
            AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
        }
        log("waiting for the Accessibility permission (System Settings, Privacy & Security, Accessibility)")
        waiting = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { t in
            guard AXIsProcessTrusted() else { return }
            t.invalidate()
            log("the Accessibility permission is there")
            then()
        }
    }

    /// One copy at a time. With --agent the second one waits for the first to quit; otherwise it leaves.
    static func onlyCopy(_ name: String) {
        let fd = open(NSTemporaryDirectory() + name, O_CREAT | O_RDWR, 0o600)
        if fd < 0 || flock(fd, LOCK_EX | (agentMode ? 0 : LOCK_NB)) != 0 { exit(0) }
    }
}
