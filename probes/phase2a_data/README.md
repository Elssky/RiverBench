# Phase 2a data probe

The three scenario files under `fixtures/` are the input for Phase 2a-3. The repository contains 12 scenarios, with four each in `de.json`, `us.json`, and `cn.json`. The OpenStreetMap and archived Single Runs releases are in separate files with attribution. Keep them outside of tool context unless a tool explicitly adapts their public schema. The tool mapping, dataset limitations, and source evidence are in the [verification report](../../docs/data/phase2a_slice_verification.md).

## Rebuild the pinned release

Run `inspect_capture.py` on `root_seetacloud` where the raw files live. The scripts require Python 3.10 or newer, curl for HTTP retrieval, and the Python standard library. Capture labels identify separate request batches. The raw payloads and processed evidence stay under `/root/autodl-tmp/riverbench_data/`.

From the repository root in PowerShell 7:

```powershell
$phaseServer = '/root/autodl-tmp/riverbench_data/public_processed/phase2a'
scp probes/phase2a_data/fetch.py probes/phase2a_data/inspect_capture.py "root_seetacloud:$phaseServer/"
ssh root_seetacloud "python3 $phaseServer/inspect_capture.py 20261219a 20261219b 20261219c 20261219d 20261219e 20261219f 20261219g"
$phaseTransfer = 'probes/phase2a_data/.transfer'
New-Item -ItemType Directory -Force $phaseTransfer | Out-Null
scp "root_seetacloud:$phaseServer/release/source_summary.json" "root_seetacloud:$phaseServer/release/server_inventory.json" $phaseTransfer
python -B probes/phase2a_data/build.py "$phaseTransfer/source_summary.json"
python -B probes/phase2a_data/manifest.py "$phaseTransfer/server_inventory.json" "$phaseTransfer/source_summary.json"
python -B -m unittest discover -s probes/phase2a_data/tests -v
python scripts/check_compliance.py --all
git diff --check
```

`source_summary.json` is a work file for regeneration. `server_inventory.json` contains headers, paths and hashes used to generate the published evidence. Keep both in the ignored transfer directory or on the server.

## Gather another public batch

`fetch.py CAPTURE --day YYYY-MM-DD --run YYYY-MM-DDTHH:MM` records a new UTC day and a pinned Single Runs initialization. Use the Bonn UUID `593647aa-9fea-43ec-a7d6-6476a76ae868` with `--pegel-station` and pass the current WSV Rhein ZIP address with `--chart-url`. The out-of-window controls in the original request list are pinned to the December 2026 experiment. `retry.py` records the targeted December recovery requests. Read the HTTP receipt and validate payload type and coverage before adopting any later capture. A later data release should set its own scenario decision and target windows and rerun the gate and lineage checks.

The scripts fetch published endpoints by HTTPS and do not require credentials. The queue XML is intentionally a HEAD probe. Public observation/forecast metadata and source geometry are projected to selected fields. The export scanner checks all strings and disallows coordinate fields outside of the approved synthetic track plane. Source review and the field allowlist supply the additional assurance that regex inspection alone cannot provide.

For a public audit, use the [asset ledger](../../docs/data/asset_license_registry.json) for the exact URLs, query parameters, receipt times, and content-type outcomes, and the [manifest](../../docs/data/manifest_phase2a.json) for the indexed bytes and hashes.
