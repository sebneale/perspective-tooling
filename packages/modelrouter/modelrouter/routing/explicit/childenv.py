"""Environment passed to the agent programs that explicit and tier runs start."""

import os
import pwd

from .. import approvals

_NAMES = dict.fromkeys(('claude', 'codex', 'gemini', 'agy'),
                       ('PATH', 'LANG', 'LC_ALL', 'TERM', 'TMPDIR', 'HOME', 'USER', 'LOGNAME'))


def child_env(tool: str) -> dict[str, str]:
    user = pwd.getpwuid(os.getuid()).pw_name
    account = {'HOME': str(approvals.account_home()), 'USER': user, 'LOGNAME': user}
    return {name: account[name] if name in account else os.environ[name]
            for name in _NAMES[tool] if name in account or name in os.environ}
