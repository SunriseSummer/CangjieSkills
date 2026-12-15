package probe_composition

// doc: language.function.9-函数调用语法糖.9-2-管道运算符
// doc: language.function.9-函数调用语法糖.9-3-组合运算符
// doc: language.function.3-函数类型-一等公民.3-3-函数作为一等值
// stdout: 8:7:8
func inc(x: Int64) { x + 1 }
func twice(x: Int64) { 2 * x }

main() {
    let forward = inc ~> twice
    let backward = twice ~> inc
    let piped = 3 |> inc |> twice
    println("${forward(3)}:${backward(3)}:${piped}")
}
