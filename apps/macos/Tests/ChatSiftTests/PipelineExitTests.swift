import Testing
@testable import ChatSift

struct PipelineExitTests {
    @Test func summaryConflictHasDedicatedExitCode() {
        #expect(PipelineExit.emptySource == 3)
        #expect(PipelineExit.summaryConflict == 4)
        #expect(PipelineExit.summaryConflict != PipelineExit.emptySource)
    }
}
