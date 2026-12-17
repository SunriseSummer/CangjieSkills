package retry_budget

import std.time.MonoTime

public class RetryBudget {
    public init(start: MonoTime, budget: Duration) {}

    public func remaining(now: MonoTime): Duration { Duration.Zero }

    public func allows(now: MonoTime, cost: Duration): Bool { false }
}
