package cjdb_window_fix

@Test
func ordinary(): Unit {
    @Assert(windowEnd(3, 2, 12), 5)
}

@Test
func exactEnd(): Unit {
    @Assert(windowEnd(8, 2, 10), 10)
}

@Test
func outside(): Unit {
    @Assert(windowEnd(40, 1, 10), 10)
    @Assert(windowEnd(3, 0, 10), 3)
}

@Test
func empty(): Unit {
    @Assert(windowEnd(0, 0, 0), 0)
}

@Test
func wideSum(): Unit {
    @Assert(windowEnd(Int64.Max - 1, 9, Int64.Max), Int64.Max)
    @Assert(windowEnd(1, Int64.Max, 8), 8)
}

@Test
func invalidBeforeBounds(): Unit {
    for ((a, b, c) in [(-1, 0, 0), (0, -1, 0), (0, 0, -1)]) {
        try {
            let _ = windowEnd(a, b, c)
            @Fail("negative argument accepted")
        } catch (_: IllegalArgumentException) {}
    }
}
