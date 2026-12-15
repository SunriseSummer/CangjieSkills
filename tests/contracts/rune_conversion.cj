package probe_rune_conversion

// doc: language.package.4-包导入.4-4-隐式-core-导入
// doc: language.type_system.4-类型转换.4-3-rune-整数转换
// doc: language.concurrency.6-访问线程.6-1-future-线程句柄
// stdout: 仓:7
main() {
    let name: String = "example"
    let scalar = UInt32(r'仓')
    let letter = Rune(scalar)
    let job = spawn { name.size }
    println("${letter}:${job.get()}")
}
