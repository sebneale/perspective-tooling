# Guarded ai-server wake

## Configuration and trust

Wake is opt-in. Set `AI_SERVER_PLUG` to the installation's bare host or IPv4
address, or put that value in the `plug` field of
`~/.config/ai-server-wake.json`. The environment value takes precedence.
There is no supplied address. Schemes, paths and malformed values are rejected.
The file is cached for 60 seconds; unknown fields are ignored and
`enabled: false` disables wake. No configuration leaves clients on their
ordinary failure path.

Wake reads `.config/ai-server-wake.json` under the home directory in the account
database; `HOME` is ignored. For the wake file, `~` means that directory. The
default CA path below follows `HOME` instead. If `~/.config` exists, it must
belong to the running user and must not be group- or other-writable. This
applies even when there is no wake file. The file must be a regular file of at
most 1 MiB, belong to the running user and not be group- or other-writable.
No component of the path may be a symbolic link. Because the file can hold
the plug password, give it mode `600`. From 0.29.0 a file with a password that
group or others can open is refused. With umask `0002`, a program can
create `~/.config` group-writable; correct it with `chmod go-w ~/.config`, or
with the full path if `HOME` points elsewhere.

If the directory or the file fails these checks, wake is disabled, even when
`AI_SERVER_PLUG` supplies the plug host. Library clients give no message: client
builds install no wake mount and requests take their ordinary failure path.

After any change to the file or the directory, run
`python -m modelrouter.wake --check --data-class synthetic` for a synthetic check.
It reports `configuration-error` and exits
2 if either fails, and it cannot send a wake signal. An unusable CA file or key
file gives the same message. While `MODELROUTER_WAKE` is off, `--check` does not
read the wake file. Do not leave out `--check`: the bare command can report a
running service as up without reading the file, and it can wake a sleeping
server.

A result other than `configuration-error` does not show that wake is on. With
no plug host, a misspelled field name or `enabled: false`, `--check` prints the
same text as with a good file. To see whether wake is on, read `configured` in
the output of `python -m modelrouter.wake --status --json --data-class synthetic`. That command also
reads the plug, but it cannot send a wake signal.

An optional JSON `password` enables Shelly Gen2 digest authentication as
`admin` for the JSON `plug` host. Omit it, set it to null, or use an empty
string for unauthenticated operation. An environment override selecting another
host gets no credentials. Changing the host or password stops a flight before it sends.
A real-plug check is optional under G-LIVE.

`MODELROUTER_WAKE=off` is the environment switch: it disables mounting and
future wake decisions. The values `0`, `false` and `no` do the same,
case-insensitively. In the file, `enabled: false` also disables wake. The legacy
`PBAWRAPPER_WAKE` name is no longer read, so setting only that name does not
disable wake.
Wake decisions recheck the switch, including before signalling.
Configuration arriving after client construction requires rebuilding the
client so it can install the mount.

The CLI resolves each built-in origin from the effective profile declarations.
By default, wake reads the selected profile's declared key. The packaged
profiles declare `~/.config/ai-keys/agents.key`. If the key is unreadable,
wake reports `configuration-error` and exits 2.
It prefers `localai/<service>` when that profile still names the origin. A moved
profile's key and CA stay with its new origin. If no declaration remains, wake
checks health alone. If several declarations differ in key source or coverage
and the preferred profile is absent or moved, authenticated wake refuses with
`origin-key-ambiguous`. Only the selected target can receive a bearer. Peers
use their own CA and unauthenticated health checks.

Keep keys out of command lines and logs. For one service, `--key-file PATH`
must resolve to a declared key file whose declaration covers the built-in
origin in `key_origins`. Undeclared paths, uncovered keys and keyed HTTP
outside loopback are refused for this override. `--ca-file PATH` replaces
only the selected service's CA. Either override with `--service all` is
refused. These override refusals report `wake-override-uncovered`.

Wake uses the override, then the declared CA, then `LOCALAI_CA_FILE`, then
`~/.config/ai-keys/ai-server-ca.crt`. A declaration at a built-in origin
without `ca_file` therefore uses the LocalAI fallback for wake. Inference
uses system trust alone in that case. Direct library calls without a resolver
use the supplied key and CA arguments and retain the LocalAI CA fallback.
CA trust adds to the system store.
Missing or unusable CA files raise `ConfigurationError`; there is no silent
fallback to system trust. Unreadable key files and malformed configuration also
raise `ConfigurationError`. Explicit observations ignore proxy environment
variables, refuse redirects and send a bearer only to the HTTPS service.

## Commands and readiness

```text
modelrouter wake --data-class CLASS [--data-class CLASS ...] [--check | --status [--json]]
    [--service qwen|gemma|whisper|embed|all]
    [--timeout 480] [--key-file PATH] [--ca-file PATH] [--quiet]
```

`python -m modelrouter.wake` accepts the same arguments. Declare every known
class. Missing classes give `data class missing`. Only ordinary classes on
loopback can bypass file approval. `unscreened` always requires approval.
Use schema 2 in the account's `run-approvals.toml` with the destination
`http/localai/<service>`, its built-in origin and every declared class.
Full wake also needs coverage of all three peer origins for those classes.
An uncovered peer gives `wake origin not covered`. Read-only modes clear
only the selected destinations. With `all`, every service must qualify
before any credential read or contact. Clearance and resolver refusals
give `configuration-error` and exit 2. In status JSON a preflight refusal
has an empty `services` array and top-level `failure`, `reason` and `exit`.

The preflight refusal reasons are grouped by what to check.

| Check | Printed reasons |
| --- | --- |
| Class arguments and approval | `data class missing`, `data class invalid`, `data class not listed` |
| Approvals file | `no approvals file`, `approvals unusable`, `destination not listed` |
| Target and peer origins | `origin not valid`, `origin not covered`, `wake origin not covered` |
| Profile declarations | `declarations-unreadable`, `origin-ca-conflict`, `origin-key-ambiguous` |
| Declared key and overrides | `key origin not covered`, `key requires https`, `wake-override-uncovered` |

The default service is gemma. The default mode waits for readiness and can send
a guarded wake signal. One invocation sends at most one signal. `--check`
contacts only the service's health and, with a key, models endpoints.
`--status` calls the read-only
status API, then checks models if health is up and a key was supplied. Its text
reports service readiness or failure and appends `; plug auth failed` if
the plug refuses authentication. SSH and plug readings appear in
`--status --json`. Neither mode can signal.
The two modes are mutually exclusive; `--json` is valid only with `--status`.
Option abbreviations are rejected.

`--timeout` must be finite and positive. It controls only the wake wait.
In check and status modes, HTTP observations and status SSH reads use their
3 s defaults. A status plug read and its digest retry share a 5 s budget.
Both modes report observed service readiness even with no plug configuration
or with wake disabled. Under `MODELROUTER_WAKE=off`, `configured` reads false
even when a plug is configured. An unreachable plug gives null plug readings
in status JSON. The `plug_error` field defaults to null and reads
`plug-auth-failed` on authentication failure. Health and optional models determine
the exit code independently of these plug observations.
A default-mode timeout below about 33 s cannot reach a signal and exits 1
when readiness is not reached; this says nothing about whether the server can wake.

Readiness is per service: qwen on 8440, gemma on 8441, whisper on 8442 and embed
on 8443. All four use `/health` followed by `/v1/models` when a key is supplied.
Health must answer 200. Without a key, readiness is `health` and text says
`authentication not checked`. With a key, models 200 gives readiness `models`;
401 or 403 means authentication failed, never authenticated readiness. Other
models responses mean down in the read-only modes; the default mode waits
within its deadline. Health-only success does not prove authenticated inference
readiness. In the live cold boot, no gap between models readiness and real
answers was seen at 3 s sampling; shorter gaps are not excluded.

Exit codes are 0 for up, 1 for timeout or observed down, and 2 for configuration,
authentication, refusal or other wake errors (including disabled and
not-configured). Interrupt exits 130. Argument errors also exit 2 without signalling. With
`--service all`, services are visited in the fixed order above, and the worst
exit wins: 2 over 1 over 0. After a machine-level failure, remaining services
report the same reason and exit class at once. Per-port failures do not stop
later services from waiting and reporting. Default-mode calls share one timeout
budget. Once it is exhausted, remaining services are reported as timed out
without another wake call, unless a machine-level failure is already known.
A later invocation, or a library waiter past B, can signal again only after
all the state checks and guards pass.

Text prints one result line per service to stdout. Progress goes to stderr
unless `--quiet`; quiet still prints results. A confirmed or uncertain send prints
`signal sent`. Readiness while the signal RPC is outstanding prints
`signal sent (outcome pending)`. A rejected signal prints
`signal rejected (plug-auth-failed)`. Before the signal is sent, a terminal
401 on a plug read reports `plug-auth-failed`. Once the switch command is sent,
a 401 on a subsequent plug read gives no observation and the wait continues
(provisional D-mrexec-1). Rejected and uncertain attempts count for cooldown and
the signal is never retried in that flight. Status JSON prints exactly one
object containing `services` and `exit`, even for one service. Each entry has
`service`, `port`, `health`, `ssh`, `plug_output`, `plug_power_w`, `timer_active`,
`plug_error`, `configured`, `readiness`, `authentication_checked`, `failure` and `exit`.
Unavailable plug and HTTP observations are null. Authentication is marked
checked only when models was asked with a key and answered 200, 401 or 403. Read-only reports have
no signalling field. Output contains no keys, bearer headers or plug address.

### Standalone destination status

`modelrouter status --data-class synthetic --destination http/localai/gemma --json`
checks declared model readiness without waking, sending a task or writing a
receipt. Repeat either option for more classes or destinations. Omitting
`--destination` selects all four LocalAI profiles. All destinations must
clear the gate first. Each check uses its profile's key, CA and readiness
timeout within the shared `--timeout` budget (10 seconds by default).
Exit 0 means all ready, 3 means unavailable or timed out, 2 means usage,
configuration or refusal, and 130 means interrupted.

## What client users see

A client from the default build (no explicit proxy) can hold a POST to an
ai-server port for up to the wake deadline, normally 480 s. Only a connection
failure on an eligible HTTPS POST with a finite, repeatable body starts wake
handling. A connection failure on any other body surfaces as an ordinary
connection error. A matching POST, including one with a non-repeatable body,
is also held before it is sent while a wake started in this process is in
progress or the recent-signal window below is open. TLS failures, read/write
errors and partial streams do not start wake handling. A request with the
extension `modelrouter_wake: False` opts out of the wake path. The legacy
extension `pbawrapper_wake: False` also opts out, even if both keys are present.
Proxy clients have no wake mount. Other origins retain their existing transports.

Each caller waits for its own service using its own credentials and deadline;
callers share the physical coordinator. A held request has not yet been sent.
After a qualifying connection failure, the request has at most one resend.
There is no loading-response replay: an unproven 502 or 503 follows existing
error handling. A late caller from another machine, or during a hand-run boot,
may miss the local coordinator and signal epoch. Such callers should call
`modelrouter.wake.ensure_up` first. The boot window B is **330 s**, set by the maintainer.
The slowest readiness across the two measured cold boots was the embedding
service's health endpoint, 195.2 s after the signal in the earlier boot, which
checked health only. Adding a 120 s margin gives 315.2 s;
the former 315 s bound missed that sum, so B was raised to 330 s.
The coordinator deadline is B plus 60 s, or 390 s; the default waiter deadline
remains 480 s. Arrival after B during
an unusually slow boot can also miss the hold.

`WakeRefused` and `WakeTimeout` can reach backend callers. Their unchanged
propagation was tested through the installed `openai` SDK only. The project
sets no upper bound on that SDK; a later version that wraps transport exceptions
could turn these into generic `BackendNotAvailable`. Safety does not change.
A plain `WakeError` can reach them too, and its passage through that SDK has no
test of its own.
Each async waiter takes a thread from the event loop's default executor for each
poll and sleeps without one between polls. Many concurrent waiters share that
pool with other `to_thread` users; this capacity has not been measured.

The eval runner's outer per-request `asyncio.timeout` at `evals/runner.py:841`
can expire during a wake. The coordinator continues and a later call joins it.
A caller with a short deadline runs `ensure_up` first, before entering that
deadline. The runner itself is unchanged.

## Measured behaviour

One live run on one host, from a cold shutdown, sent one guarded signal
43.75 s after the cold request. Both the wrapper log and an independent read-only
plug observer saw one signal; the plug restored mains with its 8 s timer.
Five callers each sent one POST, only after their own port was ready, and all
received HTTP 200. From the signal to the first real answer, Gemma took
150.05 s, Whisper 173.57 s, Qwen 179.62 s and embedding 194.74 s. These times
come from this run, not from the earlier boot that gave the 195.2 s health
reading. Qwen had two callers, including one arriving while the proxy listened
but health returned 502.
Health and models returned 200 in the same 3 s sampling tick on every port;
no POST after readiness failed. This does not exclude a readiness gap shorter
than 3 s. Progress logs were 28.6 to 34.8 s apart, against a nominal 30 s.

The HTTP client's boot log recorded 58 "No route to host" failures taking
0.06 to 3.07 s (median 2.14 s), five connect timeouts at its 3 s timeout, and
four "Connection refused" failures taking 0.002 to 1.12 s. The wake module's
own 1 s probes were not timed separately.

Only two cold boots have been measured: this live run and an earlier health-only
measurement. The earlier health times were within about 2.3 s on each port,
but it did not measure first real answers. Late arrival from another machine,
a second process on the same machine and fake-plug refusal cases were not
tested live; refusal cases rest on tests. Callers using a different local
cache directory on one machine share neither the epoch nor its lock, and there
is no atomic exclusion across machines. Firmware behaviour for a second plug
command racing this one is unmeasured. The conditional loading-response path
was not built or exercised, and no loading-response replay exists. Exception
propagation was tested through the installed `openai` SDK only. These results
make no claim about consumers and do not change consumer pins. Agents never
switch a plug on.

The recent-signal window is B, now 330 s: both the process state and the on-disk
epoch withhold another signal during that window. The same window holds an
eligible POST behind its own port's readiness, even after the wake has ended.
While held, a POST is not sent and does not start a wake. If its port stays
down, the hold ends in one of these ways. With SSH answering and another
service healthy, it fails with a plain `WakeError`, reason `service-down`,
after about 120 s in that state. If it is attached to a wake in progress in
this process and that wake fails, it fails with that wake's error. A TLS
failure while polling its own port fails it with a plain `WakeError`, reason
`tls`. Otherwise it fails with `WakeTimeout` at its deadline, normally 480 s.
Once its own port is ready the POST is sent, and a connection failure on an
eligible POST at that point can start a wake once the recent-signal window
has ended. The on-disk files `ai-server-wake.epoch` and `ai-server-wake.lock`
live under `~/.cache/pbawrapper` or `${XDG_CACHE_HOME}/pbawrapper`. They cover
only callers sharing that directory. An unreadable or invalid epoch counts as
recent with no expiry, and one dated in the future stays recent until it ages
out. Meanwhile no signal
is attempted and eligible POSTs are held. The epoch is written before the signal
is sent, so it can hold callers when no signal went out.

## Cancellation

Library cancellation stops the waiter, while the coordinator continues in a
process that stays alive; later callers join it. Cancelling all waiters does not
cancel the physical coordinator. A CLI KeyboardInterrupt during the wait exits
130 with one short stderr line and no traceback. Its coordinator thread is a
daemon, so when the CLI process exits the coordinator ends with it. A CLI
timeout ends the process's coordinator in the same way as an interrupt. A signal
already sent stays sent; the plug's timer restores mains independently. A later
caller decides afresh from what it observes. Cancellation sends no signal.

## Physical safety and operational limits

Agents never switch a plug on. If the output stays off without a timer, wake
refuses: a person must turn it on. Running power, SSH or listening service ports
withhold a signal. To signal, the coordinator requires 30 s continuously in the
measured S5 band of 3–8 W, output on, no timer and silent ports/SSH. It then
checks two qualifying readings 3–5 s apart and must send within 2 s of the final
read. It uses one eight-second off interval restored by the plug's timer; an
uncertain send counts as sent. There is no second send in that flight, and one
CLI invocation sends at most one signal. After a machine-level failure, its
remaining services report the same failure at once; per-port failures do not
stop later reports. A later invocation, or a library waiter past B, can signal
again only after all the state checks and guards pass.

The lock and epoch coordinate only callers sharing one local cache directory;
callers using a different local cache directory on the same machine share
neither, and between them only the physical checks in the guard remain.
Cross-machine exclusion is not atomic: another machine may signal after the
final read. The margin now uses readiness from two measured cold boots, with
first real answers measured in one live run. Firmware behaviour for a second
plug command racing this one remains unmeasured.
Deliberate shutdown with the plug still on is indistinguishable from idle
shutdown, so a later caller can wake it. Maintenance requires the kill switch
or a person switching the plug off.

The retained laptop script is the older hand-run wake script kept on the
laptop, outside this package. It behaves differently: when a person has switched the
plug off, it switches the plug back on without checking why, while the wrapper
treats an off plug as a person's signal to keep the server off and refuses.
It treats `/health` alone as readiness, while the wrapper also checks
models when it has a key. It lacks the wrapper's shared lock and readiness
coordination, and can fall back to system trust when its CA is missing. Its
behaviour is not the wrapper's contract.

## Test protection

Production mounts and real signals are refused if `PYTEST_VERSION` or
`PYTEST_CURRENT_TEST` is present, pytest is loaded, or an ancestor command line
shows pytest. The guard runs at client build and immediately before signalling.
Missing `/proc` or unreadable ancestry also refuses; real wake is therefore
Linux-only. Tests use fake observations and plugs.

The guard cannot identify every detached child that lost the inherited test
variable, or a child without that variable whose pytest runner's command line
hides pytest. Commissioned implementation and review lanes keep
`MODELROUTER_WAKE=off`, which also protects ad-hoc scripts. Versions
before 0.25.0 also read `PBAWRAPPER_WAKE`, and 0.20.0 reads only
that name. Where such a version can still run, these lanes set
`PBAWRAPPER_WAKE=off` as well. Elsewhere an ordinary script on a
configured host is a real caller and the physical guards still apply; an
unrecognised test child could wake a sleeping server.
