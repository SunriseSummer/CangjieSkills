package saturating_meter

public struct Meter {
    private var reading: Int64

    public init(value: Int64) { reading = value }
    public prop value: Int64 { get() { reading } }
    public mut func apply(delta: Int64): Unit { reading = delta }
}

public func samples(start: Int64, deltas: Array<Int64>): Array<Int64> {
    return deltas
}
