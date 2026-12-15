package probe_shortcircuit

// doc: language.option.3-自动包装
// doc: language.option.5-解构方式.5-2-coalescing-操作符
// doc: language.option.5-解构方式.5-3-问号操作符
// doc: language.basic_data_type.11-基本运算符.11-8-合并运算符
// stdout: 3:8:1
class Calls {
    var count = 0
    func fallback(): Int64 {
        count += 1
        8
    }
}

func sizeOrFallback(value: ?String, calls: Calls) {
    value?.size ?? calls.fallback()
}

main() {
    let present: ?String = "abc"
    let absent: ?String = None
    let calls = Calls()
    let size1 = sizeOrFallback(present, calls)
    let size2 = sizeOrFallback(absent, calls)
    println("${size1}:${size2}:${calls.count}")
}
