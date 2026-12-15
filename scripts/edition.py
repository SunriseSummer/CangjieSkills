"""Active release. Historical import adapters and evidence retain their original tags."""

import re

CANGJIE = "1.0.6"
STDX = "1.0.6.1"
MIN_EXAMPLES = 619
MIN_API_CALLS = 6653


def matches_toolchain(banner: str) -> bool:
    return bool(re.search(rf"(?<![\d.]){re.escape(CANGJIE)}(?![\w.+-])", banner))
