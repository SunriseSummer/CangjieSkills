package retry_budget

import std.time.MonoTime

@Test
func negativeBudget(): Unit {
    try {
        let _ = RetryBudget(MonoTime.now(), -1 * Duration.second)
        @Fail("negative duration accepted")
    } catch (_: IllegalArgumentException) {}
}

@Test
func zeroBudget(): Unit {
    let t = MonoTime.now()
    let b = RetryBudget(t, Duration.Zero)
    @Assert(b.remaining(t), Duration.Zero)
    @Assert(!b.allows(t, Duration.Zero))
}

@Test
func clampBackwards(): Unit {
    let t = MonoTime.now()
    let b = RetryBudget(t, Duration.second)
    @Assert(b.remaining(t - Duration.second), Duration.second)
}

@Test
func deadline(): Unit {
    let t = MonoTime.now()
    let b = RetryBudget(t, Duration.second)
    @Assert(b.remaining(t + Duration.second), Duration.Zero)
    @Assert(b.remaining(t + 2 * Duration.second), Duration.Zero)
}

@Test
func exactFit(): Unit {
    let t = MonoTime.now()
    let b = RetryBudget(t, 2 * Duration.second)
    @Assert(b.allows(t + Duration.second, Duration.second))
    @Assert(b.allows(t + Duration.second, Duration.second))
}

@Test
func precisionAndCost(): Unit {
    let t = MonoTime.now()
    let b = RetryBudget(t, 3 * Duration.nanosecond)
    @Assert(b.remaining(t + Duration.nanosecond), 2 * Duration.nanosecond)
    @Assert(!b.allows(t, 4 * Duration.nanosecond))
    @Assert(!b.allows(t, -1 * Duration.nanosecond))
}
