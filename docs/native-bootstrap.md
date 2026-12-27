# Gen-10 Native MNCS Language Server Bootstrap & 13-Repository Qualification

`mncs-language-service` (the authoritative MNCS Language Server repository) is implemented in pure MNCS (`src/lsp/*.mncs`, `tests/native/*.mncs`, the 5 preserved `mncs/*.mncs` modules, and 21 preserved `.mncs` fixtures/samples) with zero maintained host-language implementation files.

## Native Modules & 13-Repository Ecosystem Integration

- `src/lsp/intelligence.mncs` (`mncs.lsp.intelligence.v1`) — transport-independent language intelligence and LSP protocol core:
  - Document lifecycle: separates unsaved editor buffers from authoritative persisted repository source, discards stale analysis results, and refuses stale code-action/refactor edits (`requested_version != doc.version`).
  - Unicode UTF-8 / UTF-16 position validation (`validate_utf16_position`, accounting for supplementary Unicode surrogate pairs) and LSP `Content-Length` frame validation (`validate_lsp_frame`, rejecting truncated, malformed, or oversized frames).
  - Incremental analysis (`plan_incremental_analysis`): warm module cache reuse on exact version+dependency match, selective invalidation of affected modules, and cancellation of obsolete in-flight analysis.
  - Transport-independent semantic intelligence (`query_semantic_intelligence`, `queries_semantically_equivalent`): identical outcomes across LSP (`0`), direct native `mncs-write` (`1`), Alpine TUI (`2`), and Control (`3`); refuses direct edits on read-only generated projections and navigates back to authoritative source.
- `src/lsp/orchestrator.mncs` (`mncs.lsp.orchestrator.v1`) — composes **ALL 13 Gen-10 repositories** (`mncs-language-service`, `mncs-control-mcp`, `mncs-doc`, `MNCS-Commons`, `RAVEL`, `mncs-atlas`, `mncs-doctor`, `mncs-debug`, `mncs-vm`, `mncs-environment`, `mncs-fabric`, `mncs-platform`, `mncs-stdlib`), native CLI/LSP command parser, and standalone `lsp_analyze_and_serve` entry point.
- Preserved native modules: `mncs/coordinate_map.mncs`, `mncs/call_relation_summary.mncs`, `mncs/filter_query.mncs`, `mncs/semantic_capsule.mncs`, `mncs/status_query.mncs`.
- New native suites: `tests/native/intelligence_protocol_tests.mncs` (`1/1 PASS` via `mncs-gen10 test`) and `tests/native/orchestrator_thirteen_repo_tests.mncs` (`1/1 PASS` via 13-repo Gen-10 VM).

## Standalone Bootstrap & Local Measurements

- **Full 13-repository VM artifact** (`mncs.lsp.orchestrator.v1::lsp_analyze_and_serve`): `sha256:91c8ff2b0107fa8c5b7e512e5594cb22a122e501e94dfc200d6c0553b87c59fd` (14.444 s MNCS → VM artifact).
- **Transitional standalone ELF** (Gen-10 → transitional C11 → `gcc -O2 -lm`, 51.083 s):
  - Footprint: **721,880 bytes** (~705.0 KiB — **12.2× smaller** than the 8,773,584-byte retired Rust `mncs-lsp` binary)
  - Peak RSS: **4,520 KiB** (~4.4 MiB)
  - Zero-toolchain throughput (`env -i PATH=/nonexistent`, 50-run average): **1.52 ms/call** (**659.4 calls/s**)
  - Cross-surface transition digest: `2526640510994631183`
- **Compact constrained-worker artifact** (`mncs.lsp.intelligence.v1::validate_utf16_position`): `sha256:27013bbc5d7a4a52e57ef64833a1421ef4a1af6f04817b9f58ab496cdcb9097c` (9,491 bytes generated C11).

## Live Heterogeneous Qualification (4 Surfaces)

All remote workers executed the native binary phase under `PATH=/nonexistent` via the enrolled Fabric controller (`mncs-fabric` `0.2.0a31`):

| Surface | Worker ID | Artifact | Outcome | Receipt Identity | Notes |
| --- | --- | --- | --- | --- | --- |
| Fedora Linux (x86_64/glibc) | local | Full 13-repo ELF (`721,880 B`) | **PASS** | local verified | `1.52 ms/call`, `4,520 KiB` RSS |
| Alpine Linux (x86_64/musl) | `collamore02-alpine` | Full 13-repo ELF | **PASS** | `43b0f6ace7e668593c1e8af707dda54709ab5b15e9d3932111a76856e0797dc0` | `exit_code=0`, `58,805.8 ms` e2e, `102 B` stdout |
| FreeBSD (amd64) | `worker-04` | Full 13-repo ELF | **PASS** | `e293aa4766f46c1d380777b10e61c550b95ca45b62f1e822cdcba4ea69bc287b` | `exit_code=0`, `35,857.9 ms` e2e, `102 B` stdout |
| Raspberry Pi Zero 2 W (ARM64) | `raspberry-pi` | Compact artifact (`9.5 KB` C11) | **PASS** | `80a318c3c5b77edaf0212528f8c999fd4b3ed7f22c8b38f603640804e260d68d` | `exit_code=0`, `4,348.6 ms` e2e, `111 B` stdout |

## Genuine External Blockers (Tracked Explicitly)

1. **Resident Stdio LSP Daemon & Live Editor Interoperability**: Long-running streaming stdio `Content-Length` I/O, event-loop cancellation, and filesystem workspace watching remain gated on native streaming stdio, file I/O, and polling/event-loop capability bindings in `mncs-language` / `mncs-compiler` / `mncs-platform`.
2. **Transitional Standalone ELF Construction**: Standalone native ELF construction remains transitional via C11 emission + GCC/Clang pending direct native machine-code emission in `mncs-compiler`.
3. **Live Fabric Controller Transport**: Remote dispatch still transits the running Python Fabric controller daemon (`0.2.0a31`).
