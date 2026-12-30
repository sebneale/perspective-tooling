# vLLM serving runbook

> Paths under `tests/`, `evals/`, `docs/audits/` and `docs/import/` belong to the development
> repository and are not in this copy. `MAINTAINER-GATE` names mark live tests that need approval.

**Date:** 2026-07-24 · **Scope:** operating a `vllm serve` OpenAI-compatible server that the
modelrouter vLLM backends (generation + embeddings) talk to — stand-up, sizing, and the
per-upgrade re-validation duty.
**Grounding:** the vLLM backend modules (`generation/_vllm.py`, `embeddings/_vllm.py`) and their
clean-room rebuild obligations. Anything marked *deployment-dependent* must be derived against the
live server — never copied from another deployment or this document.

## 1. Endpoints the client uses

- `POST /v1/completions` — ordinary text generation without typed reasoning. The prompt is
  **self-templated client-side** through the shared registry; `add_special_tokens` is always sent
  explicitly, default `False`, and the rendered prompt is the complete token stream (§3).
- `POST /v1/chat/completions` — selected by explicit `route="chat"`, a requested
  non-legacy/non-disable-only typed `ThinkingConfig`, or media. The server owns chat templating
  and tokenisation; images use OpenAI `image_url` parts. The constructor `include_reasoning`
  option alone does not force chat; `route="chat", include_reasoning=True` requests reasoning
  disclosure, which the server need not return. A typed config's own `include_reasoning` takes
  precedence over the constructor option.
  Typed reasoning maps to `reasoning_effort`, integer `thinking_token_budget`,
  `chat_template_kwargs.enable_thinking` and `include_reasoning`; `budget_tokens="auto"` and an
  explicit backend `chat_template` have no faithful mapping and therefore raise.
- `POST /tokenize` — BOS / special-token verification. The only way to confirm what the model
  actually sees (§3, §9); token-level parity is per-family and can only be confirmed live, so
  matching prompt *strings* is necessary but not sufficient.
- `GET /v1/models` — readiness and model-name check. The backend `model` kwarg must match a listed
  id (`--served-model-name`); polling this is the readiness probe (§8).
- `POST /v1/embeddings` — the `Embedder` vLLM backend. Ordered chunks of `request_batch_size=64`
  by default; async sends at most `max_concurrency=4` chunks concurrently, retrying per chunk.

The client is the `openai` SDK used purely as a typed HTTP client (`[vllm]` extra); no
`vllm`/`torch`/CUDA is installed client-side. The backend targets Completions and Chat Completions,
never Responses (do not point `backend="openai"` at a vLLM server).
`base_url` gets `/v1` auto-appended; the constructor's `api_key` defaults to `None`, and the SDK receives the placeholder `"EMPTY"` when no key is supplied — if the server is launched
with `--api-key`, pass the same value to the backend constructor.

Structured output goes over the wire as OpenAI-standard `response_format` on the endpoint selected
for the call. vLLM 0.24 ignored historical `guided_json` on Completions but honored
`response_format`; revalidate both endpoint shapes after every upgrade (§9).

On an engine with a reasoning parser enabled, structured-output enforcement depends on the
parser recognising that reasoning has ended. The source-derived explanation is that vLLM's
structured-output manager starts enforcing the grammar only after reasoning end is recognised
in the prompt or output. Two portable recommended paths give enforced structured output: chat completions with
server-owned templating, or text completions whose rendered template closes reasoning, such as
the wrapper's `auto` OFF templates for Qwen 3 and Gemma 4. Qwen's `qwen3` renderer ends with an
empty, closed `<think>\n\n</think>\n\n` block; Gemma 4's larger variants use the empty
thought-channel suppression template. Under the `qwen3` parser, a bare completion prompt is
not recognised as having ended reasoning, so structured output is not enforced there. The
Gemma 4 engine (`gemma4` parser) enforced it on bare completions in the earlier probe. Whether
a bare prompt counts as reasoning-ended depends on the served parser; recheck this per parser (§9).

**Selecting a chat template does not switch this wrapper to the chat endpoint.** Chat is used
for explicit `route="chat"`, attachments, or requested typed `ThinkingConfig` that is neither
legacy nor disable-only. Constructor `include_reasoning` alone does not select chat; everything
else is a self-templated `/v1/completions` request (`modelrouter/generation/_vllm.py:538–605`).
A template can therefore enable constrained decoding while the request remains a text completion.

Gemma 4 has exact ON/OFF control but no separate effort or thinking-token budget: E2B/E4B use the
base OFF prompt, while 12B/26B-A4B/31B use the empty thought-channel suppression prompt; ON starts
with `<|think|>` for every size. `max_new_tokens` covers thought plus answer. For non-Gemma models,
verify every requested effort/budget against the served parser and inspect the separate reasoning field.

## 2. Sizing `--max-model-len`

Context length is fixed at launch. The façade's `num_ctx` hint **raises `ConfigurationError`
client-side** on the vLLM backend — callers must drop `num_ctx` and set
`--max-model-len` at serve time instead. There is no per-request override.

Budget = worst-case **rendered** prompt tokens + `max_new_tokens` headroom:

- Prompt side: tokenise a worst-case *rendered* prompt via `POST /tokenize` (template markup and
  the system turn count; the raw caller string undercounts). Deployment-dependent — derive it.
- Output side: whatever callers pass as `max_new_tokens` (façade default 256; schema-constrained
  generations routinely need more — size for the real caller budget, not the default).
- An over-budget request fails server-side as a deterministic 4xx → `BackendError`, never
  retried. Prefer that failure loud at canary time (§8) over discovering it mid-campaign.

Do not set it larger than the workload needs: every admitted sequence reserves KV cache up to
`--max-model-len`, so an oversized value directly shrinks concurrent capacity (§4).

## 3. Quantization formats and tokenizer caveats

Formats in fleet use on record: **compressed-tensors w4a16** ("w4a16-ct") and **FP8** (the
qwen3.5-27B FP8 TP=2 deployment; source-project record, not imported). Two caveat classes:

**BOS / `add_special_tokens` interplay.** `/v1/completions` tokenises with
`add_special_tokens=True` by default, so vLLM would prepend the tokenizer BOS on top of the
self-rendered prompt. Several built-in templates already emit a literal BOS (`gemma4`,
`llama3`/`llama3-official`, `glm`, `deepseek`) — an added BOS there is a **double BOS** and a
silent quality hit, hence the backend default `add_special_tokens=False`. Two families delegate
BOS to the runtime and need the opposite setting: **Gemma 3** (the `gemma` renderer deliberately
omits `<bos>`) and **Mistral** (`[INST]…[/INST]` with no `<s>`) — buckets for either must set
`add_special_tokens=True` (the constructor warns when the resolved template needs it).

**BOS-inert exports.** Setting the flag is not enough: some quantized exports ship tokenizer
configs that never prepend BOS regardless of `add_special_tokens` — observed live 2026-07-04 on a
w4a16-ct export, where `add_special_tokens=True` added nothing (T3 finding). In that case only a
template that emits a literal BOS can supply it. **Verify per export, per deployment**, via the
Appendix C BOS matrix: `POST /tokenize` with the family's rendered prompt and
`add_special_tokens` false/true; assert the first-token-id BOS rule for that family.

**Frequency penalty.** The generation backend accepts an optional constructor
`frequency_penalty` and sends it as the native top-level OpenAI Completions field on every text
and vision request. A controlled twelve-prompt canary at `0.3` reduced
length-truncated structured responses from 9/12 to 1/12. Treat that as deployment evidence, not
a universal default: preserve the chosen value in workload provenance, then gate full-corpus
truncation and output balance before promotion.

Quantisation is also a **structured-output variable**, not just a quality knob: run the
guided-JSON canary (§8) per *export*, never per family.

## 4. `--gpu-memory-utilization`

vLLM pre-allocates the given fraction of VRAM for weights + activations + KV cache at startup;
the KV cache gets whatever remains after weights, and its size caps how many sequences decode
concurrently. Both numbers are deployment-dependent — read them from the startup log (vLLM
prints the free-memory profile and the allocated KV block count), don't estimate.

- **Too high:** CUDA OOM at startup, or engine aborts under load once activations spike. Leave
  explicit headroom when the GPU is shared with any other process — another process growing its
  footprint after vLLM starts is an OOM the startup profile could not see.
- **Too low:** the server starts fine but the KV cache is tiny; requests queue instead of
  running. The failure is silent on the server and shows up client-side as latency.
- **Queued requests count toward client HTTP timeouts** — the fleet lesson from
  the source-project fleet record (not imported; item 4), where queue-time at phase boundaries
  breached 900 s budgets that decode alone never would. The wrappers' `timeout_seconds` covers
  time-in-queue plus decode, and the generation backend fans out at `max_concurrency` (default
  16): if server concurrency is below the fan-out, tail requests wait. Budget `timeout_seconds`
  for queue + decode at your measured throughput, or lower the client fan-out to match.

## 5. `--enforce-eager` vs compiled execution

By default vLLM compiles the model at startup (torch.compile / CUDA graph capture). Compilation
needs a working build toolchain on the serving host — notably **`ninja` on `PATH`**; a missing
toolchain fails startup at the compile step with errors that look like model problems but are
host problems. `--enforce-eager` skips compilation entirely.

Trade: eager = fast, toolchain-independent startup, lower steady-state throughput; compiled =
slow startup, higher throughput. Use eager for short-lived/dev servers and while bisecting
startup failures; use compiled execution for any long-running campaign server. The throughput
delta is deployment-dependent — measure both configurations on the real workload before
committing a long run. Corollary: two servers that are supposed to be comparable (e.g. a gen
server and a validate server of the same family) must run **aligned serve flags** — an
eager/compiled or caching-flag mismatch between them shows up as a mysterious per-stage
throughput gap, not as an error.

## 6. Tensor-parallel vs single-GPU

TP pays when the model (weights + a workload-sized KV cache, §4) does not fit one GPU, or when a
fitting model needs more aggregate KV/throughput. Otherwise prefer single-GPU: TP adds
interconnect cost per layer (§7) and a numerics caveat that is easy to trip on:

**TP=2 FP8 numerics are not double-run deterministic** (T3, first Appendix C pass, 2026-07-04):
under TP=2 FP8, plain `top_k=1` double-runs tie-flip — greedy decoding is *not* bit-reproducible
run-to-run. The integration `top_k` canary had to be recalibrated to a **seeded discriminator**
for exactly this reason. Operational rules that follow:

- Never gate a health check on "same prompt twice → identical text" under TP; use the seeded
  canary form (fixed `seed`, discriminating prompt) from the integration suite.
- Determinism claims made on a single-GPU server must be re-validated after a move to TP — the
  serve topology is part of the reproducibility contract.

The qwen3.5-27B FP8 TP=2 deployment passed the full pack (qwen suite 9/9) *after* that
recalibration — the topology is fine to run; the checks just have to be written for it.

## 7. Multi-GPU without NVLink

vLLM's fast TP path (custom all-reduce) requires GPU P2P; without NVLink, P2P may be unavailable
and vLLM falls back to NCCL over PCIe — functional, but the per-layer all-reduce cost rises and
TP throughput scales worse. Check before committing to a TP topology:

- `nvidia-smi topo -m` — shows the inter-GPU link class (NV# vs PIX/PHB/SYS).
- The vLLM startup log states whether custom all-reduce / P2P is in use or disabled.

If the startup log shows the NCCL fallback, benchmark TP against single-GPU (with a smaller
quant of the same family if needed to fit) before assuming TP wins — on PCIe-only boxes the
fallback can eat the TP gain. Deployment-dependent; measure, don't assume.

## 8. Readiness and smoke

The first transport classification test examines only the raised exception's own `TimeoutError`
type or a class name containing `Timeout`: it maps to retried `BackendTimeout`, a `BackendError`
subclass. A timeout found only in cause/context does not trigger this test; a connection-named
exception caused only by a timeout maps immediately to `BackendNotAvailable`. Otherwise,
a transient response-read failure involving `httpx2.ReadError` or `httpx2.RemoteProtocolError`,
including either in an exception's cause/context chains, is classified as `BackendError` and
retried through `request_retries` with full-jitter backoff. A connection error without that
response-read branch, including an initial connection or DNS failure, raises
`BackendNotAvailable` immediately. Fleet scripts that start servers on demand must therefore
still front them with a preflight. The same bounded policy applies to synchronous/asynchronous
text and vision requests; the SDK's own retries remain disabled.

- **Readiness:** poll `GET {base}/v1/models` until it answers 200 **and** lists the expected
  `--served-model-name`. A listening port is not readiness — the model load happens after bind.
- **Smoke (guided-JSON canary, Appendix C item 3):** `generate_json` with a
  `{"answer": {"const": "XJ-7"}}`-style const schema — assert the const round-trips (not merely
  *some* JSON: an unguessable const is what distinguishes an enforced schema from organic JSON)
  and that raw output starts with `{`. Then a deliberately uncompilable schema → expect
  `BackendError` (HTTP 400). Passing both proves `response_format` is honoured and the
  silent-ignore class (§1) is absent.

Both helpers have been available since 0.11.0. Import them from `modelrouter.utils.readiness`.
`wait_for_server(base_url, timeout=..., interval=..., api_key=...)` takes an optional API key,
polls `/v1/models`, returns the string model IDs from its `data` list and raises
`BackendNotAvailable` on deadline. `smoke_guided_json(llm)` runs the canary above and raises
`BackendError` on mismatch or unconstrained output. The prompt never mentions the const,
so a pass proves constrained decoding. The env-gated integration suite remains the fuller
smoke. This live gate requires
`MODELROUTER_VLLM_CHAT_TEMPLATE=auto`; the harness passes `chat_template=None` when it is unset.
`MODELROUTER_VLLM_API_KEY` is read by both the generation fixture and the readiness check
(`tests/generation_integration_vllm.py:33–49,153–162`; `api_key=` at :47 and :158). Load it
inside a subshell from the deployment's key file with tracing off; never echo it or pass it as a
command-line argument.
Replace the placeholders below for each engine; keep the key in the subshell environment:

~~~shell
(
  set +x
  export MODELROUTER_VLLM_BASE_URL="http://<server>:<port>"  # /v1 appended automatically
  export MODELROUTER_VLLM_MODEL="<served-model-name>"
  export MODELROUTER_VLLM_CHAT_TEMPLATE=auto
  export MODELROUTER_VLLM_API_KEY="$(cat '<deployment-key-file>')"
  export MODELROUTER_VLLM_ADD_SPECIAL_TOKENS=0
  export MODELROUTER_VLLM_TIMEOUT_SECONDS=60
  export MODELROUTER_VLLM_REQUEST_RETRIES=2
  python - <<'PY'
import os
from modelrouter.utils.readiness import wait_for_server

models = wait_for_server(
    os.environ["MODELROUTER_VLLM_BASE_URL"], timeout=30.0, interval=1.0,
    api_key=os.getenv("MODELROUTER_VLLM_API_KEY") or None,
)
assert os.environ["MODELROUTER_VLLM_MODEL"] in models
PY
  pytest tests/generation_integration_vllm.py
)
~~~

The special-token setting above is the accepted Qwen 3 / Gemma 4 gate setting; Gemma 3 / Mistral
require the family-specific setting in §3.

In 0.18.0, `tests/generation_integration_vllm.py` had no CA setting. Version 0.18.1 added
`PBAWRAPPER_VLLM_CA_FILE`. In 0.21.0, the primary name is `MODELROUTER_VLLM_CA_FILE`.
A non-empty value is forwarded unchanged as `ca_file` to the `LLM`
it builds and to the readiness wait; unset or empty omits the keyword. An explicit `_live_llm`
`ca_file` argument, including `None`, takes precedence only for its LLM, not the separate
readiness call. The URL/model gates are unchanged: a CA setting alone runs nothing. The
self-contained check below also supports endpoints needing an explicit CA file.
The CA file adds to default trust and does not replace it. This example is not a way to
disable certificate or hostname verification. Replace the placeholders in the subshell;
the Python check reads the CA path and key-file path from its environment and reads the key
from that file without printing it. Pass the CA explicitly to readiness and the LLM constructor.
`modelrouter` itself reads neither `MODELROUTER_VLLM_CA_FILE` nor `MODELROUTER_VLLM_KEY_FILE`.
The integration suite reads the CA variable; `MODELROUTER_VLLM_KEY_FILE` remains this example's own.

~~~shell
(
  set +x
  export MODELROUTER_VLLM_BASE_URL="https://<server>:<port>"
  export MODELROUTER_VLLM_MODEL="<served-model-name>"
  export MODELROUTER_VLLM_CA_FILE="<ca-file>"
  export MODELROUTER_VLLM_KEY_FILE="<deployment-key-file>"
  python - <<'PY'
import os
from pathlib import Path
from modelrouter import LLM
from modelrouter.utils.readiness import wait_for_server

base_url = os.environ["MODELROUTER_VLLM_BASE_URL"]
model = os.environ["MODELROUTER_VLLM_MODEL"]
ca_file = os.environ["MODELROUTER_VLLM_CA_FILE"]
api_key = Path(os.environ["MODELROUTER_VLLM_KEY_FILE"]).read_text().strip()
models = wait_for_server(
    base_url, timeout=30.0, interval=1.0, api_key=api_key, ca_file=ca_file,
)
assert model in models
llm = LLM(
    backend="vllm", base_url=base_url, model=model, api_key=api_key, ca_file=ca_file,
    route="chat",
)
assert llm.generate("Say hello.", temperature=0.0, max_new_tokens=16).strip()
PY
)
~~~

An untrusted certificate or a server-name mismatch does not produce a TLS-specific error from
readiness: it keeps polling until its deadline, then raises `BackendNotAvailable`, the same
outcome as a server that is not up.

## 9. Per-upgrade checklist

vLLM silently ignores unknown request fields — the mechanism behind the historical `guided_json`
bug — and its structured-output field surface has changed across versions. **After every server
upgrade** (vLLM version, model export, or serve-flag change), before production traffic:

1. **`response_format` honoured / `guided_json`-ignored re-check:** run the guided-JSON canary
   (`test_response_format_round_trip` — the unguessable const) and the bad-schema 400 arm (§8).
   Set `MODELROUTER_VLLM_CHAT_TEMPLATE=auto` or an explicit reasoning-closing template for text
   completions. Recheck the served reasoning parser and its recognition of reasoning end in the
   rendered prompt; verify chat and templated completions separately. A canary that returns
   organic JSON instead of the const may indicate a field-mapping or reasoning-parser problem:
   stop, and re-validate both against the new server version.
2. **BOS matrix:** `POST /tokenize` per served family, `add_special_tokens` false/true, assert
   the first-token-id rule (§3) — quantized exports can silently change BOS behaviour between
   pulls of "the same" model.
3. **Seeded determinism + silently-ignorable fields (Appendix C item 4):** two identical seeded
   calls → identical text; server-side `stop` honoured under `json_mode=True` (façade truncation
   is off there); bare `json_mode` → bare JSON, no fence. Under TP, seeded form only (§6).
4. **Full pack:** `pytest tests/generation_integration_vllm.py` (env as in §8), then the remaining
   Appendix C items when the change was major.

First full pass on record: 2026-07-04 against vLLM 0.24 TP=2 (source-project record, not imported) — qwen 9/9, gemma4
canary 7/7, loop-affinity + post-`aclose` rebuild PASS, BOS matrix PASS with the w4a16-ct
BOS-inert finding. Open rows there (llama3/glm/deepseek/mistral BOS) become due the day such a
model is served.

Full generation pass on record: 2026-10-03 against vLLM 0.30 with reasoning parsers enabled on
both engines, wrapper 0.15.0 at `515511d0f720796a8d15981c806f8f2bae964ae7`, and the §8 environment
with `CHAT_TEMPLATE=auto` — Qwen 3.8 27B (`qwen3.8-27b`, `qwen3` parser) 11/11; Gemma 4 26B-A4B
(`gemma4:26b-a4b-it`, Gemma 4 parser) 11/11. A direct Qwen `/v1/completions` probe with the
`auto`-rendered `qwen3` prompt enforced both `response_format` (`json_schema`) and native
`structured_outputs` (`{"json": schema}`): the `QT-42` const object was exact, finish reason
`stop`, 16 tokens, at temperature 0, `max_tokens=64`, `add_special_tokens=false`.

**Source inference:** a prompt that closes reasoning lets the structured-output manager enforce
the grammar from the first output token. Under the `qwen3` parser, a bare completion prompt
is not recognised as having ended reasoning, so structured output is not enforced there.
Whether a bare prompt counts as reasoning-ended depends on the served parser, which is why
§9 rechecks it per parser. This mechanism is source-derived, not separately proven live; the
tested results above establish enforcement for the recorded templates and engines, and the
earlier probe recorded enforcement on bare completions as well as chat for Gemma 4
(`gemma4` parser).

**Remaining limitations:** template unset/`None` in the harness means a bare completion prompt
on a reasoning-parser engine, where structured output was not enforced in the earlier Qwen
run. That run failed three structured-output tests and its bare-completion probe ignored both
directive shapes, while chat completions enforced them. Thinking-ON completion templates
(`qwen3-think`, `qwen3-think-prefill`) and Gemma thinking-ON under structured output remain
untested. The earlier Gemma JSON-constrained stop-test degeneration did not recur under `auto`,
but its cause is unknown. The embedding suite was not tested because no embedding endpoint
was served. The recorded pass used the existing server configuration; no service change was made.
