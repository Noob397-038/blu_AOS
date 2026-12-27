#!/bin/sh
# Run inside the system being built (image/build.sh, stage "packages"), as its pretend root, after packages.sh.
#   chrome.sh
# Google Chrome, from Google's own signed archive (its key put at /usr/share/keyrings/google-chrome.gpg by build.sh,
# checked there by its fingerprint): the Browser, and Blu's Chrome for its online meetings, for now (Siam, 8 Nov 2026:
# Google refuses to sign in from Blu AOS's own browser). Chrome is Google's, under its own terms; Blu AOS only starts it.
#
# Chrome's package adds its archive to apt and a daily job that puts it back: the system is read-only and is updated as
# a whole by Blu AOS's updates, so both are taken out again.

set -eu
export DEBIAN_FRONTEND=noninteractive
APT="apt-get -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold -o APT::Sandbox::User=root"
LIST=/etc/apt/sources.list.d/google-chrome.list

echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" > "$LIST"
$APT update
$APT install --no-install-recommends google-chrome-stable
rm -f "$LIST" /etc/apt/sources.list.d/google-chrome.sources /etc/cron.daily/google-chrome /etc/default/google-chrome
rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin
mkdir -p /var/lib/apt/lists/partial
[ -x /opt/google/chrome/chrome ] || { echo "chrome.sh: Chrome is not in place" >&2; exit 1; }
# Its sandbox: Ubuntu lets a program make user namespaces only by an AppArmor profile (Chrome's package brings its
# own), or Chrome uses its setuid helper.
[ -f /etc/apparmor.d/google-chrome-stable ] || [ -u /opt/google/chrome/chrome-sandbox ] \
    || { echo "chrome.sh: Chrome has no sandbox (no AppArmor profile, no setuid helper)" >&2; exit 1; }
echo "chrome.sh: $(/opt/google/chrome/chrome --version 2>/dev/null || echo 'Google Chrome') in place"
