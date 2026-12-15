package probe_varray

// doc: language.basic_data_type.9-数组类型.9-2-varray-值类型
// doc: language.basic_concepts.2-程序结构.2-4-值类型与引用类型
// stdout: 8:3
main() {
    let a = [3, 4]
    let alias = a
    alias[0] = 8
    let b: VArray<Int64, $2> = [3, 4]
    var separate = b
    separate[0] = 8
    println("${a[0]}:${b[0]}")
}
