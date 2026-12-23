#!/usr/bin/env bash
# Installs the registry's service and the nightly run for this user (no root). Settings of this machine, such as
# other addresses to serve on, belong in a drop-in: `systemctl --user edit maston-site`.
set -euo pipefail
cd "$(dirname "$0")/.."
units=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
mkdir -p "$units"
install -m 644 systemd/maston-site.service systemd/maston-nightly.service systemd/maston-nightly.timer "$units/"
systemctl --user daemon-reload
systemctl --user enable --now maston-site.service maston-nightly.timer
systemctl --user list-timers maston-nightly.timer --no-pager
