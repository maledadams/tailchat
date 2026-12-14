#!/bin/sh
# Install tailchat on this machine: `tailchat` on the PATH ssh uses, and (if herdr is here) the herdr mod.
# herdr is optional: every command works without it. Mod off/on: herdr plugin disable|enable tailchat
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || {
  echo "tailchat needs Python 3.9+ as python3 (on a Mac: xcode-select --install)" >&2; exit 1; }
chmod +x "$REPO/tailchat.py"
mkdir -p "$HOME/.local/bin"
ln -sf "$REPO/tailchat.py" "$HOME/.local/bin/tailchat"
if command -v herdr >/dev/null 2>&1; then
  herdr plugin link "$REPO" || echo "Could not link the herdr mod (needs herdr 0.9+); the tailchat command works anyway."
  cat <<'EOF'
Installed. Add the key to ~/.config/herdr/config.toml, then reload (herdr server reload-config):

  [[keys.command]]
  key = "prefix+m"
  type = "plugin_action"
  command = "tailchat.machines"
  description = "machines: wake / sleep / restart"
EOF
else
  echo "Installed the tailchat command. herdr was not found, so there is no popup; every command works without it."
fi
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) rc=.bashrc; case "${SHELL:-}" in */zsh) rc=.zshrc ;; esac
     echo "~/.local/bin is not on your PATH, so your shell cannot find tailchat. Run this once, then open a new terminal:"
     echo "  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/$rc" ;;
esac
if [ "$(uname)" = Darwin ]; then
  echo "Then once, with your password: tailchat setup"
fi
