# Errors

The client raises typed exceptions for public API errors and local client failures.
API errors include safe fields such as `error_code`, `status_code`,
`request_id`, and `retry_after` when available.

Common exception types:

- `ZentureAPIError`
- `ZentureAuthenticationError`
- `ZenturePermissionError`
- `ZentureValidationError`
- `ZentureMissingIdempotencyKeyError`
- `ZentureIdempotencyConflictError`
- `ZentureInsufficientCreditsError`
- `ZentureRateLimitError`
- `ZentureCapacityError`
- `ZentureDependencyUnavailableError`
- `ZentureInternalServerError`
- `ZentureOperationExpiredError`
- `ZentureArtifactNotReadyError`, `ZentureArtifactTooLargeError`,
  `ZentureArtifactTypeUnsupportedError`, `ZentureArtifactExtractFailedError`,
  `ZentureArtifactNotFoundError`, `ZentureArtifactQuotaExceededError`
- `ZentureTransportError`
- `ZentureResponseError`
- `ZenturePollingTimeoutError`
- `ZenturePollingStoppedError`

## File errors

Uploads and Runs that start from a `zenture_ref` answer closed codes, each with its own
exception (all carry `error_code`, `status_code`, `request_id`):

| Code | Exception | Retry |
|---|---|---|
| `artifact_not_ready` (409) | `ZentureArtifactNotReadyError` | Yes: wait `retry_after_seconds` (an integer attribute of the exception), then send the same request again |
| `artifact_too_large` (422) | `ZentureArtifactTooLargeError` | No; the text read from the file exceeds the supported maximum |
| `artifact_type_unsupported` (415) | `ZentureArtifactTypeUnsupportedError` | No |
| `artifact_extract_failed` (422) | `ZentureArtifactExtractFailedError` | No; the file could not be read |
| `artifact_not_found` (404) | `ZentureArtifactNotFoundError` | No; unknown, expired and foreign references look the same |
| `artifact_quota_exceeded` (429) | `ZentureArtifactQuotaExceededError` | No until the allowance renews; the client does not retry it. `error.retry_after_seconds` (and the `Retry-After` header) say how long to wait before issuing another upload link |

`length_required` (411, `ZentureLengthRequiredError`): the upload needs a `Content-Length` equal
to the declared size; chunked or missing lengths are refused. `attach_artifact` always sends the
declared length (also for streams and files) and raises `ValueError` before finishing when a
source is shorter or longer than declared, so this error signals a proxy or a changed source.

`artifact_unavailable` (503, `retryable: true`, `ZentureArtifactUnavailableError`): starting a
Run could not read the file right now (a transient failure). The client retries it with the usual
backoff (the start carries an idempotency key); if it persists, call again later. The upload
`PUT` never answers it: a used, wrong or expired upload token answers `401 unauthorized` (never
retried; call `attach_artifact` again for a new link). The `PUT` bytes are not replayed by the
client, so `408` (body not received in time, retryable by the server's flag), `413`, `415` and `422`
each end that call; call `attach_artifact` again.

The artifact status route (direct API use) reports `skipped_images`, the number of embedded
images that were not read; the text is complete (default 0).

A rejected upload token (replay, wrong size, hash or type, expired link) raises
`ZentureAuthenticationError`; the message never contains the token.

## Polling Errors

`ZentureInsufficientCreditsError` means the wallet has fewer than the public API
minimum required balance for paid AI operations. Call `client.wallet.get()` to
read the current plan and available credits before retrying.

`ZenturePollingTimeoutError` and `ZenturePollingStoppedError` may include
`operation_id`, `idempotency_key`, and `last_request_id` attributes. Use them to
resume an operation or retry safely with the same idempotency key.

## Evaluation Target Errors

`client.evaluations.create(...)` and `client.evaluations.run(...)` support two
different target modes:

- External evaluation: send `user_message`, `ai_answer`, optional
  `external_id`, and optional `metadata`. Omit `chat_id`, `turn_id`, and
  `model_response_id`.
- Internal zenture chat evaluation: send `user_message`, `ai_answer`, and the
  AI-answer `model_response_id`. `chat_id` and `turn_id` are optional
  correlation fields, but if either is present, `model_response_id` is required.

The client catches the common internal/external mix-up locally. Passing `chat_id`
or `turn_id` without `model_response_id` raises Pydantic `ValidationError`
before any HTTP request is sent. Server-side target validation, such as a
`model_response_id` that does not belong to the authenticated API user, raises
`ZentureValidationError` with `status_code == 422` and
`error_code == "validation_failed"`.

Do not treat this case as a terminal failed operation. A failed evaluation
operation means zenture accepted the request target and execution failed later;
a malformed internal-vs-external payload is a validation error.

## Redaction

Exceptions must not expose API tokens, Authorization headers, prompts, answers,
raw request bodies, raw response bodies, JWTs, provider payloads, or billing
internals. Do not add logs that print exception internals without considering
redaction.

## Run and MCP recovery

Local `ValueError` / Pydantic `ValidationError` means the caller must correct
inputs. Inspect the documented field contract; do not print validation payloads.
REST failures use `ZentureAPIError` subclasses. MCP product/transport failures
use `ZentureMCPError` and `ZentureMCPProtocolError` from `zenture.errors`.
MCP authorization failures use the distinct exceptions in `zenture.auth`.

| MCP next_action | Caller response |
|---|---|
| `check_request` | Review the input fields and combinations. The current error may not identify the exact field; do not guess values |
| `check_run_id` | Read the known Run, or search a bounded recent owned list; clarify ambiguous matches |
| `retry_later` | Respect retry_after_seconds when present; preserve the Run ID and original key/request |
| `reauthorize` | Explain that the human must restore authorization; do not launch login as an agent |
| `reattach_file` | The file is missing, expired or not yours: call `attach_artifact` again and start the Run with the new `artifact_ref` |
| `reduce_file` | The file is too large (`artifact_too_large`): reduce it; final for that file |
| `change_file_type` | The file type is not supported (`artifact_type_unsupported`): use a supported type; final for that file |
| `accept_legal_terms` | The account owner must sign in to the zenture web app for this environment and accept the current Terms and Privacy Policy (Account menu -> Terms update); do not retry until then |
| `upgrade_account` | The free guest Runs are used up: tell the user to sign in or create a zenture account to continue; do not retry as a guest |
| `retry_with_same_idempotency_key` | The outcome of the start is unknown: repeat the same `run` call unchanged with the `idempotency_key` from the error; it returns the same Run and never starts a second one |

The error also carries a short `hint` in words for the same step (for example "Call run again after
retry_after_seconds" for `artifact_not_ready`); the `next_action` is the closed value to branch on.

`retryable=True` does not authorize a replacement chargeable Run. After an
uncertain start, recover with the saved original key and identical request.
If no key exists, use bounded owned readback; an empty page is not proof that
nothing started. Never fall back to a new key to bypass a conflict or expiry.

`ZentureMCPError.idempotency_key` retains the attempted Run key; save keys before
dispatch because cancellation can propagate without an error receipt. A receipt
proves identity, not completion or billing. `ZenturePollingTimeoutError` and
`ZenturePollingStoppedError` from REST Run waiting keep run_id in `operation_id`;
read that Run later. Neither stops server execution. The sample MCP polling
workflow follows the same rule.

## Validation field details

`ZentureAPIError` and `ZentureMCPError` expose an immutable `issues` tuple.
Each `zenture.validation_issues.ValidationIssue` contains a public JSON Pointer
`path`, a stable `category`, and optional `ValidationConstraints` with static
schema facts such as a length limit or the allowed enum values. Unknown field
names are coarsened to a known parent; submitted values and validator context
are excluded. Ordinary exception `str` and `repr` do not append these details.

For example, an MCP validation error may provide `/profile` with category
`invalid_enum` and allowed values `fast`, `standard`, and `detailed`. Use that
information to correct the original request, preserving its recovery key.
The tuple is empty when the producer supplies no details or when optional
details fail structural or public-schema checks. The existing error code,
status and retry policy remain the primary failure contract.

The sync and async REST client automatically send `X-Zenture-Error-Details: issues`
for Run and artifact requests, including event streams. Direct HTTP callers can
send the same header to request safe details. Gateway includes `error.issues`
only for the recognized value when safe details exist; missing or unknown values
retain the coarse error body for older readers. Older servers can omit details.
Auth and unrelated endpoints do not receive this header. Existing generic
transport header overrides remain available, including a deliberate override of
this header; ordinary caller headers preserve automatic negotiation.
Local Run request models retain Pydantic `ValidationError`, with input values,
unknown field names and validator context removed from exposed failures.
