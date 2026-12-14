#!/bin/sh
# Install tailchat on this machine: `tailchat` on the PATH ssh uses, and the herdr mod.
# Turn the mod off/on any time: herdr plugin disable tailchat / herdr plugin enable tailchat
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
command -v herdr >/dev/null 2>&1 || { echo "tailchat is a herdr mod; install herdr first: https://herdr.dev" >&2; exit 1; }
chmod +x "$REPO/tailchat.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$REPO/tailchat.py" "$HOME/.local/bin/tailchat"
herdr plugin link "$REPO"
cat <<'EOF'
Installed. Add the key to ~/.config/herdr/config.toml, then reload (herdr server reload-config):

  [[keys.command]]
  key = "prefix+m"
  type = "plugin_action"
  command = "tailchat.machines"
  description = "machines: wake / sleep / restart"
EOF
if [ "$(uname)" = Darwin ]; then
  echo "Then once, with your password: tailchat setup"
fi
