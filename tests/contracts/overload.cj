package probe_overload

// doc: language.function.7-函数重载.7-2-不能重载的情况
// error: cannot mix static and non-static
class Name {
    func label() { "instance" }
    static func label(id: Int64) { id.toString() }
}

main() { println(Name.label(1)) }
