# Agent instructions — Venta AW730

Read [ROADMAP.md](ROADMAP.md), [README.md](README.md), [architecture](docs/architecture.md) and [security policy](SECURITY.md) before editing. These rules apply to the entire repository.

## Scope and compatibility

- The integration domain is `venta_homekit_native`. Do not rename it; installed Home Assistant systems depend on it.
- The Marketplace installs `custom_components/venta_homekit_native/`. It does **not** install LocalTuya.
- The bundled `templates/venta_aw730.yaml` is synchronized by `sync_managed_template` on Home Assistant setup, but only when absent, unchanged and managed, or a recognized older official copy. Keep customized templates untouched. Manual `install_localtuya_template.py --replace` explicitly backs up a differing copy; do not alter existing LocalTuya entities or credentials.
- HomeKit humidifier target modes are 0=Auto and 1=Humidify. Venta AW730 cannot dehumidify.
- Keep HomeKit pairing identities, exposed entity IDs, configured names and the existing bridge stable. Internal HA HomeKit/PyHAP APIs are not a public contract.
- Retain the original LocalTuya mapping attribution in `THIRD_PARTY_NOTICES.md`.

## Security and authorization

- Do not commit personal IP/MAC addresses, access credentials, Tuya local keys, tokens, account data, or HomeKit `.storage/` pairing files.
- Never query a user's live Home Assistant, toggle hardware, reset a HomeKit accessory or deploy without explicit authorization.
- Do not add hidden remote telemetry, external credential collection, or unnecessary network requests.
- Do not autonomously force-push, delete release history or rewrite public tags.

## MCPshka project lease

- MCPshka write and test tools (`fs_patch`, `fs_write`, `project_commit`, `project_test`) take the project lease automatically, for the connector's owner id rather than for a particular chat, and the lease stays after the call. A chat can therefore find a lease that is its own but that it no longer remembers.
- Before treating a lease as foreign, run `project_lease_status` and compare `owner` and `acquired_at` with your own earlier tool calls. The same owner id and a time next to your own call mean the lease is yours: wait for it to expire or release it with `project_lease_release` and its token. Do not reset it.
- `lease_recover` with `force_reset` is only for a lease that is clearly not yours, and only on the user's explicit word. Prefer `stale_preview` then `stale_release` once the holder has been silent for 30 minutes.
- For a longer session, take the lease explicitly with `project_lease_acquire`, pass its `lease_token` to every call and release it at the end. Read-only work can use a sibling worktree while the lease is busy.

## Working method

1. Inspect status and preserve other changes.
2. Implement the smallest relevant fix and add regression coverage.
3. Run `python -m compileall -q custom_components tests scripts`.
4. Run `python -m unittest discover -s tests -v` and `python scripts/check_repository.py`.
5. Check HACS/Marketplace and hassfest workflow results; a workflow file alone is not a passing check.
6. For releases, follow [docs/MAINTAINING.md](docs/MAINTAINING.md), verify GitHub and GitVerse contain the same files, and distinguish published code from installed code.

Be precise about what was tested: offline checks, a disposable HA instance, and a real Venta installation are different levels of evidence.
