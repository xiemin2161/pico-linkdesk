import Foundation

// Compile with a temporary Assistant.swift copy without @main and with
// polling, readingInfo and installingUpdate exposed, alongside the normal wireless Swift sources.
@main struct UpdateGateTest {
    static func main() {
        let model = Model()
        model.polling = true
        model.readingInfo = true
        precondition(model.updateBlockReason() == nil, "background reads must not block updates")
        model.fileBusy = true
        precondition(model.updateBlockReason() != nil, "file work must block updates")
        model.fileBusy = false
        model.busy = "auto-on"
        precondition(model.updateBlockReason(ignoreCurrentUpdate:true) != nil, "handoff must still block interactive work")
        model.busy = ""
        precondition(model.updateBlockReason() == nil, "update must become available again")
        model.installingUpdate = true
        precondition(model.updateBlockReason() != nil, "duplicate update must be blocked")
        precondition(model.updateBlockReason(ignoreCurrentUpdate:true) == nil, "handoff must ignore its own update")
        model.fileBusy = true
        precondition(model.updateBlockReason(ignoreCurrentUpdate:true) != nil, "handoff must not interrupt file work")
    }
}
