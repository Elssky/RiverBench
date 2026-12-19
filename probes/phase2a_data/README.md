# Phase 2a data probe

The three scenario files under `fixtures/` contain 12 Phase 2a scenarios, with four each in `de.json`, `us.json`, and `cn.json`. Phase 2a-4 pins separate UTC windows and physical traffic parameters for each basin. The attributed OpenStreetMap and Single Runs extracts sit outside the replay streams. See the [verification report](../../docs/data/phase2a_slice_verification.md) for tool mappings and source evidence.

## Rebuild the pinned release

Use the archived source summary and original inventory on `root_seetacloud`. The scripts require Python 3.10 or newer, curl for HTTP retrieval, and the Python standard library. The raw payloads and processed evidence stay under `/root/autodl-tmp/riverbench_data/`.

From the repository root in PowerShell 7:

```powershell
$phaseServer = '/root/autodl-tmp/riverbench_data/public_processed/phase2a'
$phaseTransfer = Join-Path ([System.IO.Path]::GetTempPath()) 'riverbench-phase2a4'
New-Item -ItemType Directory -Force $phaseTransfer | Out-Null
scp "root_seetacloud:$phaseServer/phase2a4-20261219-direct/source_summary.json" $phaseTransfer
Get-Content -Raw probes/phase2a_data/historical.py |
    ssh root_seetacloud "cd $phaseServer && python3 -B - --inventory phase2a4-20261219 phase2a4-20261219-direct" > "$phaseTransfer/server_inventory.json"
python -B probes/phase2a_data/build.py "$phaseTransfer/source_summary.json"
python -B probes/phase2a_data/manifest.py "$phaseTransfer/server_inventory.json" "$phaseTransfer/source_summary.json"
python -B -m unittest discover -s probes/phase2a_data/tests -v
python scripts/check_compliance.py --all
git diff --check
```

`source_summary.json` and `server_inventory.json` are regeneration inputs. Keep both in the transfer directory or on the server.

## Gather another public batch

`fetch.py CAPTURE --day YYYY-MM-DD --run YYYY-MM-DDTHH:MM` records a new UTC day and a pinned Single Runs initialization. Use the Bonn UUID `593647aa-9fea-43ec-a7d6-6476a76ae868` with `--pegel-station` and pass the current WSV Rhein ZIP address with `--chart-url`. The out-of-window controls in the original request list are pinned to the December 2026 experiment. `retry.py` records the targeted December recovery requests. Read the HTTP receipt and validate payload type and coverage before adopting any later capture. A later data release should set its own scenario decision and target windows and rerun the gate and lineage checks.

To repeat the targeted Phase 2a-4 requests while the Bonn window is still retained, run `historical.py` on the server with a fresh capture label. The following command uses the original server-side `fetch.py` and `inspect_capture.py` helpers and the direct connection used for the successful batch.

```powershell
Get-Content -Raw probes/phase2a_data/historical.py |
    ssh root_seetacloud "cd $phaseServer && env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy python3 -B - NEW-CAPTURE"
```

The scripts fetch published endpoints by HTTPS and do not require credentials. The queue XML is intentionally a HEAD probe. Public observation/forecast metadata and source geometry are projected to selected fields. The export scanner checks all strings and disallows coordinate fields outside of the approved synthetic track plane. Source review and the field allowlist supply the additional assurance that regex inspection alone cannot provide.

For a public audit, use the [asset ledger](../../docs/data/asset_license_registry.json) for the exact URLs, query parameters, receipt times, and content-type outcomes, and the [manifest](../../docs/data/manifest_phase2a.json) for the indexed bytes and hashes.
