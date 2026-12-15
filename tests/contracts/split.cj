package probe_split

// doc: language.string.7-分割.7-1-split-按分隔符分割
// doc: std.core.struct.string.split
// stdout: 0:1:4:2:,b,
main() {
    let s = "a,,b,"
    let zero = s.split(",", 0).size
    let one = s.split(",", 1).size
    let all = s.split(",", -1).size
    let filtered = s.split(",", removeEmpty: true).size
    let rest = s.split(",", 2)[1]
    println("${zero}:${one}:${all}:${filtered}:${rest}")
}
