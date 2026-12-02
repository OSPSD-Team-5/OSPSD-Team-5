# Hosted grant-key initialization

Owner: Kristie Lee, Track 5. Prepared with Codex assistance, December 2, 2026.
Status: key version 1 registered by Kristie; all six independent runtime checks passed.

## Purpose and ownership

`KICKOFF_GRANT_KEY` is the API's persistent Fernet key for provider grants and
connection-attempt verifiers. It is not an OAuth application secret or Gemini key.
A designated operator can generate and register it; no Track 2/4 implementation
must generate it first. Coordinate one initializer with Jim/Juno/Niriti.
Only API processes that use this shared database need the key. Do not give it
to the browser or the separate Agent service.

Before initialization, Secret Manager had no version history and the presence-only
runtime DB check found no encrypted grants or encrypted connection attempts.
Execution: `team5-kickoff-key-check-58c2a5d-vxpsx`, result passed, no writes. The only
Cloud Run services were still M1. This establishes the fresh hosted initialization
context; it does not assert that teammates never used local keys in other databases.
If existing ciphertext is present, reuse its original key or agree on a recovery/
reconnect plan instead of generating a replacement. Do not delete data to pass the check.

## Executed operator command

From the project folder, the designated operator ran:

```powershell
uv run --no-sync python -m scripts.configure_kickoff_secret --secret KICKOFF_GRANT_KEY --upload --generate
$LASTEXITCODE
```

Both `--upload` and the exact grant-key name are required for generation.
Any version history, even disabled/destroyed, blocks initialization before key
generation. This guard does not coordinate independent administrators; do not run
multiple initializers concurrently. A different secret type cannot use generation.

The key is generated in the local Python process, validated and streamed directly
to gcloud stdin. The tool does not print it, save a plaintext file or use the
clipboard. Only the secret name/version and result are returned. Default preflight
mode and diagnostic mode do not generate/upload keys. On an uncertain failure,
inspect metadata before retrying; do not assume no version was created.

Kristie reported success, exit code 0. Metadata confirmed:

```text
projects/ospsd-team5/secrets/team5-kickoff-api-verify-kickoff-grant-key/versions/1
ENABLED
```

This command is the recorded initialization procedure, not a command to rerun.
For an explicitly approved existing-key recovery into an empty secret container,
use hidden manual input with `--upload` and omit `--generate`.

## Runtime validation and deployment

The verifier uses API runtime identity, the existing API image at candidate
58c2a5d, and a pinned Secret Manager version reference. Synthetic payloads stay
in memory/stdin. Checks cover actual app seal/reveal, owner/provider binding and
decryption in a fresh Python subprocess. No key/ciphertext is output, and no
DB/provider operation is needed. This is not hosted OAuth acceptance or a full
Cloud Run service restart drill.

Configure the API Terraform input `secret_versions.KICKOFF_GRANT_KEY = 1` together
with the other runtime version references. The key value must never enter Terraform
inputs/state, a release manifest, chat or Git. All API instances and any local API
sharing this DB must use the same persistent key via an authorized secure path.
The separate Agent does not need this credential.

Retain version 1 and its access configuration. Do not generate a new key when
restarting/deploying. DB restore must preserve the matching encryption key; any
future rotation requires a ciphertext migration/reconnect plan. Existing deployment
images do not need rebuilding just to reference this secret version.

Grant-key registration resolves a configuration dependency. UI wiring, Agent live
writer/publish and hosted two-user/provider verification remain separate work.


## Completed verification

Execution `team5-kickoff-key-verify-58c2a5d-lr9v8` completed successfully using
version 1 injected through the API runtime identity. All six checks passed:
configuration present, app roundtrip, ciphertext distinct from input, wrong owner
rejected, wrong provider rejected, and fresh-process decryption. The key and
synthetic ciphertext were never returned. No DB/provider call occurred.

See [initialization evidence](evidence/HW3_GRANT_KEY_INITIALIZATION_20261202.json).
The earlier `HW3_M2_DELIVERY_58c2a5d.json` records a pre-key checkpoint and is
preserved as history; its unresolved key input is superseded by this version 1.
Current operator-tool tests: 31 passed; Ruff/format and strict mypy passed.
No actual API/Agent service or UI was deployed by this operation.
