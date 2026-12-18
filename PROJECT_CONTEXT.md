# PROJECT_CONTEXT

Short index of this repository. Read the linked documents for details.

## Repository Info

- Repository: https://github.com/Chron12/SeriesFlow
- Main branch: `main`

## Sub-document Index

| Document | Purpose |
|----------|---------|
| [CLAUDE.md](CLAUDE.md) | Agent and contributor guidance: commands, architecture, key concepts |
| [docs/index.md](docs/index.md) | Documentation home |
| [docs/installation.md](docs/installation.md) | Installation and setup |
| [docs/rules-guide.md](docs/rules-guide.md) | Rule configuration |
| [docs/webhooks.md](docs/webhooks.md) | Sonarr, Tautulli, Jellyfin and Jellyseerr webhook setup |
| [docs/episode-selection.md](docs/episode-selection.md) | Episode selection behavior |
| [docs/global_storage_gate_guide.md](docs/global_storage_gate_guide.md) | Global storage gate |
| [docs/sonarr_integration.md](docs/sonarr_integration.md) | Sonarr integration |
| [docs/feature-log.md](docs/feature-log.md) | Completed features and known tech debt |

## Test

```bash
bash scripts/check.sh
```

Runs flake8 on the application modules and `tests/`, then `pytest -q tests`. Set `PYTHON` to choose the interpreter.

## Current Status

Last updated 2026-12-18. Bug sweep Issues #1-#8 complete and merged (PRs #9-#16) and deployed. Next: UI redesign (separate round).
