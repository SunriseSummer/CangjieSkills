macro package ops

import std.ast.{Expr, Token, TokenKind, Tokens, ToTokens, parseExpr}

public macro Twice(input: Tokens): Tokens {
    let expr: Expr = parseExpr(input)
    return quote(2 * ($(expr)))
}

public macro Shift(offset: Tokens, input: Tokens): Tokens {
    let plus = Token(TokenKind.ADD)
    return quote(($(input)) $(plus) ($(offset)))
}
