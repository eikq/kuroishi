#!/usr/bin/env bash
# 1-line Linux installer for Kuroishi (x64 & ARM64 / DGX Spark)
# Usage: curl -fsSL https://raw.githubusercontent.com/eikq/kuroishi/main/install.sh | bash
set -euo pipefail

REPO_URL="${KUROISHI_REPO_URL:-https://github.com/eikq/kuroishi.git}"
INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/kuroishi/app"

echo "Installing Kuroishi Studio..."

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 (3.10–3.14; 3.12+ recommended for basalt serve) is required." >&2
  exit 1
fi

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "ERROR: Python 3.10+ is required." >&2
  exit 1
}

if command -v uv >/dev/null 2>&1; then
  echo "Installing via uv tool..."
  uv tool install --force "git+${REPO_URL}"
  kuroishi --install-desktop
  echo "Kuroishi Studio installed! Run 'kuroishi' (or open from your applications menu) to start the 5-step Guided Setup Wizard."
  echo "  -> Auto-detects your GPU & RAM, asks what kind of work you want to do, and tunes context size safely."
  exit 0
fi

if command -v pipx >/dev/null 2>&1; then
  echo "Installing via pipx..."
  pipx install --force "git+${REPO_URL}"
  kuroishi --install-desktop
  echo "Kuroishi Studio installed! Run 'kuroishi' (or open from your applications menu) to start the 5-step Guided Setup Wizard."
  echo "  -> Auto-detects your GPU & RAM, asks what kind of work you want to do, and tunes context size safely."
  exit 0
fi

mkdir -p "$INSTALL_DIR"
VENV_DIR="$INSTALL_DIR/.venv"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  python3 -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --upgrade "git+${REPO_URL}"

BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "$VENV_DIR/bin/kuroishi" "$BIN_DIR/kuroishi"

"$VENV_DIR/bin/kuroishi" --install-desktop

echo "Kuroishi Studio installed to $BIN_DIR/kuroishi"
echo "Run 'kuroishi' to launch the 5-step Guided Setup Wizard (auto-detects GPU & RAM and lets you choose your workload)."
case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *) echo "Add $BIN_DIR to your PATH to run 'kuroishi' directly." ;;
esac
