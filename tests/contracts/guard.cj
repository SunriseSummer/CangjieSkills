package probe_guard

// doc: language.pattern_match.1-match-表达式.1-3-模式守卫-where
// doc: language.pattern_match.2-模式类型.2-4-元组模式
// doc: language.pattern_match.2-模式类型.2-6-枚举模式
// doc: language.pattern_match.2-模式类型.2-7-模式嵌套
// stdout: 10:0:-1
func increase(pair: ?(Int64, Int64)): Int64 {
    match (pair) {
        case Some((a, b)) where a < b => b - a
        case Some(_) => 0
        case None => -1
    }
}

main() {
    println("${increase(Some((5, 15)))}:${increase(Some((7, 2)))}:${increase(None)}")
}
