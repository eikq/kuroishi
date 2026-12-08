# Contributing to Kuroishi

Thank you for your interest in contributing to **Kuroishi**!

## Core Principles
1. **Zero Pip Runtime Dependencies:** Backend code under `src/kuroishi/` must use Python 3.10–3.14 standard library modules only.
2. **0 MiB UI VRAM:** The frontend stays pure HTML/CSS/JS (zero Electron, zero external CDNs, zero `backdrop-filter` GPU blur overhead) launched in a GPU-free `--app` browser window.
3. **Strict Engine Separation:** Kuroishi is an independent community companion around the MIT-licensed [`jesdga95/basalt`](https://github.com/jesdga95/basalt) engine. Never vendor Basalt binaries, CUDA DLLs, or model weights in this repository.
4. **Security First:** Preserve `Host`/`Origin`/`Sec-Fetch-Site`/`Content-Type` CSRF checks, `Path.is_relative_to()` path guards, archive traversal checks, and escape-first DOM rendering.

## Local Development Setup

```bash
git clone https://github.com/eikq/kuroishi.git
cd kuroishi
pip install -e .
kuroishi --no-window
```

## Running Checks Before Opening a PR

```bash
# Python bytecode compilation
python -m py_compile src/kuroishi/*.py

# Unit test suite (offline, zero GPU required)
python -m unittest discover -s tests -v

# Frontend syntax check
node --check src/kuroishi/ui/app.js
```

## Pull Requests
- Keep PRs focused and well-tested (add unit tests in `tests/` for bug fixes or new behavior).
- Do not commit local config files, Hugging Face tokens, `.basalt` weights, or personal paths.
