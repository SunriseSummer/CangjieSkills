package language_probes

import std.ast.Tokens

main() {
    let tokens: Tokens = quote(\( \$ \@ \))
    check("escaped-delimiters", tokens.size == 4 && tokens[0].value == "(" && tokens[3].value == ")")
    check("escaped-markers", tokens[1].value == "$" && tokens[2].value == "@")
}
