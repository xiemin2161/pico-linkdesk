import Foundation

// Compile against a temporary Assistant.swift copy with @main removed and queued exposed.
@main struct ConnectionFeedbackTest {
    static func main() {
        let model = Model()
        precondition(model.connectionOperation.isEmpty)
        model.queued = ("connect",nil,nil)
        precondition(model.connectionOperation == "connect", "queued interaction must show immediately")
        model.queued = nil
        model.busy = "connect"
        precondition(model.connectionOperation == "connect", "spinner must stay visible while connecting")
        model.busy = ""
        precondition(model.connectionOperation.isEmpty, "spinner must clear after completion or failure")
    }
}
