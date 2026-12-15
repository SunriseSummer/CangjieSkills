package probe_named

// doc: language.function.2-函数调用.2-2-非命名参数调用
// doc: language.function.2-函数调用.2-3-命名参数调用
// doc: language.function.2-函数调用.2-4-默认值
// stdout: 11:18:28
func price(qty: Int64, tax!: Int64 = 1, unit!: Int64 = 5) {
    qty * unit + tax
}

main() {
    println("${price(2)}:${price(2, tax: 8)}:${price(2, unit: 10, tax: 8)}")
}
