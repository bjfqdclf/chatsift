import Testing
@testable import ChatSift

struct PipelineExitTests {
    @Test func summaryConflictHasDedicatedExitCode() {
        #expect(PipelineExit.emptySource == 3)
        #expect(PipelineExit.summaryConflict == 4)
        #expect(PipelineExit.summaryConflict != PipelineExit.emptySource)
    }

    @Test func operationBusyHasDedicatedExitCode() {
        #expect(PipelineExit.operationBusy == 5)
        #expect(PipelineExit.operationBusy != PipelineExit.emptySource)
        #expect(PipelineExit.operationBusy != PipelineExit.summaryConflict)
        #expect(PipelineExit.isOperationBusy(5))
        #expect(!PipelineExit.isOperationBusy(0))
        #expect(!PipelineExit.isOperationBusy(PipelineExit.emptySource))
        #expect(!PipelineExit.isOperationBusy(PipelineExit.summaryConflict))
    }
}
