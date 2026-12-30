# Explicit model profiles

For `modelrouter run --tool http`, use `namespace/profile` names in host and user declarations.
Each segment must match `[a-z0-9][a-z0-9_.-]{0,63}`. The whole name must fit in 64 bytes
and cannot resemble a secret. Other registry names cannot be selected by this command.

Import the surface from `modelrouter.profiles`: `ModelProfile`, its nested
value types, `load_declarations`, `load_profiles`, `resolve_profile`, `backend_params` and
`call_params`. Existing façades do not consult this registry. Importing
either this surface or `modelrouter.profiles.resolve` loads no SDK, external
transport dependency or backend. The existing root import already loads
the wrapper's stdlib-only lazy transport utilities; the import test follows
the endpoint test's dependency boundary. Loading metadata never reads endpoint key or CA files and
never writes to the package.

The stdlib `tomllib` loader reads the packaged `profiles/registry.toml`.
No dependency or extra is needed. The wheel includes the registry under
`modelrouter/profiles/`.

## Schema

Every profile value type is a frozen, slotted dataclass. Collections are
snapshotted as tuples, frozensets or read-only mappings. Validation runs
on direct construction and loading and raises `ConfigurationError`.
Profiles holding a thinking block or prefixes are unhashable because their
mappings are read-only views; they are compared by value.
Every profile must have `served_name == endpoint.model`.
Loader errors identify the profile and field without echoing rejected
secret-shaped values; standalone nested construction uses a construction
label because it has no enclosing profile name yet.

`ModelProfile` fields, in order, are `name`, `served_name`, `endpoint`,
`modalities`, `capabilities`, `context_window`, `max_request_tokens`,
`thinking`, `stop_markers`, `embedding_prefix_family`, `embedding_dim`,
`behaviour`, `provenance`, `eligibility`, `verified`.

TOML has one `[[profiles]]` table per entry. Required keys are `name`,
`served_name`, `endpoint`, `modalities`, `capabilities`, `context_window`,
`thinking`, `provenance` and `eligibility`. Behaviour and verification tables
are optional. Unknown keys are rejected at every level. The four aliases
`max_request_tokens`, `stop_markers`, `embedding_prefix_family` and
`embedding_dim` are populated from behaviour by the loader; they are
forbidden as top-level TOML keys. Direct construction must supply matching
values for those aliases and their behaviour declarations.

Modalities are text/image/video/audio/embedding. Capability flags are
`structured_output`, `json_mode`, `thinking`, `reasoning_trace`,
`attachments`, `tool_calls`, `logprobs`, defaulting to false. Image and
attachments must agree; reasoning trace requires thinking. True thinking
and reasoning trace flags are forbidden when thinking mode is none.
True flags require a verification record. Tool calls, logprobs and video are
unverifiable in this release and rejected even with a record.

Provenance requires `checkpoint`, `server_kind`, `declared_at` (ISO date)
and `source`; optional `quantisation` and `server_version` default to None.
Files must use source `declared`. Only synthesised fallback profiles use
`heuristic`. Profiles with only audio and/or embedding modalities may omit
the context window, as may heuristic profiles; declared generation profiles
require it. Eligibility requires
`served_on_host`, `freeze_status` (served/not-served/unknown),
`data_classes_allowed` and `agentic_only`; `remote_authorised` defaults to
false. Declared data classes must be nonempty lowercase slug strings.

`VerificationRecord` requires `at` (ISO-8601 UTC), `wrapper_version`,
`models_reply_sha256` and `report_sha256`, with optional `server_version`.
Digests must be exactly 64 lowercase hex characters. Only the `verified`
table supplies a record; declarations and heuristic results do not imply
verification. Secret-shaped strings are rejected throughout input files.
The identifier positions `name`, `served_name`, `provenance.checkpoint`,
`endpoint.model`, `endpoint.localai`, `endpoint.base_url`, `endpoint.key_env`,
`endpoint.key_origins` and resolution references allow long opaque
identifiers but still reject explicit secret prefixes and `Bearer ` anywhere.
Other strings retain the full secret rule; the two digest fields are separately validated.

Positive integer fields reject bools and non-integers. Request token limits
cannot exceed the context window. The reserved remote class is checked by
`validate_remote_authorised(backend, eligibility)`: authorisation requires
anthropic, not served on host, status not-served, exactly synthetic data,
and agentic-only use. Packaged entries always reject remote authorisation.
Endpoint supports anthropic; anthropic profiles exist only in this override-only
remote-authorised class, which the packaged registry rejects.

## Packaged declarations

| Name | Endpoint identity | Served name | Modality | Thinking |
|---|---|---|---|---|
| localai/qwen | qwen | qwen3.8-27b | text | toggle |
| localai/gemma | gemma | gemma4:26b-a4b-it | image, text | toggle |
| localai/whisper | whisper | whisper-large-v3-turbo | audio | none |
| localai/embed | embed | embeddinggemma:300m | embedding | none |

Endpoints use `{ localai = "identity" }`, resolved by `Endpoint.localai`
at load time. Packaged base URLs follow `LOCALAI_URL_<SERVICE>`
(`QWEN`, `GEMMA`, `WHISPER`, `EMBED`), and the CA path follows
`LOCALAI_CA_FILE`. Qwen and gemma declare context 131072; this is declared
capacity, not a measured maximum. Whisper and embed declare no context window.
No request token guard is declared. Embed declares
family `embeddinggemma` and dimension 768. All other behaviour is absent.
Qwen declares `structured_output`, `json_mode`, `thinking` and
`reasoning_trace`. Gemma declares those flags and `attachments`, with image
input. Whisper and embed declare no capability flags. All four carry a
verification record from a live bootstrap at wrapper 0.18.1 on 2026-10-13.
A record attests only the flags it confirmed. Qwen's bootstrap refuted
attachments and image, so qwen declares text only with attachments false.
Tool-call and logprob flags and video remain unverifiable. The records carry
no server version. New bootstrap fragments record the observed vLLM server
version when `/version` provides one. Re-verify the profiles after any server
change.

Each checkpoint is its served name, server kind is vllm, date is 2026-10-10,
source is declared, and quantisation/server version are absent. Eligibility
is served on host, status served, synthetic data only, agentic-only,
remote-authorised false.

## Loading declarations

`load_declarations(path=None, *, host_path=None)` returns a read-only
`ProfileRegistry`. Each later layer replaces whole entries by name. A
replacement must supply all required tables and the actual served model.

1. The four packaged entries load first.
2. The host file comes from `host_path`, then `MODELROUTER_HOST_PROFILES`,
   then `/etc/modelrouter/profiles.toml`, in order of preference.
3. The user file comes from `path`, then `MODELROUTER_PROFILES`, then
   `.config/modelrouter/profiles.toml` under the account home from the
   password database. Setting `HOME` does not relocate that default.

An explicit `path` also disables host discovery unless you pass `host_path`.
Empty environment settings count as unset. Both default files may be absent.
Files selected by argument or environment must exist. For the host layer,
root or the current user must own the file and its directory. For the
user layer, the current user must own both. These trusted reads reject
symlinks, group or other write access on either object, and nonregular files.
These checks also apply to explicit and environment-selected user files in `load_declarations()`.

### Endpoint settings

Choose at most one of `key_file` and `key_env`. The latter names a variable
matching `[A-Z][A-Z0-9_]{0,63}`. Agent clients reserve `ANTHROPIC_API_KEY`,
`ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, `OPENAI_API_KEY` and
`CODEX_API_KEY`. Neither source is cached. Each key read validates the current
value. Set `key_env` on a LocalAI entry to replace its default key file.

`key_origins` is an array of nonempty origin or pattern strings, stored as
a tuple. It defaults to empty. An invalid pattern grants no coverage.
LocalAI supplies its built-in service origin even when `LOCALAI_URL_<SERVICE>`
changes the destination. `short_lived` defaults to false and marks a URL
that may change. Update such URLs manually. `readiness_timeout_seconds`
defaults to 3.0 and must be finite and positive. Omit the boolean
`readiness_check` to leave the choice to the backend default (`None`).

The optional positive integer `behaviour.generation.max_output_tokens`
sets the output ceiling. Loading fails if the declared `max_new_tokens`
exceeds it. Equality is allowed. Explicit HTTP uses the ceiling as the output budget when neither the caller
nor the profile supplies a budget.

### Temporary routing boundary

`modelrouter run --tool http` uses `load_declarations()`. Routing,
resolution, selection, advice, tier commands and evals still use
`load_profiles()`. They see neither the host nor the default user file.
That loader rejects any table declaring `key_env`, `key_origins` or
`short_lived`, including empty or false settings. Routing, resolution,
selection, advice and tier binding check supplied profiles by value before
key reads or probes. They reject a set `key_env`, a true `short_lived`, or
nonempty `key_origins` unless the tuple exactly matches one of the built-in
LocalAI coverage tuples. Explicit HTTP and profile verification enforce key coverage
on supplied profiles before reading credentials.
Loading declarations alone grants no permission to contact a destination.

## Overrides and resolution

`load_profiles(path=None)` returns a read-only effective `ProfileRegistry`.
An explicit path selects an override file. Otherwise a nonempty
`MODELROUTER_PROFILES` value selects it. An empty selected value or no
environment setting means packaged entries alone. See the
[changelog](../../CHANGES.md) for the 0.21.0 environment fallback.
An explicit `path=""` still raises `ConfigurationError` (override file not readable).
`ProfileRegistry(packaged, overrides)` requires both arguments to be mappings;
otherwise `TypeError` names the argument and received type. Overrides shadow
whole entries by name. They use the same `[[profiles]]` schema and may use
`endpoint = { localai = "qwen", model = "another-name" }` together with
`served_name = "another-name"`, or a full `Endpoint.from_mapping` table containing `base_url`,
`model`, `backend` and optional endpoint fields. Connection keys remain
endpoint metadata, never behaviour. For a complete example copy an entry
from the packaged TOML; an empty override is `profiles = []`.

`resolve_profile(ref, *, profiles=None, endpoint=None)` resolves in order:

1. A ModelProfile object is returned unchanged.
2. An override entry by name.
3. A packaged entry by name.
4. A served name among the packaged namespace's effective entries.
5. Heuristic synthesis, which requires an explicit endpoint.

Step 4 retains exactly the names defined by the packaged file, but uses
their shadowing override values where present. Override-only names are
reachable by name, never by served name. Two packaged-namespace entries
sharing a matching served name are an error. Supply the registry returned
by `load_profiles()` as `profiles=` to retain this distinction. Without an
endpoint an unresolved reference raises an error naming that reference.

Fallback sets name and served name to the reference; preserves the supplied
endpoint (whose model must equal the reference); declares text only, false
capabilities, no verification, no context
capacity, no behaviour, no stops and no embedding metadata. Eligibility is
not served, unknown freeze status, no allowed data classes, agentic-only,
remote-authorised false. Provenance uses the reference checkpoint, endpoint
backend as server kind, synthesis date and source heuristic.

Thinking mode uses these ordered calls to the existing functions in
`generation/_model_capabilities.py`; it does not reproduce their regexes:

| Function result | Mode | Existing treatment motivating the row |
|---|---|---|
| is_qwen3_text_model and qwen3_prefills_thinking true | prefilled | generation/_templating.py:50-53 gates the prefill template on the text family |
| is_gpt_oss_model true | effort | the Ollama backend removed in Phase 2d (generation/_ollama.py:189-197 at 491a1446) mapped levels and rejected disabling |
| gemini_thinking_limits has levels | effort | generation/_gemini.py:266-277 maps thinking_level |
| gemini_thinking_limits has budgets | toggle | generation/_gemini.py:278-295 maps enabled to budget controls; budget models with `can_disable=false` (generation/_model_capabilities.py:156-157) reject disabling in the backend |
| is_deepseek_r1_model true | toggle | the Ollama backend removed in Phase 2d (generation/_ollama.py:105 at 491a1446) identified distill thinking, :205-206 mapped enabled |
| is_gemma4_model true | toggle | generation/_templating.py:48-49 selects on/off templates |
| is_qwen3_text_model true | toggle | generation/_templating.py:50-55 selects on/off templates |
| none of the above | none | generation/_templating.py:56 and generation/_model_capabilities.py:161 return no matching capability |

These are descriptive modes, not verified capability claims. They do not
create a thinking block or change a request on their own.

## Closed mappings and precedence

Each behaviour member defaults to None (stop markers default to `()`). None
means omit the keyword. The mode none/prefilled/toggle/effort is separate
from `behaviour.generation.thinking`. That block permits only ThinkingConfig's
enabled, effort, budget_tokens, include_reasoning and summary keys and is
validated by constructing ThinkingConfig. A mode string is never a block.
Mode none rejects any enabling control: enabled=true, effort other than None/none,
budget_tokens other than None/0, include_reasoning=true, or a set summary.
Disable-only blocks remain allowed. Stop markers are non-empty strings in a
list or tuple; whitespace-only markers are preserved.

| Constructor field | Keyword or disposition |
|---|---|
| generation.route | route; vllm only, auto/chat |
| generation.include_reasoning | include_reasoning; vllm only |
| generation.chat_template | chat_template; vllm or llama_cpp |
| generation.max_concurrency | runner supplies it; never emitted |
| embedding.family | Embedder family |
| embedding.prefixes | Embedder prefixes |
| embedding.request_batch_size | request_batch_size; vllm only |
| audio.chunk_seconds | Transcriber chunk_seconds |
| audio.max_upload_bytes | Transcriber max_upload_bytes |
| audio.language | Transcriber language |

Audio fields require a compatible vllm/openai endpoint. The named receiving
parameters are tested against actual signatures; permissive **kwargs do
not make a keyword supported. Chat templates must be `auto` or a
`ChatTemplateName` value. Audio chunks must be 1..786 seconds, and the upload
limit must fit `44 + chunk_seconds * 32000` bytes, using Transcriber defaults
for absent values. Language rejects CR, LF and NUL.

| Per-call field | Keyword or disposition |
|---|---|
| generation.thinking | thinking_config=ThinkingConfig(**block) |
| generation.stop_markers | stop, when nonempty |
| generation.max_new_tokens | max_new_tokens |
| generation.max_output_tokens | output ceiling, never emitted |
| embedding.dim | vector-length verification guard; never emitted |
| generation.max_request_tokens | runner input guard; never emitted |

`backend_params` returns separate generation, embedding and audio dictionaries,
ready as extra kwargs for endpoint composition helpers. `call_params` returns
a new dictionary of profile call defaults followed by every caller key.
Caller values replace fields wholesale, including None or `stop=()`;
caller `thinking` or `thinking_config` replaces the whole profile thinking
field, so `call_params` omits the profile's `thinking_config` when either
caller key is present. There is no nested merging.
Precedence is caller > profile > backend default.

Embedding task is a per-call choice. Raw produces no prefix even with a
family; explicit task prefixes override family defaults. The private
`_retrieval_inputs` helper prefixes queries then documents using
`resolve_prefix`, returning the combined list and query count. It rejects
totals above the profile request batch size or the vLLM default 64. Submit
that list once with `batch_embed(..., task="raw")`, split vectors by the
count, then compute recall. The later eval runner maps this validation error
to exit 2; this module supplies no runner or exit code.

Validated profile names retain their full identifier in error prefixes, including
long opaque identifiers and names containing `: `. Raw table names and construction
labels still pass through secret sanitization. Re-prefixing preserves the full
reason and avoids duplicating an existing profile prefix. The whisper endpoint
preset defaults to a 600-second timeout; the packaged `localai/whisper` profile
inherits this preset. Other presets retain 120 seconds.
Health and transcription receive a separate connect timeout (default 10 seconds);
transcription caps it at its overall timeout, and health caps it at its effective
request timeout. Readiness and generation/embedding do not receive the connect
timeout.
