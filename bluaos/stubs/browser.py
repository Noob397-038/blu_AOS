"""Stand-ins for the organisation's web policy and the system keyring.

These are the things to replace: anything implementing `bluaos.browser.PolicySource` and
`bluaos.browser.VaultSource`. The vault here is held in memory only, so saved logins do not
survive a restart until the real keyring is behind the interface.
"""

from bluaos.browser import BlockRule, Login


class StubPolicySource:
    def __init__(self, rules: list[BlockRule] | None = None):
        self._rules = list(rules) if rules is not None else [
            BlockRule("facebook.com", "social"),
            BlockRule("tiktok.com", "social"),
            BlockRule("malware.test", "security"),
        ]

    def rules(self) -> list[BlockRule]:
        return list(self._rules)


class StubVaultSource:
    def __init__(self):
        self._items: dict[tuple[str, str], str] = {}

    def entries(self) -> list[Login]:
        return [Login(origin, username) for origin, username in sorted(self._items)]

    def store(self, origin: str, username: str, password: str) -> None:
        self._items[(origin, username)] = password

    def forget(self, origin: str, username: str) -> None:
        self._items.pop((origin, username), None)

    def reveal(self, origin: str, username: str) -> str | None:
        return self._items.get((origin, username))
