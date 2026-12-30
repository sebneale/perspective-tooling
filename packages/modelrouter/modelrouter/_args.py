from collections.abc import Sequence


def _utf8_args(args: Sequence[str]) -> bool:
    try:
        for arg in args:
            arg.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True
