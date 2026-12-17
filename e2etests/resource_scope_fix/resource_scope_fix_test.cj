package resource_scope_fix

@Test
func openInsideClosedOutside(): Unit {
    let item = Lease()
    let n = useLease(item) { active =>
        @Assert(!active.isClosed())
        active.touch()
        42
    }
    @Assert(n, 42)
    @Assert(item.touches, 1)
    @Assert(item.closes, 1)
    @Assert(item.isClosed())
}

@Test
func negativeResult(): Unit {
    let item = Lease()
    @Assert(useLease(item, { _ => -7 }), -7)
    @Assert(item.closes, 1)
}

@Test
func cleanupAfterFailure(): Unit {
    let item = Lease()
    try {
        let _ = useLease(item, { _ => throw LeaseFailure("broken") })
        @Fail("exception discarded")
    } catch (e: LeaseFailure) {
        @Assert(e.message, "broken")
        @Assert(item.closes, 1)
    }
}

@Test
func neverReuse(): Unit {
    let item = Lease()
    item.close()
    try {
        let _ = useLease(item, { x => x.touch(); 8 })
        @Fail("closed lease accepted")
    } catch (_: IllegalArgumentException) {
        @Assert(item.closes, 1)
        @Assert(item.touches, 0)
    }
}

@Test
func separateLeases(): Unit {
    let a = Lease()
    let b = Lease()
    let result = useLease(a, { _ => useLease(b, { _ => 9 }) })
    @Assert(result, 9)
    @Assert(a.closes, 1)
    @Assert(b.closes, 1)
}
