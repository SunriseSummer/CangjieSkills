package branch

import std.unittest.*
import std.unittest.testmacro.*

@Test
func verifyTotal() {
    @Assert(2 + 4, 6)
}
