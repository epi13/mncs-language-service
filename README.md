# MNCS Language Service

<!-- MNCS:generated:begin -->
## Project entry

Native language intelligence, bounded context identities and protocol checks for MNCS editors and agents.

```bash
bin/mncs-language-service context-tests --step-budget 128000000 --format json
```

```bash
bin/mncs-language-service intelligence-protocol-tests --step-budget 128000000 --format json
```

```bash
bin/mncs-language-service orchestrator-thirteen-repo-tests --step-budget 128000000 --format json
```

```bash
bin/mncs-language-service frame --args tests/truncated-frame.json
```

Declared capabilities (declarations do not establish execution health):

- `context-identities/1` — bounded-native-call (experimental)
- `frame-validation/1` — bounded-native-call (experimental)
- `language-tooling/1` — bounded-native-call (experimental)
- `semantic-capsule/1` — bounded-native-call (experimental)
- `semantic-query/1` — bounded-native-call (experimental)

Semantic sources and ownership: `.mncs/projections.json`.
<!-- MNCS:generated:end -->

## Native interface

Use Gen-10 on PATH. On Windows prefix each launcher invocation with
`mncs-gen10.exe run-launcher`. Place sibling source checkouts beside
this repository using the names and revisions pinned in CI. The
[integration guide](docs/native-bootstrap.md) describes the dependency chain.

The launcher accepts Gen-10 typed JSON arguments via `--args FILE`.
The [truncated frame](tests/truncated-frame.json) is a negative example.
A successful call returns a record whose `valid` field is false.

| Route | Function |
|---|---|
| frame | Validate header and payload length |
| query | Query a supplied document snapshot |
| capsule | Select findings within the native budget |
| context | Project four supplied 32-byte identities, freshness and lifecycle |
| analyze | Run the bounded 13-repository intelligence cycle |

The context projection distinguishes ordinary (1), migration-only (2)
and reference-only (3) paths. Missing or stale identities admit no ordinary
path. This subset does not serve the full family-agent-context/2 document.
The retired resident server, polling and reconciliation providers are
unavailable. Earlier transport and editor instructions describe that system.

The integration fixture has no observed post-repair evidence. It requires
Doctor to leave the repair unverified and Commons to stop before resolution.
A second test supplies observed evidence and checks successful verification
with the same VM image.

## License

Apache-2.0.

## Selected module observation

See [shared source declarations](docs/declaration-watch.md) for the optional Fedora user units and their limits.
