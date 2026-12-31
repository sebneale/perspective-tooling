# modelrouter

## Purpose and boundaries

`modelrouter` is both the distribution name and the Python import name.
Its licence is the [Apache License 2.0](LICENSE).
Its two façades are `LLM` for generation and `Embedder` for embeddings;
audio transcription and health probing are also offered as module utilities.
It can also route a request by kind of job, run command line agents, compare and measure models, and wake a local AI server.

- Hosting models and scheduling GPUs are outside the package's scope.
- Inference façades do not retain prompts and completions beyond a call;
  evals can retain outputs only with explicit opt-in.
- The unsafe-token policy is the only content filtering provided.
- Errors are reported through typed exceptions, not silent empty output.

## Install

Use Python `>=3.14`. The core dependency list is empty; choose extras for
the backends and features you intend to use. It is installed from this repository.

| Extra | What it supplies |
| --- | --- |
| `vllm` | `openai>=3.0.0`, used only as a typed client for an OpenAI-compatible HTTP server; no vllm, torch or CUDA packages. |
| `openai` | `openai>=3.0.0` for the OpenAI backend. |
| `anthropic` | `anthropic>=1.16.0` for Anthropic generation and for `modelrouter security-review`. |
| `gemini` | `google-genai>=3.0.0` for the Gemini backend. |
| `llama_cpp` | An empty dependency list for the llama.cpp backend. |
| `schema` | `jsonschema>=4.25` for backend-independent, post-hoc JSON-schema checks in the `*_json` helpers with `validate=True`. |
| `audio` | PyAV (`av>=16.0.0`) and `soundfile>=0.13.1` for splitting long audio before transcription. |
| `test` | `pytest>=8` and `pytest-asyncio>=0.24`; a testing extra, not a backend. |
| `dev` | Test, lint, type and build tooling, backend SDKs and schema typing packages; a development extra, not a backend. It does not include PyAV or soundfile. |

```sh
pip install "modelrouter[vllm] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
pip install "modelrouter[openai] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
pip install "modelrouter[anthropic] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
pip install "modelrouter[gemini] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
pip install "modelrouter[schema] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
pip install "modelrouter[audio] @ git+https://github.com/sebneale/perspective-tooling#subdirectory=packages/modelrouter"
```

Transcription needs the client and transport supplied through `vllm`;
health probing needs that transport. Transcription below the split
threshold and health probing work without the `audio` extra. Installing
`audio` is the supported way to enable splitting;
`modelrouter.audio.split_available()` reports whether splitting can run.
Importing the package root does not require `audio`.

## Upgrading to 0.30.0

Check the points below before you install. Then:

- From 0.29.0, install 0.30.0. No approvals or profiles file changes.
- From 0.28.x, also check the points of
  [Upgrading to 0.29.0](#upgrading-to-0290) first.
- From 0.27.x or older, also check the points of
  [Upgrading to 0.29.0](#upgrading-to-0290) first. Then follow
  [Upgrading to 0.28.0](#upgrading-to-0280). Its step 2 installs 0.30.0.

1. **Gemini.** The `gemini` extra needs `google-genai` 3.0.0 or later. The
   Gemini clients ignore proxies, `SSL_CERT_FILE` and `SSL_CERT_DIR` from the
   environment and refuse redirects. Pass `proxies=` and `ca_file=` instead.
   They always use the public Gemini API: `GOOGLE_GEMINI_BASE_URL` and the
   settings for Vertex AI have no effect.
2. **OpenAI address.** The OpenAI clients no longer read `OPENAI_BASE_URL`. If
   you use it, pass its value as `base_url=`. Otherwise your requests and your
   key go to the public OpenAI API.
3. **Certificates.** With `ca_file=`, no client reads `SSL_CERT_FILE` or
   `SSL_CERT_DIR` any more. `wait_for_server` ignores them without `ca_file=`
   too. Put such certificates into the `ca_file=` file. The exceptions on
   Windows are under [Explicit CA trust](#explicit-ca-trust).
4. **Error handling.** The text of an OpenAI or Gemini error is general now.
   Read `status_code` and `server_message` instead of searching the text. A
   rejected request raises `RequestRejected`, which is still a `BackendError`.
   For status 401 or 403, Gemini raises `AuthenticationError`, which is still a
   `ConfigurationError`. A connection that breaks during the answer raises
   `BackendError`, no longer `BackendNotAvailable`, and is tried again. A stream
   that has already returned a part of the answer is not tried again.
5. **Anthropic library.** The `anthropic` extra needs `anthropic` 1.16.0 or
   later.
6. **Security review.** The new command `modelrouter security-review` sends
   nothing until you add a profile, an approval row and a key. Without them it
   ends with a local report and receipt that say so. See
   [Security review of one change](#security-review-of-one-change).

To roll back to 0.29.0 or 0.28.x, install it again. No file has to be restored.
Also undo what you changed in your code and environment for points 1 and 3: a
client of an older version that does not know `proxies=` or `ca_file=` only logs
a warning and ignores it, and an `Endpoint` refuses such a `ca_file`. Restore
your earlier error handling for point 4 too: older versions do not set these
fields or raise these exceptions for every client.
To roll back to an older version, follow the end of
[Upgrading to 0.28.0](#upgrading-to-0280).

## Upgrading to 0.29.0

These points apply when you come from 0.28.x or older. No approvals or profiles
file changes from 0.28.x.

1. **Tier runs.** `modelrouter tier run` no longer passes your environment to
   the program it starts. An agent program that needs an API key, `CODEX_HOME`
   or a proxy variable from the environment no longer gets it. Log in to the
   Claude and Codex command-line programs in their default folders instead.
   `modelrouter` has no setting that passes a proxy on to a tier run.
   Explicit runs already worked this way.
2. **Wake file.** If the wake configuration file holds the plug password, run
   `chmod 600` on it. Otherwise it is refused and wake is disabled.
3. **OpenAI clients and `wait_for_server`.** Both ignore proxies from the
   environment and refuse redirects, so give the final address. For the OpenAI
   clients, pass `proxies=` instead. `wait_for_server` has no such option and
   needs a direct connection. The OpenAI clients also ignore `SSL_CERT_FILE`
   and `SSL_CERT_DIR`. For text generation, pass `ca_file=` instead. The OpenAI
   embedding client accepts `ca_file=` from 0.30.0. In 0.29.0 it cannot reach
   a server whose certificate only those variables made trusted.
4. **Claude through the Messages API.** For Claude 4.7 and later, replace a
   numeric thinking budget with `ThinkingConfig(effort=...)`. If you set no
   effort, the model's own default applies, which can differ between models.
5. **Own connectors.** A connector class of your own needs the keyword argument
   `trust` in `ensure_up` before a route can wake a service through it.
6. **Error handling.** Code that waits for a server gets `AuthenticationError`
   at once for status 401 or 403, not a timeout.
7. **Routing policy.** If you have a policy file of your own, keep
   `max_evidence_age_days` at 36500 or less. A larger value is refused.

To roll back to 0.28.x, install it again. No file has to be restored. To roll
back to an older version, follow the end of
[Upgrading to 0.28.0](#upgrading-to-0280).

## Upgrading to 0.28.0

1. Identify the Python interpreter that cycles uses for `modelrouter run`.
   Version 0.28.0 reads both run approval schemas. Older versions refuse a
   schema-2 file, including for agent runs. If that interpreter uses 0.26
   or 0.27, upgrade it first. Until then, keep that host's
   `run-approvals.toml` at schema 1. While it stays at schema 1, 0.28.0
   status and wake report `origin not covered` for listed destinations at
   the built-in ai-server origins. Explicit HTTP runs to those destinations
   refuse with `not-approved` and record `origin not covered` in the receipt's
   `approval.detail`.
2. Install 0.30.0 in a plain virtual environment using the pins above.
   Check that the cycles launcher uses the upgraded interpreter before
   editing the file.
3. Copy `~/.config/modelrouter/run-approvals.toml` to a backup beside it.
   Set `schema_version = 2` in the original. Leave agent rows unchanged.
4. For each ai-server service in use, set the approved `data_classes`
   and add the built-in origin to the corresponding `[[approved]]` row.
   Set `approved_by` and `approved_on` on each row. For the default check
   in step 6, all four rows must list `synthetic` in `data_classes`.
   If runs use wake, configure all four rows and include every class a
   waking run can carry in each row.

   | `destination` | `origins` |
   | --- | --- |
   | `http/localai/qwen` | `["https://192.0.2.10:8440"]` |
   | `http/localai/gemma` | `["https://192.0.2.10:8441"]` |
   | `http/localai/whisper` | `["https://192.0.2.10:8442"]` |
   | `http/localai/embed` | `["https://192.0.2.10:8443"]` |

5. Optionally create `data-classes.toml` beside the approvals file. Without
   it only `synthetic` is ordinary. Use `schema_version = 1`, an `ordinary`
   list, `recorded_by` and `recorded_on`. For remote and API destinations,
   declare [profiles](docs/profiles/) in `~/.config/modelrouter/profiles.toml`.
   Keep `key_env`, `key_origins` and `ca_file` in this new default user file
   and out of any `MODELROUTER_PROFILES` file shared with an older interpreter.
   Add one approval row per profile with `destination = "http/<profile>"`,
   `origins`, `data_classes`, `approved_by` and `approved_on`.
6. Keep each file and its directory owned by your user with no group or
   other write permission. Run `modelrouter status --data-class synthetic --json`
   if all four rows cover `synthetic`. Status checks all four approvals before
   probing any service. For a partial migration, check each migrated service
   with a class its row lists, for example
   `modelrouter status --destination http/localai/gemma --data-class synthetic --json`.
   For an API, use `--destination http/<profile>`.

To roll back, reinstall the earlier version and restore the backup of
`run-approvals.toml` before running cycles again. Leave `key_env`, `key_origins`
and `ca_file` in `~/.config/modelrouter/profiles.toml`. Check that any
`MODELROUTER_PROFILES` file shared with the older interpreter omits those fields.

## A minimal use example

Set the placeholder variables `server_url`, `generation_model` and
`embedding_model` from your configuration first.

```python
from modelrouter import LLM, Embedder

llm = LLM(backend="vllm", base_url=server_url, model=generation_model)
text = llm.generate("Suggest a colour for a kite.", max_new_tokens=32)

embedder = Embedder(backend="vllm", base_url=server_url, model=embedding_model)
vectors = embedder.batch_embed(["A blue kite.", "A yellow boat."])
```

## Opt-in APIs

These APIs require explicit use. Existing literal-keyword callers do not
need to adopt Endpoint or profiles, and façades do not consult the registry
automatically. The terminal-close contract and error
metadata hardening described below still apply.

- Chat routing: in `modelrouter.generation`, use `LLM` with `route="chat"`
  to select the vLLM chat route explicitly. Its keyword-only constructor
  option `include_reasoning: bool | None = None` requests disclosure on chat
  calls; other types raise `ConfigurationError`. For example, the public
  composition is `LLM(backend="vllm", base_url=server_url,
  model=generation_model, route="chat", include_reasoning=True)`.
  A requested typed `ThinkingConfig` that is neither legacy nor disable-only,
  or media, also selects chat. Constructor `include_reasoning` alone does
  not force chat. Typed configuration overrides constructor disclosure;
  otherwise only constructor `True` opts in. Explicit chat sends the
  effective disclosure and thinking-enable booleans; disclosure enables
  thinking only when its enable flag is otherwise unset. Existing effort,
  integer-budget and unsupported-summary validation still applies.
  Disclosure is a request, not a guarantee: chat reads `message.reasoning`,
  falling back to `reasoning_content` only when the former is `None`, strips
  strings and treats blank reasoning as absent. Answer and reasoning stay
  separate; disclosed reasoning has kind `trace`. No selected disclosure,
  or no server reasoning, yields no reasoning; completions promise none.
- Strict generation: `LLM.generate_strict` and `LLM.agenerate_strict` in
  `modelrouter.generation` provide strict JSON output handling, with
  `StructuredOutputError` on failure; `parse_strict_json` lives in
  `modelrouter.generation.strict_json` and rejects non-strict numbers with
  the same exception.
  When an explicit capability declaration denies native JSON mode, strict
  generation sends `json_mode=False`, leaves the caller's prompt unchanged,
  and parses the returned text, removing at most one complete outer plain or
  `json` Markdown fence. Supported and undeclared legacy backends keep the
  JSON-mode path without fence removal. This does not confer server schema
  support: the `output_schema` gate still applies.
  Prompted strict intent is held in a `ContextVar`: nested calls in the same
  context and tasks created inside the strict call inherit it, for sync and
  async use. Resetting the parent restores its prior value but does not reset
  an already-created child's copy. Tasks created independently outside that
  context are isolated. Inherited intent preserves structured handling,
  including suppression of ordinary stop trimming; it adds no backend keyword
  or schema capability.
  Structured length stops on sync/async vLLM, OpenAI and Gemini raise
  `OutputTruncatedError` with `partial_text`, `partial_reasoning`,
  `reasoning_kind` and available `usage`. vLLM chat carries a `trace`, while
  completions carry no reasoning; OpenAI/Gemini carry disclosed `summary`
  reasoning. Absent or undisclosed reasoning leaves both reasoning fields
  `None`; absent provider usage stays `None`, without invented counts.
  The read-only `result` constructs a length-truncated `GenerationResult`.
  Message and positional contracts are unchanged and do not include partial
  output. Strict helpers propagate the same backend exception before parsing.
  If the façade detects a returned length stop, it attaches that result's
  text, reasoning/kind and usage before attempting any JSON parsing.
  Free-form length stops still return detailed results; non-streaming
  OpenAI/Gemini results now carry decoded usage when metadata is present.
  On usage-bearing decoding paths in Gemini, OpenAI and vLLM, an absent usage
  object leaves `usage=None`; a present object with all mapped counts missing
  or None yields `Usage(None, None, None)` (`Usage()`). Any non-None count
  that is not an int, including bool, discards the whole triple to `Usage()`.
  Otherwise integers and None gaps are preserved without coercion, zero fill,
  salvaging other counts or inferring totals. Gemini maps
  prompt_token_count/candidates_token_count/total_token_count; OpenAI maps
  input_tokens/output_tokens/total_tokens; vLLM maps
  prompt_tokens/completion_tokens/total_tokens.
  A present null or other non-mapping vLLM usage value leaves usage None and
  emits one WARNING per decode; malformed counts in a mapping emit the same
  warning but yield `Usage()`. Valid empty/all-None mappings do not warn.
  OpenAI/Gemini expose decoded usage on structured-truncation exceptions
  and ordinary returned results, and gain no raw-generation surface. vLLM
  keeps its detailed/raw/partial usage surfaces; llama.cpp supplies no counts.
- Raw generation: `LLM.generate_raw` and `LLM.agenerate_raw` in
  `modelrouter.generation` return `GenerationResponse` with `Usage` for
  vLLM only. The `RawLLMBackend` protocol belongs to that module, not the
  package root.
- Sampling omission: in `modelrouter.generation`, passing `top_p=None` or
  `top_k=None` opts out of sending the corresponding sampling setting.
- Embedding prefixes: `EmbeddingTask`, `PrefixFamily` and `resolve_prefix`
  in `modelrouter.embeddings.prefixes`, together with the task and family
  options on `Embedder` in `modelrouter.embeddings`, configure task prefixes.
- Embedding size controls: the vLLM embedding backend in
  `modelrouter.embeddings` offers truncation and dimension options.
- Incremental embeddings: `iter_embed` and `aiter_embed` in
  `modelrouter.embeddings` expose incremental output; its
  `ChunkedEmbeddingBackend` protocol is not a package-root export.
  The four embedding providers are llama.cpp, vLLM, Gemini and OpenAI.
  vLLM selects its async client on each attempt while the chunk semaphore
  covers attempts and backoff. Gemini retries emit no retry INFO record,
  even in verbose mode. OpenAI/Gemini materialise batch inputs once before
  emptiness, length and retry work, sync and async, preserving one-shot
  inputs and stable retry payloads; these fixes add no new retry policy.
- Video: `Attachment` in `modelrouter.utils.media` supports video
  attachments, with `BackendCapabilities.supports_video` in
  `modelrouter.generation` describing the capability.
- Path intake: `Attachment.from_path` in `modelrouter.utils.media` applies
  the same default byte cap to video as to other kinds, with no additional
  implicit video cap. Pass `max_bytes` explicitly for a larger intake;
  `max_bytes=None` is the existing uncapped opt-out, not a new option.
- Transcription: `Transcriber` in `modelrouter.audio` represents its output
  with `Transcription` and `Segment`. Install `vllm` for its client and
  transport, plus `audio` when splitting long audio is needed.
  `modelrouter.audio.split_available()` checks whether splitting can run.
  Missing client or transport support raises `ConfigurationError`; audio
  above the split threshold with splitting unavailable also raises
  `ConfigurationError`, before any upload.
  Audio no larger than `max_upload_bytes` is sent unsplit without creating a
  temporary directory, in sync and async use. Oversize audio enters a
  `TemporaryDirectory` before checking splitting availability, even when the
  audio extra is missing or splitting produces only one chunk.
  The public module `modelrouter.audio.split` and the package root expose
  `split_pcm16`, `validate_chunk_seconds` and `MAX_CHUNK_SECONDS` as the
  existing objects, with unchanged behaviour. Import needs no audio extra.
  Invalid chunk duration fails at the call; missing splitting dependencies
  fail on the generator's first iteration. Splitting needs `av`, `soundfile`
  and `numpy`; the `audio` extra explicitly names only the first two, so
  installation alone does not guarantee availability.
- Health: `probe_health` in `modelrouter.utils.health` returns a
  `HealthReport` and needs the HTTP transport installed through `vllm`.
  Missing transport produces an unhealthy report rather than an exception;
  only an invalid local key causes the probe to raise.

  Health-report diagnostic redaction, including bearer-token masking, applies only when a non-blank API key is supplied to `probe_health`; without a supplied key, diagnostic text is not redacted.

  This covers diagnostic `error` text, not model names or the report as a
  whole. Exception scrubbing handles supported text/container attributes
  and cause/context chains, not arbitrary SDK/client object graphs or
  nested request headers. Owner/key registration is atomic. OpenAI/Gemini
  embedding numeric-conversion failures report only the offending element's
  index within its vector, without response values or chained conversion exceptions;
  non-sequence vectors have a fixed safe error without an index.
- Audio dependencies: the installation extra `audio` adds PyAV and
  soundfile for long-audio splitting; it supplements the transcription
  dependencies rather than replacing them.
- Error details: `status_code` and `server_message` on wrapper exceptions
  in `modelrouter.exceptions` provide fields callers can inspect.
  For vLLM transport retries, the first timeout test examines only the raised
  exception itself: `TimeoutError` or a class name containing `Timeout`
  maps to `BackendTimeout`, a retried `BackendError` subclass. A timeout
  only in cause/context does not trigger that test; a connection-named
  exception caused only by a timeout raises immediate `BackendNotAvailable`.
  Otherwise transient `httpx2.ReadError` / `httpx2.RemoteProtocolError`
  anywhere in either chain maps to retried `BackendError`. The read-failure
  walk protects against cycles and retains `httpcore`/`httpcore2` name
  fallbacks. Connection failures without that read branch map to immediate
  `BackendNotAvailable`. Retries use `request_retries` with full-jitter
  backoff on sync and async paths; not every connection failure is retryable.

### Generation options in 0.28.0

Pass `system_prompt` to OpenAI generation for native Responses `instructions`
or to Anthropic for its `system` field. `BackendError.retry_after_s` exposes
a parsed `Retry-After` delay in seconds when available and otherwise defaults
to `None`.

### Anthropic generation (offline-tested)

Generation supports `llama_cpp`, `vllm`, `gemini`, `openai` and `anthropic`.
The optional Anthropic adapter uses the existing `BackendName`,
`load_generation_backend` and `LLM` in `modelrouter.generation`, with no new
root class. A caller can construct `LLM(backend="anthropic", api_key=key,
model=model)` and optionally pass `base_url=url`, using its own configuration
variables. Ordinary calls contact the service; offline tests supply fakes.

The adapter explicitly passes key and URL to the SDK. It does not use implicit
environment credentials; an omitted or blank URL chooses its built-in provider
origin, ignoring `ANTHROPIC_BASE_URL`. Nonblank `ANTHROPIC_CUSTOM_HEADERS` is
rejected during construction and client rebuild; later changes do not alter
an already built client. A missing SDK raises an install-extra
`ConfigurationError`. The explicit transport disables environment trust and
redirects; proxies and additive CA trust must be configured explicitly.

Sync/async single and batch request/response calls support JPEG, PNG, GIF and
WebP images and typed thinking. Sync/async single-prompt streaming is also
supported. There is no native JSON mode, server schema, audio or tools. `json_mode=True`, `output_schema`,
unsupported media and unsupported thinking fields fail before a request;
the façade rejects `num_ctx`. Default sampling values `temperature=0.7`,
`top_p=0.95`, `top_k=40`, or `None`, are accepted but omitted from the Messages
payload; other non-None values are rejected.

Thinking accepts enabled, effort, budget and disclosure fields. The model name
decides the form. On Claude 4.6 and later, a request without a budget (or with
`"auto"`) uses adaptive thinking, and `effort` may be `low`, `medium`, `high`,
`xhigh` or `max` as far as the model supports it. Claude 4.7 and later reject a
budget, so `budget_tokens` raises `ConfigurationError` before the call. On older
model names `budget_tokens` is required: a non-bool integer satisfying
`1024 <= budget_tokens < max_new_tokens`. For a name without a version, such as
`claude-mythos-preview`, `effort` or `"auto"` selects adaptive thinking and a
number selects the budget. Budget zero, `effort="none"`
or `enabled=False` sends no thinking field. Several models from Claude 5 think
by default in that case.
Only requested disclosure returns visible text-thinking blocks, joined with
two newlines as `reasoning_kind="trace"`. Redacted blocks contribute nothing;
without visible thinking both reasoning fields are `None`.

Async concurrency is capped at four. SDK retries are disabled; bounded wrapper
retries cover 429/5xx with jitter and a Retry-After contribution capped at 60
seconds. A `max_tokens` stop becomes `length`, and a textless refusal raises
`BackendError`. Absent/null usage stays `None`; present incomplete or noninteger
counts yield `Usage()`. Two non-bool integer input/output counts supply those
counts and their summed total, unlike the direct three-field mappings above.
These are offline-tested adapter contracts,
not availability claims.

### Tier routing (offline-tested)

0.22.0 adds `modelrouter tier explain`, `tier run` and `tier complete`, with
`check codex` and `cooldown`. They choose a model or agent
for a cycle role from the packaged tier policy, launch it or return a decision,
and record schema-v2 receipts. Invoke them as `python -P -m modelrouter …`; the
`modelrouter` console script is a convenience that is not yet verified after
the skill installer's relocatable rename. No live model call, wake or remote
CLI run has been made with them. The
[tier routing contract](docs/dev/2026-11-28_tier_routing_contract.md) is the
reference for callers.

### Explicit runs

Use `python -P -m modelrouter run` to execute one caller-selected destination.
Read the output and receipt digests from its result line. Use `run status` or
`run wait` to observe a supervised run.
Web-enabled runs require a data class of `public` or `synthetic`, and callers
must treat their output as untrusted data.

Command line versions are admitted after a live test:

- Claude Code 2.1.336, 2.1.339, 2.1.340, 2.1.351, 2.1.354, 2.1.355 and 2.1.358
  for web search and fetch, in read-only throwaway workdirs.
- Codex 0.178.0 with `--web none` or `--web search`.

From 0.26.1, modelrouter checks that `codex-code-mode-host` can start before
an explicit or tier Codex run. Codex needs this program to run tools.
Modelrouter looks beside the resolved `codex` executable and checks the
saved log for tool host errors. If `codex` is a script with no host beside
it, the run relies on the log check.

From 0.26.0, use `modelrouter admissions --json` to check CLI admission
for an explicit run shape. To admit an unlisted version, run
`modelrouter admit <tool> --level offline` for non-web runs, or use
`--level live --cells <list> --model <id> --effort <e>` to test specific
cells. Live checks make model calls and require explicit run approval.
An unlisted Codex version needs a live `web-search` row for search in a
fresh log directory. Review the evidence and paste the printed
`[[version]]` row into `.config/modelrouter/cli-admissions.toml` under the
account database home, using `schema_version = 2`.

agy ships with models and usage helpers
only. HTTP has offline coverage.
The [explicit run contract](docs/dev/2026-12-03_explicit_run_contract.md)
lists the admitted switches, approvals and evidence for each destination.

### Explicit HTTP runs

Use `modelrouter run --tool http --model <profile>` with the required run
paths and repeat `--data-class` for every class the request carries. The
inference gate checks the destination, origin and all classes against one
approval row. Only ordinary classes on loopback can bypass file approval.
Use `--wake` for a mapped service when all four origins are cleared.
Admission also checks input estimates, output budgets and concurrency
per profile and served model. Receipts record the approval basis, limits
and individual transmissions without request content or credentials.

| `--request` | Input and options |
| --- | --- |
| `chat` (default) | Supply user text with `--prompt FILE`. Append files with repeated `--input FILE`. Set `--max-tokens`, `--temperature` or a JSON Schema with `--schema FILE`. OpenAI profiles refuse `--temperature 0.7` with `profile-config-unsupported` because the backend omits the façade default. |
| `screen` | Same options as chat. Admission adds `unscreened`, which always needs explicit approval. |
| `embed` | Supply a JSON prompt such as `{"texts":["a","b"]}`. Choose `--embed-kind query` or `document` (default). |
| `rank` | Supply `{"query":"q","items":["a","b"]}` and optionally limit results with `--top N`. |

The connector supports vLLM, OpenAI and Anthropic for text. Anthropic
rejects explicit temperature and schema. Embed and rank require a vLLM
embedding profile. See the [explicit run contract](docs/dev/2026-12-03_explicit_run_contract.md#8-explicit-http-admission)
for required paths, capabilities, limits and receipt fields.

### Security review of one change

On Linux or WSL, install `modelrouter[anthropic]` and use Git 2.34 or later.
The command calls the Claude API directly. It needs no personal sign-in.
Both models require 30 days of retention. An unusual key can be sent.
Check the [exclusions and limits](docs/security_review.md) before sending
any code. Include every data class in the change and eligible context.

Add this profile to `~/.config/modelrouter/profiles.toml`. Replace the
placeholder with the absolute path of your private API key file.

```toml
[[profiles]]
name = "anthropic/claude-fable-5-2"
served_name = "claude-fable-5-2"
modalities = ["text"]
context_window = 1000000
thinking = "effort"
capabilities = {}
endpoint = { base_url = "https://api.anthropic.com", model = "claude-fable-5-2", backend = "anthropic", key_file = "<path of your key file>", key_origins = ["https://api.anthropic.com"] }
provenance = { checkpoint = "claude-fable-5-2", server_kind = "anthropic", declared_at = "2026-12-29", source = "declared" }
eligibility = { served_on_host = false, freeze_status = "not-served", data_classes_allowed = ["synthetic"], agentic_only = true, remote_authorised = true }
```

The schema requires `synthetic` here. It grants no permission. Explicit
HTTP admission checks your declared classes plus `unscreened` against one
approval row for this destination and origin. Record actual approval in
`~/.config/modelrouter/run-approvals.toml`. Use the approved classes,
approver and date in place of the examples. Keep one schema header.

```toml
schema_version = 2

[[approved]]
destination = "http/anthropic/claude-fable-5-2"
origins = ["https://api.anthropic.com"]
data_classes = ["sample", "unscreened"]
approved_by = "example"
approved_on = 2026-12-29
```

For a change containing only the example class and eligible context of
that same class, review the last commit with

```sh
modelrouter security-review --base HEAD~1 --data-class sample
```

The defaults are 60 calls and USD 10. The calculation uses request bytes
and an output maximum before each send, then API token counts and dated
package prices. The bill can differ. Read the local report for omissions
even on `reviewed` (exit 0). Treat `not-reviewed` as incomplete.

### Offline-tested evals

Use `python -m modelrouter.evals` with `run`, `verify`, `replay`, `rescore`,
`report`, `route` or `compare`; the evals have no console executable of their own.
The package supplies suite/fixture validation, request budgets, usage
accounting, scorers, manifests, reports and cleanup. The initial synthetic
quality/security suites have fake-target evidence, not measured model quality.
The Python API resolves fallback chains offline and executes local vLLM
requests. See [Executing routing](docs/evals/README.md#executing-routing).

The `route` command provides offline, local-only advisory reports of which
declared profiles stored evidence supports for a task class. It reads stored
runs under a results root without target calls; it never selects a backend,
changes a caller or writes files. The packaged policy names no evidence suites,
so no profile is recommended until an effective policy names suites and qualifying runs
exist. See [Advisory routing](docs/evals/README.md#advisory-routing) for options.

The CLI closes each target it builds, including the judge, on success or
exceptional exit. Close failures produce warnings without changing the run's
exit code. Current targets do not forward seed (`seed_sent: false`).

Default records contain hashes, scores, usage and timing, not response bytes.
Retaining outputs requires explicit opt-in, and retained outputs do not belong
in the repository. Replay uses retained data without target calls or execution
of model code; `rescore --execute` executes retained code under containment.
Containment is best-effort protection against accidental leakage or runaway
use, not hostile-code prevention or network isolation. See the
[evals guide](docs/evals/README.md).

The skill review harness provides offline-tested library APIs in
`modelrouter.evals` and `modelrouter.evals.skills`, with no new CLI subcommand.
[Subprocess tasks](docs/evals/README.md#subprocess-tasks) support profile-free
runs without model calls. [Skill packages and scenarios](docs/evals/README.md#skill-packages-and-scenarios)
cover read-only package inventories and scenario declarations.
[Stored plugin-eval results](docs/evals/README.md#stored-plugin-eval-results)
accept only the synthetic schema; the real schema is not validated yet.
[Before/after reports](docs/evals/README.md#beforeafter-reports) compare stored
results and package changes in memory; the decision stays yours.
[Bounded plugin-eval launch](docs/evals/README.md#bounded-plugin-eval-launch)
is a library API tested only with a fake CLI. A real launch requires explicit
opt-in, a positive cost cap and an explicit retention choice. No live run
has been made.
The pinned owner suites in [First suites](docs/evals/README.md#first-suites)
copy a hash-verified bundle only into a caller-supplied scratch directory.
The harness installs no skill and implies no bundle adoption.

The package has [Streaming and runner timing](docs/evals/README.md#streaming-and-runner-timing):
`StreamDelta`, `StreamingLLMBackend`, and `LLM.stream_detailed` /
`LLM.astream_detailed`, with Anthropic, vLLM, OpenAI Responses and Gemini
implementations in the library. The runner's profile adapter admits `vllm` and
`openai`, and
`anthropic` only for a remote-authorised profile, and refuses all other
backends, Gemini included, before any request with `backend-<name>` (see
[runner backend admission](docs/evals/README.md#guards-and-paths)).
The runner supports task-level streaming, TTFT/TTFR and
per-attempt usage accounting. The timing label is “end-to-end TTFT, runner clock;
includes rendering, connection, prefill and queueing”, not server or model TTFT.
[Manifest schema and per-mode latency](docs/evals/README.md#manifest-schema-and-per-mode-latency)
describes runner schema 1.2, its optional streaming block, continued reading of
1.0/1.1, and separate streamed/non-streamed latency windows.
[Comparing recorded runs](docs/evals/README.md#comparing-recorded-runs) covers
`modelrouter.evals.compare.compare_runs` and the new `compare` subcommand,
Markdown/JSON output and source/schema/suite/mismatch refusals. Comparison
reads stored evidence without target calls or writes.
The opt-in `modelrouter.routing.select_profile` API selects an eligible local
profile from stored advice and allow patterns without a target call, raising
`NoEligibleProfile` when none matches. Use `modelrouter.routing.route` to execute a request.
[Advisory routing](docs/evals/README.md#advisory-routing) also reports TTFT as
information only, never a ranking input.
Streaming is tested offline only. No live stream check and no live
performance measurement has been made.

### Guarded ai-server wake

`modelrouter.wake.ensure_up` and `aensure_up` wait for a service and can start a
guarded wake; `WakeError`, `WakeRefused` and `WakeTimeout` describe failures.
These belong to `modelrouter.wake`, not the root export list. See the
[operator guide](docs/ops/ai_server_wake.md) for configuration and command details.
`modelrouter status --data-class synthetic --json` checks readiness without
waking, sending work or writing a receipt. Repeat `--destination` to select
profiles. All selected destinations must clear the gate before probes start.

`modelrouter wake` (also `python -m modelrouter.wake`) requires
`--data-class` for each class and now reads the target's declared key by
default. Full wake checks coverage of the target and all three peer
origins. Each origin uses its own CA and peer probes receive no bearer.
The command waits by default. Its `--check` and `--status` modes observe
without signalling, and `--status --json` gives structured observations.
Services are `qwen`, `gemma` (default), `whisper`, `embed` or `all`; options
include `--timeout`, `--key-file`, `--ca-file` and `--quiet`. Exit codes are
0 for up, 1 for timeout or observed down, 2 for argument, configuration,
authentication, refusal or other wake errors, and 130 for interruption.

Wake requires operator configuration through `AI_SERVER_PLUG` or
`~/.config/ai-server-wake.json`. Without configuration, existing clients keep
their ordinary behaviour. `MODELROUTER_WAKE=off` disables wake; `0`, `false`
and `no` also disable it, case-insensitively. With neither environment name set,
operator configuration controls wake. A file setting of `enabled: false`
also disables it. A file that holds the plug password must have mode `0600`.
Configuration added later requires rebuilding the client.

Configured clients built by the shared HTTP builder without an explicit proxy
can hold HTTPS POSTs to the built-in service origins while a wake is active in
this process, or a recent signal is recorded in this process or in its local
cache directory. Each POST waits for its own port, using its own credentials.
Health 200 is required, followed by models 200 when a key is supplied; health
alone does not prove authenticated inference readiness. Authentication failure
ends the automatic wait by sending the original request through its ordinary
error handling.
Only a connection failure on an eligible POST with a finite, repeatable body
can start wake handling and permit one resend. TLS failures, read/write errors
and loading responses do not start it; no loading-response replay exists.

The recent-signal window is 330 s, the coordinator deadline 390 s and the
default waiter deadline 480 s. The window also withholds another signal for
callers in this process or sharing that cache directory. An unreadable or
invalid epoch file counts as recent with no expiry, and one dated in the
future stays recent until it ages out; meanwhile no signal is attempted and
eligible POSTs are held. A held POST is not sent and starts no wake.
Its hold can end with readiness, authentication failure, an attached in-process
wake's error, a TLS error on its own port, or `WakeError` with reason
`service-down` after about 120 s with SSH answering and another service healthy;
otherwise it ends in `WakeTimeout` at the deadline. Once sent, an eligible
connection failure can start a wake once the recent-signal window has ended
and the epoch no longer counts as recent. The local epoch is written before
signalling and can hold callers even if no signal went out. Another process
sharing that directory can observe that epoch but cannot attach to this
process's wake.

One live run on one host had five callers each send one POST after its own
port was ready, all receiving HTTP 200. From the signal to first real answers:
Gemma 150.05 s, Whisper 173.57 s, Qwen 179.62 s and embedding 194.74 s.
That run and an earlier health-only boot are the only two cold boots measured.
The live run used an earlier 315 s window and 375 s coordinator deadline; the
final 330 s and 390 s values have not been run live.
The earlier boot's 195.2 s embedding health reading is from a different boot,
not a first-answer measurement. Health and models became ready in the same
3 s sampling tick in the live run; shorter readiness gaps are not excluded.
Late arrival from another machine, a second process on the same machine and
fake-plug refusal cases were not tested live. Callers using a different local
cache directory on one machine share neither the epoch nor its lock, and there
is no atomic exclusion across machines. Firmware behaviour for a second plug
command racing this one is unmeasured.
`WakeRefused` and `WakeTimeout` propagation was tested through the installed
`openai` SDK only; plain `WakeError` has no SDK test of its own.

### Endpoint and connection helpers

`Endpoint` in `modelrouter.endpoint` is frozen, slotted connection metadata:
URL, model, backend, key/CA paths and request bounds. HTTP/HTTPS URLs cannot
contain credentials, queries or fragments. `Endpoint.from_mapping` accepts
configuration mappings and expands path strings. `Endpoint.localai(...)`
selects `qwen`, `gemma`, `whisper` or `embed`, all using `vllm`, with built-in
addresses and served identities. Environment overrides replace preset
addresses; explicit overrides win over built-in/environment values,
including an explicit model override. These presets imply no availability.
Default configuration paths are `~/.config/ai-keys/agents.key` for the key
and `~/.config/ai-keys/ai-server-ca.crt` for the CA.

`read_key()` reads afresh, removes one final LF or CRLF and validates the
key. Missing, unreadable or empty configured files raise `ConfigurationError`
with only the file basename. Endpoint caches no secret; its representation
shows file basenames. The next supported mapping invocation observes key-file
replacement; existing clients do not reload credentials. Treat returned
key-bearing dictionaries as transient call inputs, not persisted configuration.

The same public module, also re-exported at the root, supplies `llm_for`,
`embedder_for`, `transcriber_for`, `probe` and `wait_for`. Each composes the
matching Endpoint mapping and receiver; generation/embedding helpers pass
`backend` separately. Duplicate connection keywords raise `ConfigurationError`
instead of overriding the Endpoint.

| Mapping | Supported routing and failures |
| --- | --- |
| `generation_kwargs()` / `embedding_kwargs()` | vLLM/OpenAI receive URL, model, key, timeout and retries. All of them accept CA. OpenAI/Gemini require `key_file` or `key_env`. Gemini uses the fixed public Gemini API origin and takes model, key, CA, timeout and retries without a URL. A configured CA or key for llama.cpp raises `ConfigurationError`. |
| llama.cpp generation/embedding | Model becomes local `model_id`; URL is metadata only. Mappings omit key, CA and retries and still need caller-supplied `gen_bin` / `embed_bin`. |
| Anthropic generation | Requires `key_file` or `key_env` and forwards URL, model, key, CA, timeout and retries. Embedding mapping fails before key reading. There is no Anthropic preset. |
| `health_kwargs()` / `readiness_kwargs()` / `transcriber_kwargs()` | vLLM/OpenAI only; forward key and CA even for OpenAI. Gemini/llama.cpp/Anthropic fail before key reading. Readiness omits model. |

Unsupported-field errors identify field/backend; unsupported direct-method
errors identify method/backend, without paths or values. Optional-key
receivers get `api_key=None` when no file is configured. There is no Endpoint
proxy field or emitted proxy keyword; compose explicit proxies only with a
receiver that accepts them. No mapping bypasses TLS verification.

The defaults are `timeout_seconds=120.0`, `connect_timeout_seconds=10.0`
and `request_retries=1`. Timeouts must be finite and positive, retries a
nonnegative integer, and booleans are rejected. Endpoint forwards the connect
timeout as `connect_timeout` only to health and transcription, whose shared
HTTP builder gives it a separate timeout bound. Readiness and generation/
embedding mappings omit it. Direct health/Transcriber calls with
`connect_timeout=None` retain their previous timeout behaviour.

| Receiver | Effective Endpoint bound |
| --- | --- |
| Generation/embedding | Receives `timeout_seconds`; for llama.cpp, 120 seconds replaces direct `None`, including a generation readiness bound of 120 instead of its 60-second fallback. |
| Health | Receives `timeout`; each request is capped at `min(timeout_seconds, 10.0)`, with connect capped at `min(connect_timeout, timeout, 10.0)`. |
| Readiness | Mapping supplies a 120-second overall deadline instead of the direct function's 60; `wait_for(endpoint, timeout)` uses its required explicit timeout. |
| Transcription | Generic Endpoint supplies 120 seconds per request; `Endpoint.localai("whisper")` supplies 600, with explicit override winning. Other presets remain 120. Direct Transcriber and default audio chunks remain 600 seconds. Connect is capped at `min(connect_timeout, timeout)`; the resulting timeout object also reaches the SDK. |

Explicit Endpoint timeouts replace these defaults. Transcriber accepts no
retry keyword; health/readiness mappings emit no retries either.

### Profiles, composition and verification

For explicit HTTP, status and wake, `load_declarations()` layers packaged,
host and user [profile declarations](docs/profiles/) in that order. Later
entries replace whole profiles by name. Set `ca_file` for additional trust
and choose either `key_file` or `key_env` (an environment variable name).
Before reading a key, these routes check that `key_origins` covers the
destination and require HTTPS except on loopback.

`ModelProfile` in `modelrouter.profiles` is frozen/slotted metadata covering
served identity, Endpoint, modalities/capabilities, context/request limits,
declared thinking mode, stop markers, embedding family/dimension, behaviour
for generation/embedding/audio, provenance, eligibility and optional
verification. Loading validates fields, enums, ranges and secret-shaped
values. True capability flags require a verification record. Image and
attachment declarations must agree; reasoning trace requires thinking.
Tool-call/logprob flags and video declarations are rejected as unverifiable.
Thinking mode `none` rejects true `capabilities.thinking` or `reasoning_trace`.
For declared profiles, `context_window` may be omitted only when modalities
are a subset of `{audio, embedding}`, including their combination. The
heuristic-profile exception remains; supplied context must be a positive
integer.

The packaged stdlib-TOML registry contains `localai/qwen`, `localai/gemma`,
`localai/whisper` and `localai/embed`. These profile names are distinct from
served model identities. Adopted metadata enables structured output, JSON mode,
thinking and reasoning trace for qwen; gemma adds attachments and image modality.
Whisper/audio and embed/embedding keep false generation flags. All four have
verification records; these are adopted records, not new live confirmation or
service-availability guarantees. Only qwen/gemma declare context 131072,
not measured capacity. Whisper/embed omit context; this changes their eval
manifest `profile_content_sha256` values, so old and new content hashes are
not interchangeable.
Eligibility fields `served_on_host`, `freeze_status`, `data_classes_allowed`,
`agentic_only` and `remote_authorised` select or authorise nothing by themselves.
The profile module's `Eligibility` and `validate_remote_authorised` support
override-only eligibility validation: `remote_authorised=true` requires backend
`anthropic`, `served_on_host=false`, `freeze_status="not-served"`,
`data_classes_allowed={"synthetic"}` and `agentic_only=true`. Anthropic supports
generation through Endpoint; this metadata validation grants no execution
permission, and profile verification still supports only vLLM/OpenAI.

`load_profiles(path)` or `MODELROUTER_PROFILES` supplies registry overrides
that shadow packaged entries by name. `resolve_profile` resolves an explicit
`ModelProfile` object first, then an override name, a packaged name, effective
entries in the packaged-name namespace by served name, and finally heuristic
fallback. Ambiguous served names fail. An unresolved reference needs an
explicit Endpoint with a matching model; fallback is marked heuristic and
unverified. `load_profiles` and `ProfileRegistry` belong to
`modelrouter.profiles`, not the package root.

An empty `MODELROUTER_PROFILES` selects only the packaged registry when no
explicit path is supplied. Passing `path=""` explicitly fails as an unreadable override.
Non-Mapping `packaged` or `overrides` arguments to `ProfileRegistry` raise a
deliberate `TypeError` naming the argument, Mapping requirement and received
type. Error prefixes preserve names containing `: `, replace a construction
prefix once, avoid duplicating their own prefix and preserve different existing
prefixes. Validated long/opaque identifiers survive backend-field and duplicate
name errors; unvalidated or secret-shaped inputs remain redacted. This is not
a universal diagnostic-redaction guarantee.

`backend_params` and `call_params` live in `modelrouter.profiles.resolve`
and are root exports. `backend_params(profile)` returns separate
`generation`, `embedding` and `audio` constructor dictionaries: select the
appropriate group. Non-None route/include_reasoning/chat_template, embedding
family/prefixes/batch size and audio chunk/upload/language settings map to
their supported constructors. `call_params(profile, caller_kwargs)` produces
typed `ThinkingConfig`, stop markers and max-new-tokens call keywords.
Each caller field wins over its profile field, which wins over the backend
default. Fields are replaced rather than merged: explicit `None`, `stop=()`
and a caller thinking block all win. Top-level thinking mode is descriptive,
never a call argument. Dimension is verification-only; these helpers do not
implicitly enforce max-request-tokens or max-concurrency. Prefixes require
an explicit embedding task, and `raw` adds none.

`verify_profile(profile, *, endpoint=None, concurrency=1)` in
`modelrouter.profiles` returns `VerificationReport`; both are root exports.
It checks only declared items on vLLM/OpenAI profiles, rejects heuristic
identities and requires Endpoint model to equal the served name. It begins
with keyless `/health`, then `/v1/models` with authentication if a key is
supplied, and requires the declared identity. Identity failure prevents
capability requests; it never substitutes a heuristic identity.

On vLLM, structured-output, JSON-mode and thinking probes force chat;
attachments use chat and plain text uses the profile route. OpenAI probes
use Responses. Each generation probe allows at most 64 output tokens.
Structured output checks a one-key schema, JSON mode checks strict parsed
JSON, and thinking requires nonempty reasoning; reasoning trace also needs
a kind from that same reply. A 1×1 PNG probes attachments/image, one embedding
request with two strings checks declared dimension, and a one-second sine
WAV checks transcription. Oversized embedding batches, audio chunks or
uploads fail before sending.

A capability/modality probe with no observed transport request is refuted.
The transport refuses a second send, which is not counted. The verifier's
`_probe` refutes the probe as `a probe attempted more than one request` even
if the caller swallows the refusal. A computed request total above eight raises
`ModelWrappersError("verification request budget exceeded")`; this is not a
global reservation of the budget before sends.

Two identity requests plus at most four generation, one embedding and one
audio request give a ceiling of eight; a complete text-only path uses three.
Capability replies can supply text evidence without an extra text request;
trace/image confirmation reuses its primary reply. There are no verifier
retries, backend retries are zero and internal fan-out is one. Concurrency
defaults to one and is capped at four. Receiver timeouts are capped at 30
seconds or the smaller Endpoint timeout, health at 10. Each probe worker has
a 30-second wall-clock deadline from its start. After expiry, its observer
refuses sends and late results are discarded (`step deadline exceeded`);
probes not yet started are refuted as `not run after a step deadline`.
Already-running probes retain their own deadlines. Workers are daemon threads
and are joined when complete; abandoned workers block neither verifier return
nor process exit. This does not cancel threads or requests. Identity requests
are outside the worker deadline, and read timeouts bound individual operations,
not the whole call. Verification does not measure context
capacity, quality, throughput, latency or undeclared capabilities.

With the adopted declarations, qwen plans identity plus structured/JSON/thinking
checks (five requests on a complete path); gemma adds attachments (six).
Whisper and embed each plan identity plus their one modality probe (three).
Text evidence is reused; trace reuses thinking and image reuses attachments.

Reports include identities, label, start time, wrapper version, declared
server version, step outcomes/routes/errors, confirmed/refuted items,
`requests_total`, `requests_by_kind`, `budget=8`, `backend_retries=0` and
`ok`. Success requires identity and every declared item confirmed.
`verify_profile` does not discover the server version; it reports the declared
version. Reports do not store raw replies.

### Configuration inventory

These settings configure opt-in package utilities; they are not test gates.

| Setting | Reader and purpose |
| --- | --- |
| `LOCALAI_URL_QWEN`, `LOCALAI_URL_GEMMA`, `LOCALAI_URL_WHISPER`, `LOCALAI_URL_EMBED` | `Endpoint.localai` overrides the corresponding preset address. |
| `LOCALAI_CA_FILE` | `Endpoint.localai` and `modelrouter.wake` use this setting to override the preset CA path. |
| `MODELROUTER_PROFILES` | `modelrouter.profiles.load_profiles` selects an override registry only when nonempty and no explicit path is supplied; explicit `path=""` remains an error. |
| `MODELROUTER_ROUTING_POLICY` | `modelrouter.routing.load_policy` uses this setting for an override policy file only when nonempty and no explicit path is supplied; explicit `--policy` or `path` takes precedence. |
| `MODELROUTER_TIER_POLICY` | `modelrouter.routing.tiers.load_tier_policy` uses this setting for an override tier policy only when nonempty and no explicit path is supplied; see the [tier routing contract](docs/dev/2026-11-28_tier_routing_contract.md). |
| `MODELROUTER_STATE_DIR` | The tier commands' state store; otherwise `${XDG_STATE_HOME:-$HOME/.local/state}/modelrouter`. A set value that is empty or not a clean absolute path is refused; an empty value does not fall back to the default. |
| `MODELROUTER_WAKE` | `modelrouter.wake` disables wake for `0`, `off`, `false` or `no`, case-insensitively. |
| `AI_SERVER_PLUG` | `modelrouter.wake` reads the operator's installation setting; no value is supplied by the package. See the [operator guide](docs/ops/ai_server_wake.md). |
| `~/.config/ai-server-wake.json` | Optional wake configuration file; `enabled: false` disables wake. Without configuration, automatic wake is inert. |

### Client lifecycle

`LLM`, `Embedder` and `Transcriber` offer terminal, idempotent `close` /
`aclose` and synchronous/asynchronous context managers. Entry returns self;
exit closes without suppressing body exceptions. Once closed, operational
calls and context entry raise `ConfigurationError("client is closed")`;
there is no implicit reopening.

For governed clients, sync close releases sync resources and, when no loop
is running, eligible never-bound or closed-loop async resources. With a
running loop, sync close defers async cleanup. Async close awaits current-loop
and eligible deferred resources, then performs sync cleanup. Another live
loop retains ownership; cleanup must run there. Prefer `aclose` on each
owning loop before destroying it. These are sequential-use guarantees,
not a concurrent close/request contract. Dead-loop socket cleanup is best
effort, without a blanket warning-free guarantee. External or ungoverned
backends use available hooks; absent hooks are a no-op, not assured release.

### Explicit CA trust

The following entry points accept the keyword-only parameter
`ca_file: str | os.PathLike[str] | None = None`:

- The vLLM generation constructor, `VLLMBackend.__init__`, receives it
  through `LLM(backend="vllm", ..., ca_file=...)`; `LLM` belongs to
  `modelrouter.generation`.
- The vLLM embedding constructor, `VLLMEmbeddingBackend.__init__`, receives
  it through `Embedder(backend="vllm", ..., ca_file=...)`; `Embedder` belongs
  to `modelrouter.embeddings`.
- The Anthropic generation constructor, `AnthropicBackend.__init__`, receives
  it through `LLM(backend="anthropic", ..., ca_file=...)` and uses the shared
  HTTP builder.
- OpenAI generation through `LLM(backend="openai", ..., ca_file=...)`
  passes it to `OpenAIBackend.__init__`. From 0.30.0, OpenAI embeddings
  through `Embedder(backend="openai", ..., ca_file=...)` accept it too.
- From 0.30.0, Gemini generation and embeddings, through `LLM` and
  `Embedder` with `backend="gemini"`.
- `Transcriber.__init__` in `modelrouter.audio`.
- `probe_health` in `modelrouter.utils.health`.
- `wait_for_server` in `modelrouter.utils.readiness`.
- The existing internal HTTP builder.

Other parameters and defaults are unchanged. Omitting `ca_file` or passing
`None` adds no certificates. This parameter adds no root or utility
export, exception class, core dependency or installation extra. The root now
exports forty-four names: the capability increment adds fifteen for
Endpoint/helpers, profiles/composition/verification and public splitting;
CA support itself added none.

Configure `server_url` as a whole HTTPS base URL, such as
`https://<host>:<port>` or `https://<host>:<port>/v1`, and `ca_path` as the
certificate-file path in caller configuration. The host can be a DNS name
or an IP address covered by the server certificate. The vLLM backends add
`/v1` if absent and do not duplicate a trailing `/v1`. Readiness accepts
either form and probes beneath the root. With `generation_model` also set
by the caller, explicit CA use looks like this:

```python
from modelrouter import LLM

llm = LLM(
    backend="vllm",
    base_url=server_url,
    model=generation_model,
    ca_file=ca_path,
)
```

The certificate file extends system-default trust. A context starts with the
certificates of the system and then loads the file, keeping certificate and
hostname verification. From 0.30.0 it leaves out `SSL_CERT_FILE` and
`SSL_CERT_DIR` for every entry point in this section; put such certificates
into the file. On Windows both variables still count next to `ca_file`. That
context is used by the shared HTTP client and every explicit synchronous or
asynchronous proxy mount; readiness passes it to every urllib `/v1/models`
poll and retry. Without a configured CA, HTTP calls receive no added
`verify` option. From 0.30.0, `wait_for_server` then trusts the
certificates of the system only, as the HTTP clients do. On Windows it still
reads both variables. Explicit proxies, redirect refusal and timeouts on the
shared HTTP transport remain unchanged.

`ca_file` accepts CA certificates or a non-CA server (leaf) certificate issued by a CA.
A file containing only the latter adds that certificate as an extra trust
anchor for itself only. A server presenting exactly that certificate
verifies, subject to hostname verification and the standard library's
other default checks. The file does not confer trust on the leaf's issuer
or on other certificates issued by it. This is not exclusive pinning:
system-default trust remains in effect, and certificates chaining to the
default trust store are still accepted. A certificate that chains to
neither the file nor the default trust store fails verification.

This CA-issued qualification clarifies the documented scope, not TLS
behaviour. Other shapes, including self-signed or CA-flagged server
certificates, are unspecified here.

This uses partial-chain verification in the standard-library default
context, verified on Python 3.14; the package requires Python `>=3.14`.
There is no wrapper setting to turn partial-chain verification on or off.

Direct receivers take `ca_file` explicitly. `Endpoint.localai` reads
`LOCALAI_CA_FILE`; the integration harness separately reads
`MODELROUTER_VLLM_CA_FILE`, as described below. Loading this file affects the
client context, not the machine's system trust store. System-store
installation remains the operator's work.
The proxy-mount guarantee concerns the shared HTTP client's explicit proxy
transports, not unrelated transports or processes; it specifies no
filesystem or container mount layout.

A string or `os.PathLike[str]` naming a valid certificate file is accepted.
Booleans and other unsupported types, empty paths, missing paths,
directories and other non-regular files, unreadable files, and files with
no loadable certificate fail at constructor or call entry with
`ConfigurationError`, before any request. Transcription validates eagerly
even though its client is lazy. The error names `ca_file` and, for a
nonempty path-valued input, the supplied path text. The probe instead
returns `healthy=False` with the diagnostic and sends no request; its
invalid-local-key exception is unchanged. The probe diagnostic is bounded,
so this does not promise full retention of an arbitrarily long path.
These CA outcomes establish no precedence over other invalid arguments.

An untrusted HTTPS certificate or a server-name mismatch results in
`BackendNotAvailable` on the vLLM generation, vLLM embedding and
transcription SDK paths. The probe returns an unhealthy `HealthReport`;
readiness continues polling until its deadline, then raises
`BackendNotAvailable`. There is no HTTP fallback, verification bypass or
retry change that turns a TLS failure into success. The internal HTTP
builder only constructs a client; no direct-client request exception
mapping is specified here. A valid CA file is also accepted with an HTTP
base URL after normal validation, but has no TLS use there and does not
convert the URL to HTTPS.

For direct API-key calls, the caller reads its configured key file at process
start or call time and passes the result as `api_key`. Replacing that file
takes effect on the caller's next invocation when it reads the file again.
Do not embed or log the key. Endpoint instead reads its key path on each
supported mapping/helper invocation. Neither approach reloads credentials
within an existing client.
The CA file has a different lifetime: it is read when a client/context is
built. After replacing it, create a new object to adopt it; there is no
CA hot-reload contract.
