package checkmock

import std.unittest.*
import std.unittest.testmacro.*

func real(x: Int64): Int64 { x + 1 }

@Test
func testCall() {
    let call = @EnsurePreparedToMock { => real(4) }
    @Assert(call(), 5)
}
