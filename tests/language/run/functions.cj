package language_probes

open class Item {}
class Special <: Item {}

func rank(_: Item): Int64 { 1 }
func rank(_: Special): Int64 { 2 }
func wrap(_: Item): Special { Special() }

func produce(initial: Int64) {
    let total = [initial]
    func next(step: Int64): Int64 {
        if (step == 0) { return total[0] }
        total[0] += step
        total[0]
    }
    next
}

struct Offset {
    let amount: Int64
    Offset(n: Int64) { amount = n }
    public operator func ()(n: Int64): Int64 { n + amount }
    public operator func +(other: Offset): Offset { Offset(amount + other.amount) }
}

main() {
    let first: (step: Int64) -> Int64 = produce(0)
    let next: (Int64) -> Int64 = produce(10)
    check("closure-state", first(3) == 3 && first(4) == 7 && first(0) == 7 && next(1) == 11)
    let empty = { => }
    let done: Unit = empty()
    let doubled = { n: Int64 => 2 * n }(3)
    check("lambda-return", done == () && doubled == 6)
    let item = Special()
    let general: Item = item
    check("overload-choice", rank(item) == 2 && rank(general) == 1)
    let adapt: (Special) -> Item = wrap
    let pair: (Item, Item) = (item, item)
    check("type-variance", adapt(item) is Special && pair[1] is Special)
    var shift = Offset(5)
    shift += Offset(2)
    check("operator-synthesis", shift(10) == 17)
}
