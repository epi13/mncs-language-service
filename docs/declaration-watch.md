# Shared source declarations on Fedora

The user manager watches explicitly chosen regular modules. Each close after
writing or atomic replacement activates the Gen-10 declaration-inventory command.
The compiler owns names, spans, source identities and diagnostics. No idle
language process, polling loop or secondary parser is needed for this view.
The only persistent coordination here is a path unit and a shared runtime
file per selected module. Requests do not supply paths to the service.

Use a trusted checkout and the qualified Gen-10 installation in ~/.local/bin.
Select short absolute names which fit both systemd instance and filename limits.
Avoid symlinks, secret inputs and untrusted writers. This is local same-user
discovery, with no cross-principal sharing or authorization function.

```bash
install -Dm644 -t "$HOME/.config/systemd/user" deploy/systemd/mncs-declarations@.*
systemctl --user daemon-reload
source_file=$(realpath src/lsp/context.mncs)
id=$(systemd-escape --path "$source_file")
unit="mncs-declarations@$id"
systemctl --user enable --now "$unit.path"
systemctl --user start "$unit.service"
cat "$XDG_RUNTIME_DIR/mncs-declarations-$id.current.json"
```

Require the declaration-inventory/1 schema and exact source identity before
reuse. The current file is withdrawn while regenerating. A reader can still
hold an old descriptor or race a save. Missing, invalid or mismatched output
cannot establish freshness. Compiler exit 1 may deliver diagnostics with
valid=false. Additional limits are 15 seconds per activation and 4 MiB of
output. Oversized or empty output must be treated as unavailable. Restart
the path unit to reobserve after an outage. Reconcile after toolchain changes.
Disable with systemctl --user disable --now "$unit.path" and stop its service.

On Fedora a selected context module changed after an atomic declaration rename.
A subsequent invalid save produced MNP016. Restart after restoring the module
recovered its original identity. The intelligence module retained the same
projection inode and modification timestamp. Two Store module views were also
compared byte-for-byte with independent compiler invocations.

This optional deployment does not implement a general editor socket, unsaved
buffers, dependency closure discovery, semantic reference search or automatic
Environment consumption. Imported modules require separate observation.

## Authenticated observations

The native context observation function compares caller-observed and published
compiler inventories and a selected direct input. A missing identity cannot
authorize reuse. The Control transport projects up to eight names and reports
the number omitted, the observed source identity and diagnostic codes.
The joined native policy uses Environment projection freshness. These are
source declarations only. A dependency can require a new semantic analysis
even after its own declaration inventory is refreshed.
