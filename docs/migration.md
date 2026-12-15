# Migrating to the canonical zenture client

The canonical distribution and Python import package are both `zenture`.
The previous published distribution is `zenture-sdk`; it also owns the
`zenture` import package. Never install both distributions in the same Python
environment: uninstall one before installing the other.

This is a hard cutover. The canonical REST classes are `ZentureClient` and
`AsyncZentureClient`; there are no `Zenture` / `AsyncZenture` aliases or new
compatibility distributions. The default install includes REST, hosted MCP,
native authentication, and the `zenture` command. It provides no local MCP
server. Backend/Engine remain the authorization, execution, billing, and
tenant authorities.

## Upgrade in one virtual environment

Use a user-owned virtual environment for this application and keep the same
interpreter for every install and uninstall. For example, with Python 3.11
on a POSIX shell:

```bash
python3 -m venv .venv-zenture
.venv-zenture/bin/python -m pip uninstall -y zenture-sdk
.venv-zenture/bin/python -m pip install --upgrade zenture==1.3.0
```

For an existing virtual environment containing `zenture-sdk`, skip creation
and substitute its Python executable in both commands. On Windows, the
executable inside the environment is `Scripts/python.exe` instead of
`bin/python`. The `--upgrade` flag also updates an existing canonical
`zenture` installation, including 1.1.0, 1.2.0, 1.2.1, 1.2.2, 1.2.3 or 1.2.4, to 1.3.0. If you come from a canonical
1.1.x release, read [Upgrading to 1.2.0](#upgrading-to-120) first; 1.2.1 adds standards and
learning fields and breaks nothing ([Upgrading to 1.2.1](#upgrading-to-121)).

Update your application imports and class references together:

```diff
-from zenture import AsyncZenture, Zenture
+from zenture import AsyncZentureClient, ZentureClient
```

The existing REST API-token contract is unchanged. Keep using an externally
provided `ZENTURE_API_KEY` with the canonical REST clients. API-token access
remains noninteractive; MCP login does not read that token. MCP uses separate
account OAuth credentials and explicit login; ordinary client calls never
start login. See [authentication](./authentication.md) and
[hosted MCP clients](./mcp-client.md) for those public interfaces.

## Upgrading to 1.3.0

- A Run starts in one call: `runs.run(...)` sends one `POST /v1/runs` with your idempotency key as given (no
  `:prepare` / `:create` suffix) and returns the queued Run. `runs.prepare()` and `runs.create()` are gone; the
  Backend has no prepare step any more. Code that called `runs.run(...)` needs no change. A key saved by 1.2.x
  replays the same Run when you retry it with 1.3.0.
- `PublicRunResponse` no longer has `criteria` and `statements`; findings, limitations, coverage and `changes` carry
  the result. `PrepareKnowledgeRunResponse` and `CreateRunRequest` are removed.
- Run events carry the step: `PublicRunEvent.step` (`comprehend`, `analyze`, `conclude`), `progress` (`done`/`total`,
  analyze steps only), `is_billing_settled` and `label("de" or "en")`. After the terminal event `iter_events` also
  delivers `run.billing.settled` before it ends.
- A full queue answers 503 with `Retry-After`; `ZentureAPIError` now carries `reason` and `next_action` next to
  `retry_after`.

## Upgrading to 1.2.4

- `McpClient` / `AsyncMcpClient` send `wait_seconds` on `run` and `get_run` themselves, derived from the read timeout
  of the call (a 10 s margin below it, at most 40 s; 20 s at the default 30 s). Nothing to change in calling code; a
  larger connection `timeout` lets the hosted server wait longer per call.

## Upgrading to 1.2.3

- `McpClient.attach_artifact` / `AsyncMcpClient.attach_artifact` parse the real server answer. `ArtifactUploadResponse`
  no longer has `next_steps` (the server never sent it; 1.2.2 failed on real answers). It models four shapes: a PUT
  link (`upload_url`, `upload_id`, `upload_token` hidden in repr, `expires_at`, `upload` = `method`, `url`, `headers`
  with `X-Upload-Token` and `Content-Type`), a registered host file (`content_hash`, `byte_size`, `content_type`,
  `status`, `retry_after_seconds`), a fetched host file (`status`, `retry_after_seconds`) and an upload page
  (`upload_page_url`, `expires_at`, `hint`). Code that read `.next_steps` must use the shape's fields or `.hint`.
- Documentation only: the Run read has no `reference_file_attached`, `profile` or `generation`; a finding's
  `location` is a string; the `n/a` standard result, `changes` and the eight finding categories are documented.

## Upgrading to 1.2.2

- `PublicRunResponse` is lean: the retired fields (`safe_result_content`, `standards_checked`, `learning_applied`,
  `essence_version`, `essence`, `billing_summary`, `reference_file_attached`, `profile`, `generation`, and the timing,
  queue and coverage fields) are removed; read `billing` and `standards` instead. A finding's `location` is a plain
  string (no `source` or `sheet`). Code that reads a retired field breaks. `PublicRunListItem` keeps `input_kind`,
  `reference_file_attached` and `profile`.
- `PublicRunFinding` no longer carries `essence_focus` (added in 1.2.1).
- `runs.wait` waits at most 120 s by default and always finitely; `observed_deadline` stays as a name and is always `None`.
- A standard row may carry the result `n/a`, next to `met`, `violated` and `unverifiable`.

## Upgrading to 1.2.1

Release 1.2.1 is additive. No method, model or call of 1.2.0 changed.

- `PublicRunResponse` gains the optional `learning_applied`, `essence_version`, `essence` and
  `standards_checked`; a finding gains `essence_focus`. Runs without them parse as before.
- `get_standards()`, `define_standard()` and `edit_standard()` are new on `ZentureClient`,
  `AsyncZentureClient`, `McpClient` and `AsyncMcpClient`. `edit_standard(..., expected_version=...)`
  takes field edits, or `restore_version`, or `use_suggested_criterion=True`. Each standard carries
  `version`, `restorable_versions` and `suggested_criterion`.
- There is no call for the Essenz, for standard versions or for accepting a suggestion.

## Upgrading to 1.2.0

Release 1.2.0 changes the file upload flow and removes two public methods. Run, MCP and
error handling for text Runs are unchanged. Only code that uploads a file or reads the
removed types needs edits.

| 1.1.x | 1.2.0 |
|---|---|
| `up = client.runs.signed_upload(file_name=..., mime_type=..., byte_size=..., content_hash=..., idempotency_key=...)` | Removed. `attach_artifact` issues the upload link itself. |
| `client.runs.attach_artifact(upload_id=up.upload_id, file_name=..., mime_type=..., content=..., content_hash=..., idempotency_key=...)` returned `ArtifactUploadResponse` | `client.runs.attach_artifact(file_name=..., mime_type=..., content=..., content_hash=..., idempotency_key=...)` (no `upload_id`) returns `ArtifactUploadAccepted` with `artifact_ref`, `status="pending"`, `retry_after_seconds`, `next_step`. |
| `SignedUploadResponse` in `zenture.types` | Removed. |
| bearer `POST /v1/run-artifacts` | Removed. The bytes go with `PUT` to the issued link and the single-use `X-Upload-Token` (no bearer, no redirects, never retried). |
| `McpClient.attach_artifact(...)` returned the old `ArtifactUploadResponse` | Returns one of four shapes (a PUT link with an `upload` object, a registered host file, a fetched host file, an upload page; see [Upgrading to 1.2.3](#upgrading-to-123)); it sends no bytes. |

Before:

```python
up = client.runs.signed_upload(
    file_name=name, mime_type=mime, byte_size=size, content_hash=digest, idempotency_key=key
)
done = client.runs.attach_artifact(
    upload_id=up.upload_id,
    file_name=name,
    mime_type=mime,
    content=data,
    content_hash=digest,
    idempotency_key=key,
)
```

After:

```python
accepted = client.runs.attach_artifact(
    file_name=name, mime_type=mime, content=data, content_hash=digest, idempotency_key=key
)
run = client.runs.run(
    task=task,
    artifact={"type": "zenture_ref", "value": accepted.artifact_ref},
    idempotency_key=run_key,
)
```

The file is read asynchronously. Starting a Run before that finishes raises
`ZentureArtifactNotReadyError` (HTTP 409) with `retry_after_seconds`: wait and send the
same request again. New closed errors you may want to handle:
`ZentureArtifactTooLargeError`, `ZentureArtifactTypeUnsupportedError`,
`ZentureArtifactExtractFailedError`, `ZentureArtifactNotFoundError`,
`ZentureArtifactQuotaExceededError` and `ZentureLengthRequiredError`.

New in 1.2.0: source checks. `runs.prepare(...)`, `runs.run(...)` and the MCP `run` take an
optional `reference_file` (an `art_...` reference from an upload). The inline text answer
is then checked against that file. Since 1.2.2 the Run read carries no `reference_file_attached`;
file text appears only in a finding's `evidence.excerpt`, flagged `untrusted_file_text`, and `location` is a plain
string. See the [Run guide](./run-guide.md).

## Return to the published baseline

Use the same application virtual environment, uninstall the canonical
distribution, and reinstall the exact historical published version:

```bash
.venv-zenture/bin/python -m pip uninstall -y zenture
.venv-zenture/bin/python -m pip install zenture-sdk==1.0.0rc3
```

Restore the application imports and constructor names to the legacy form.
This inverse diff targets the historical published baseline, not the canonical
client:

```diff
-from zenture import AsyncZentureClient, ZentureClient
+from zenture import AsyncZenture, Zenture
```

`zenture-sdk==1.0.0rc3` is a retained historical baseline. It is not overwritten,
an alias, or a separate fallback product. Returning to it restores that
artifact's legacy client surface; it does not supply the canonical client's
new native OAuth, CLI, or Run functionality. The return path does not establish
compatibility with current services. Review the baseline's actual capabilities
before relying on it for your application.

## Configuration and credentials

If you reuse application configuration, keep credentials external to source
and opaque: do not inspect, print, copy into code, or log their values. Preserve
the separation between REST API tokens and MCP account authorization.

Package uninstall neither revokes server Connections nor promises credential
cleanup. Local credential removal and server revocation are separate actions:
`zenture auth clear` removes only the local record, while revocation happens
in the webapp under *Zugriff & Sicherheit -> Verbindungen*. Follow the existing
[status and removal guidance](./authentication.md#status-and-removal)
separately when needed; perform any canonical CLI cleanup before uninstalling
the package that provides it.

## What has been verified

An offline artifact rehearsal installed published `zenture-sdk==1.0.0rc3`,
uninstalled it, installed the canonical candidate, then uninstalled the
candidate and returned to the published baseline in one isolated virtual
environment. It checked the distribution and class names at each stage and
the absence of the other distribution and incompatible class exports. The
historical and candidate artifact hashes remained unchanged.

That rehearsal covered macOS with Python 3.11 and reused existing dependencies.
It did not prove clean dependency installation, the full Python or three-OS
matrix, native authentication, service compatibility, or public publication.
Those release gates remain separate; the rehearsal is package transition
proof only.
