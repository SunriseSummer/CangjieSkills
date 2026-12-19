"""Bounded failure messages and source checks shared by the offline graders."""
import re


def diagnostic(output):
    """Retain the actual assertion before cjpm repeats the case name in a summary."""
    if len(output) <= 2500:
        return output
    # The final audit summary contains the actionable lint locations, even
    # when a successful unit-test transcript fills the first few pages.
    summary = output.rfind("\nQUALITY FAIL -")
    if summary >= 0:
        return output[summary + 1:summary + 2501]
    issue = re.search(r"(?im)^[ \t]*(?:\[\s*(?:FAILED|ERROR)\s*\]\s*CASE:|(?:error|warning):)", output)
    start = min(max(0, issue.start() - 100), len(output) - 2500) if issue else 0
    return output[start:start + 1895] + "\n...\n" + output[-600:]


def mismatch(expected, actual):
    """Bound the diagnostic around the first difference, even for long JSON output."""
    offset = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b),
                  min(len(expected), len(actual)))
    line = expected.count("\n", 0, offset) + 1
    column = offset - expected.rfind("\n", 0, offset)
    context = slice(max(0, offset - 40), offset + 120)
    return (f"check demo output at line {line}, column {column}, "
            f"expected {expected[context]!r}, got {actual[context]!r}")


# Keep declarations separate across comments. These checks supplement compilation and execution.
_NON_CODE = re.compile(
    r'//[^\n]*|/\*|(?P<hash>#+)(?P<quote>["\']).*?(?P=quote)(?P=hash)|'
    r'(?P<delimiter>"{3}|\'{3}|"|\')(?:\\.|(?!(?P=delimiter)).)*(?P=delimiter)', re.S
)


_COMMENT = re.compile(r"/\*|\*/")
_DECL = re.compile(r"[{}]|\bfunc\s+`?(?:assertEqual|assertNotEqual|expectEqual|expectNotEqual|fail)\b")


def _masked(text):
    # Block comments may nest. An unmatched brace in a comment must never
    # change the lexical scope of a later declaration.
    start = 0
    while match := _NON_CODE.search(text, start):
        yield text[start:match.start()]
        yield " "
        start = match.end()
        if match[0] == "/*":
            depth = 1
            for token in _COMMENT.finditer(text, start):
                depth += 1 if token[0] == "/*" else -1
                if not depth:
                    start = token.end()
                    break
            else:
                return
    yield text[start:]


def source_code(text):
    """Only package-level functions can shadow the frozen tests' free functions."""
    code = "".join(_masked(text))
    depth = 0
    for match in _DECL.finditer(code):
        if match[0] == "{":
            depth += 1
        elif match[0] == "}":
            depth = max(0, depth - 1)
        elif not depth:
            raise ValueError(f"do not replace assertion functions: {match[0]} at package scope")
    return code
