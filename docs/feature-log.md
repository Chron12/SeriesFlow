# Feature Log

## Completed — Bug sweep, Dec 2026
- Test harness: pytest, mocked HTTP, scripts/check.sh (PR #9, merged 2026-12-18)
- HTTP resilience: shared session, timeouts, retries, per-series error isolation (PR #10, merged 2026-12-18)
- Deletion safety: min retention, single dry-run check, storage gate on every delete path (PR #11, merged 2026-12-18)
- Activity lookups: lookup errors skip the series instead of meaning "never watched" (PR #12, merged 2026-12-18)
- Gunicorn startup: single worker with threads, startup work once in a background thread (PR #13, merged 2026-12-18)
- Webhook pipeline: per-event payload files, explicit --webhook mode, tolerant parsing, Sonarr eventType filter (PR #14, merged 2026-12-18)
- Config writes: atomic, locked read-modify-write (PR #15, merged 2026-12-18)
- Small fixes: Jellyfin PlaybackStop crash, live tag IDs, safe tag removal, Dockerfile COPY *.py (PR #16, merged 2026-12-18)

## Known Tech Debt
- If global_settings.json cannot be read, load_global_settings returns defaults, so dry run and the storage gate read as off (source: PR #11, recorded 2026-12-18)
- A storage gate of 0 blocks every delete in storage_gate_allows_delete while run_unified_cleanup treats 0 as no gate (source: PR #11, recorded 2026-12-18)
- Tautulli tvdb-guid matching is untested against real history rows; title matching is the fallback (source: PR #12, recorded 2026-12-18)
- /debug-series and check_time_based_cleanup call the activity lookup without the per-run memo (source: PR #12, recorded 2026-12-18)
- Log lines are emitted 2-4 times each (duplicate logging handlers) (recorded 2026-12-18)
- config files written by atomic_write_json get mode 0600 (source: PR #15, recorded 2026-12-18)
- diffsense fails in headless agent sessions (empty message / NSException); agents commit manually (recorded 2026-12-18)
- UI redesign not started (planned separately)
