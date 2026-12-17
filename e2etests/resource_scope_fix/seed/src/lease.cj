package resource_scope_fix

public class LeaseFailure <: Exception {
    public init(message: String) { super(message) }
}

public class Lease <: Resource {
    public var closes: Int64 = 0
    public var touches: Int64 = 0

    public func touch(): Unit { touches++ }
    public func isClosed(): Bool { closes > 0 }
    public func close(): Unit { closes++ }
}
