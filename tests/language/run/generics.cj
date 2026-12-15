package language_probes

interface Source<T> {
    func read(): T
}

class Box<T> <: Source<T> {
    static var count = 0
    let content: T
    init(content: T) {
        this.content = content
        count++
    }
    public func read(): T { content }
}

func duplicate<T>(x: T): (T, T) { (x, x) }

func sameText<T>(a: T, b: T): String where T <: Equatable<T> & ToString {
    if (a == b) { a.toString() } else { "different" }
}

struct Distance {
    let amount: Int64
    Distance(amount: Int64) { this.amount = amount }
}

extend Distance {
    private func raw(): Int64 { amount }
    public prop doubled: Int64 { get() { raw() * 2 } }
}

extend Distance <: Source<Int64> {
    public func read(): Int64 { doubled }
}

main() {
    let text: Source<String> = Box<String>("unit")
    let number: Source<Int64> = Box<Int64>(9)
    check("specialization", text.read() == "unit" && number.read() == 9)
    check("static-sharing", Box<Int64>.count == 2 && Box<String>.count == 2)
    check("generic-function", duplicate<Int64>(2) == (2, 2) && duplicate(false) == (false, false))
    check("bound-conjunction", sameText(5, 5) == "5" && sameText(5, 6) == "different")
    let d = Distance(4)
    let via: Source<Int64> = d
    check("extension-interface", d.doubled == 8 && via.read() == 8)
}
