package probe_position

// doc: std.ast.struct.token.addposition
// doc: std.ast.struct.position.field-column
// doc: std.ast.struct.token.field-pos
// stdout: 0:7:4:12
import std.ast.Token

main() {
    let original = Token()
    let positioned = original.addPosition(7, 4, 12)
    let p = positioned.pos
    println("${original.pos.column}:${p.fileID}:${p.line}:${p.column}")
}
