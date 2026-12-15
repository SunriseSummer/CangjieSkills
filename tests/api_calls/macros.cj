package macro_probes

import std.deriving.*
import std.unittest.*
import std.unittest.common.*
import std.unittest.mock.*
import std.unittest.mock.mockmacro.*
import std.unittest.testmacro.*

@Derive[ToString]
@DeriveOrder[label, id]
struct Labelled {
    Labelled(let id: Int64) {}

    @DeriveExclude
    let cached = 0

    @DeriveInclude
    prop label: String {
        get() { "row" }
    }
}

interface Source {
    func fetch(id: Int64): Int64
}

func rejectZero(value: Int64) {
    if (value == 0) {
        throw Exception()
    }
}

@CustomAssertion
func checkPositive(ctx: AssertionCtx, value: Int64) {
    if (value <= 0) {
        ctx.fail("expected positive input")
    }
}

@UnittestOption[Bool](enableSample)

@Strategy[n in [1, 2, 3]]
func evenNumbers(n: Int64): Int64 {
    n * 2
}

@TestTemplate
abstract class SharedChecks {
    @TestCase
    func checkDerived() {
        @Expect(Labelled(1).toString().size > 0)
    }
}

@Test
@Parallel
@Configure[randomSeed: 17]
@Tag[Smoke]
@Timeout[Duration.second * 10]
class Checks <: SharedChecks {
    @BeforeAll
    func prepare() {}

    @BeforeEach
    func arrange() {}

    @AfterEach
    func release() {}

    @AfterAll
    func finish() {}

    @TestCase[n in evenNumbers]
    func checkEven(n: Int64) {
        @Assert[checkPositive](n)
        @Expect[checkPositive](n)
        @PowerAssert(n % 2 == 0)
    }

    @TestCase
    func checkErrors() {
        @AssertThrows[Exception](rejectZero(0))
        @ExpectThrows[Exception](rejectZero(0))
    }

    @TestCase
    func checkCalls() {
        let source = mock<Source>()
        @On(source.fetch(1)).returns(5)
        @Assert(source.fetch(1), 5)
        Verify.that(@Called(source.fetch(1)).once())
    }

    @TestCase
    @Skip
    func intentionalFailure() {
        @FailExpect("continue")
        @Fail("stop")
    }
}

@Test
@Types[T in <Int64, String>]
func checkGeneric<T>() {
    let values = Array<T>()
    @Assert(values.size, 0)
}

@Test
@Measure[TimeNow()]
class Timings {
    @Bench
    func render() {
        Labelled(42).toString()
    }
}

@TestBuilder
public func buildChecks(): TestSuite {
    let suite = TestSuite.builder("More checks")
    suite.add(UnitTestCase.create("truth", configuration: Configuration()) { @Assert(true) })
    suite.build()
}
