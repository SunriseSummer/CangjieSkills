package probe_return_overload

// doc: language.function.7-函数重载.7-1-重载规则
// error: has overload conflicts
func convert(input: String): String { input }
func convert(input: String): Int64 { input.size }

main() {
    println("test")
}
