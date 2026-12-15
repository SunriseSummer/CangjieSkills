package probe_conversion

// doc: language.basic_data_type.1-整数类型.1-6-数值类型转换
// error: expected 'Int64', found 'Int16'
main() {
    let x: Int16 = 13
    let y: Int64 = x
    println(y)
}
