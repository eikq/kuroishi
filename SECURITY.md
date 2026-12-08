# Security Policy

## Local-Only Security Model

Kuroishi is designed to run strictly on your local machine (`127.0.0.1:7860`) with zero telemetry, zero third-party Python runtime dependencies, and zero bundled engine binaries or model weights.

### Built-In Defenses
- **Loopback-Only Binding by Default:** Kuroishi binds to `127.0.0.1` and refuses non-loopback `--host` values (such as `0.0.0.0`) unless `--allow-remote` is explicitly passed. Because `/api/*` endpoints control local processes and files without authentication, never expose Kuroishi to the public internet.
- **DNS Rebinding Protection:** All static and `/api/*` requests validate the HTTP `Host` header against allowed local loopback addresses and the bound port (`403 Forbidden` on mismatch).
- **Same-Origin CSRF & Content-Type Guards:** All state-changing `POST /api/*` routes enforce `Sec-Fetch-Site` (`same-origin` or `none`), `Origin` matching the bound local port, `Content-Type: application/json`, and a strict `1 MiB` request body cap (`413`/`415`/`403` on violation).
- **Security Headers:** Static HTML/JS/CSS responses include `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`.
- **Safe Path & Archive Extraction:** Static serving uses `Path.is_relative_to()`; Hugging Face `repo_id` inputs are strictly regex-validated (`^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`, blocking `..`); release `.zip` and `.tar.gz` extraction blocks ZipSlip, TarSlip, symlinks escaping the extraction root, and device files.
- **Token & Image Hygiene:** Optional Hugging Face tokens are stored only in your per-user data directory (`0600` permissions on POSIX) and `Authorization` headers are stripped on cross-host redirects. Inline session image previews allowlist 16-hex SHA-256 IDs only, reject `.svg`, and enforce strict size/LRU caps.
- **Safe Coding-Agent Defaults:** `--dangerously-skip-permissions` is **off by default** and must be explicitly enabled by the user only for trusted/disposable repositories.

## Reporting a Vulnerability

Please report suspected security issues privately via GitHub Security Advisories on this repository (or contact the maintainers privately) rather than opening a public issue. Include:
1. Affected Kuroishi version and OS (Windows/Linux)
2. Minimal reproduction steps or proof-of-concept request
3. Expected vs. actual behavior
