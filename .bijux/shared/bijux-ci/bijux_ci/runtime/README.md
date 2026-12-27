# Independent locked bootstrap

The neutral bootstrap uses the existing immutable MCR Playwright base directly,
a dated Ubuntu snapshot and exact hashes for every required system package,
Node 24.21.0, uv 0.11.17, Ruby 3.3.12 and CPython 3.14.4. It never downloads from
GitLab or treats the historical GitLab builder receipt as an independent build.
The unchanged OpenAPI dependency lock remains isolated from the catalogue graph.

Before system installation, the complete native package population must match
the fixed base inventory. The expected overlay is modeled from complete sorted
`name=version` rows; after installation, every package and version must match the
entire expected population. Sanitized before/expected/observed inventories and
exact differences survive failure. No observed hash silently replaces the model.

Public caches are hints. Every archive and selected executable is checked
against its source-owned digest, including offline reuse. Missing/poisoned caches,
changed versions, unsupported platform, source aliases and changed binaries fail.
Portable Ruby uses its own explicit loader/standard-library paths, disables
ambient gems and binds its complete extracted tree, including native library
bytes and symlink targets. Ambient LD/Ruby variables cannot supply a replacement.
`verify_installed` repeats the physical runtime checks after execution.

The native Linux amd64 qualification exercised cold bootstrap, offline warm
bootstrap, source controls and missing/poisoned-cache/mutated-executable refusal.
Bootstrap compatibility is distinct from security admission. The full-root Trivy
audit contains unresolved findings in the selected tool distributions, immutable
base and hosted mounts. It is not clean, and successful bootstrap is not a CVE
waiver or publication/activation approval. Tool versions remain the existing
qualified versions; dependency remediation requires its own compatibility and
audit evidence. No production provider setting changes with this package.
