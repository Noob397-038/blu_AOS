"""The firewall, as the nucleus's envelope says it (bluaos/shell/nucleus.py: the security wall): on, off, or not known.

The image's firewall is nftables (image/root/etc/nftables.conf: nothing from outside may open a connection), started
by nftables.service. Whether it is on is asked of systemd, which anyone may ask; nothing here changes it.
"""

from bluaos.system.run import have, run


class SystemFirewall:
    def __init__(self, runner=run, tools=have):
        self._run, self._have = runner, tools

    def state(self) -> str:
        if not self._have("systemctl"):
            return "unknown"
        done = self._run("systemctl", "is-active", "nftables.service", timeout=3)
        word = done.out.strip()
        if word == "active":
            return "on"
        if word in ("inactive", "failed"):
            return "off"
        return "unknown"
