package language_probes

sealed abstract class Account {
    public static let base: Int64
    static init() { base = 10 }
    private var balance: Int64
    public init(initial: Int64) { balance = initial }
    public mut prop amount: Int64 {
        get() { balance }
        set(next) { balance = if (next < 0) { 0 } else { next } }
    }
    public static prop floor: Int64 { get() { base } }
    public prop fee: Int64
    public func deposit(delta: Int64): This {
        amount += delta
        this
    }
    public open func total(): Int64 { amount }
    public static func label(): String { "base" }
}

class Wallet <: Account {
    public init(initial: Int64) { super(initial) }
    public init() { this(Account.floor) }
    public override prop fee: Int64 { get() { 1 } }
    public override func total(): Int64 { amount - fee }
    public static redef func label(): String { "wallet" }
    public func ready(): Bool { amount > 0 }
}

interface Mutable {
    mut func increment(): Unit
    mut prop value: Int64
    prop positive: Bool { get() { value > 0 } }
}

struct Counter <: Mutable {
    static let seed: Int64
    static init() { seed = 4 }
    private var current: Int64
    public init() { current = seed }
    public mut func increment(): Unit { current++ }
    public mut prop value: Int64 {
        get() { current }
        set(next) { current = next }
    }
    public static func of(next: Int64): Counter {
        var c = Counter()
        c.value = next
        c
    }
}

class Meter <: Mutable {
    public var current = 0
    public func increment(): Unit { current++ }
    public mut prop value: Int64 {
        get() { current }
        set(next) { current = next }
    }
}

type Tally = Counter

main() {
    let wallet = Wallet()
    check("static-initializer", Account.base == 10 && wallet.amount == 10)
    let parent: Account = wallet
    wallet.amount = -5
    check("setter-invariant", parent.amount == 0 && parent.fee == 1)
    let after: Wallet = wallet.deposit(7)
    check("inherited-this", after.ready() && wallet.amount == 7)
    check("virtual-method", parent.total() == 6 && Account.label() != Wallet.label())
    var count = Tally()
    let snapshot: Counter = count
    count.increment()
    check("struct-copy", snapshot.value == 4 && count.value == 5)
    var throughInterface: Mutable = count
    throughInterface.increment()
    check("interface-copy", throughInterface.value == 6 && throughInterface.positive && count.value == 5)
    count.value = 0
    check("property-override", !count.positive && count.value == 0)
    let meter = Meter()
    var boxed: Mutable = meter
    boxed.increment()
    check("interface-reference", meter.value == 1 && boxed.value == 1)
    let another: Counter = Tally.of(9)
    check("alias-factory", another.value == 9 && Tally.seed == 4)
}
