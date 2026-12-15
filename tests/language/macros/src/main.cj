package consumer

import ops.{Twice, Shift}

main() {
    println(@Twice(3 + 2))
    println(@Shift[3](@Twice(4)))
}
