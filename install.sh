#!/bin/sh
# Install tailchat on this machine: `tailchat` on the PATH ssh uses, and the herdr mod.
# Turn the mod off/on any time: herdr plugin disable tailchat / herdr plugin enable tailchat
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
chmod +x "$REPO/tailchat.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$REPO/tailchat.py" "$HOME/.local/bin/tailchat"
herdr plugin link "$REPO"
echo "Bind it in ~/.config/herdr/config.toml:"
echo '  [[keys.command]]'
echo '  key = "prefix+m"'
echo '  type = "plugin_action"'
echo '  command = "tailchat.machines"'
echo '  description = "machines: wake / sleep / restart"'
[ "$(uname)" = Darwin ] && echo "Then once, with your password: tailchat setup"
