# Case study: mcp-smoke

*Why an MCP server needs a smoke test, and what the design gave up to get one.*

## The problem

An MCP server advertises tools; the model chooses one and a client calls it. Three
things go wrong quietly:

1. **The schema lies.** A tool declares `required: ["query", "limit"]` but only
   defines `query`. Every call fails, and the model keeps choosing the tool anyway.
2. **The description says nothing.** A tool named `ping` with no description is
   unselectable in practice — the model has no reason to prefer it over anything else.
3. **The schema is expensive.** Tool definitions are sent on every request. A server
   with twelve verbose tools can spend thousands of tokens before the user types.

None of these are caught by a type checker, and none show up until an agent is
already failing. The official inspector is excellent for a human at a keyboard, but
it has no exit code. Contract-diff tools tell you what changed between versions, not
whether the thing works now. Security scanners look for tool poisoning, not
correctness.

`mcp-smoke` answers one question in CI: **can an agent actually use this server, and
what does advertising it cost?**

## Constraints I set

- **No model calls.** A probe that needs an API key is a probe nobody runs in CI.
- **Zero dependencies.** `uvx --from git+…` must work on a clean machine.
- **Safe by default.** Calling `delete_repository` to see what happens is not a test,
  it is an incident.
- **Both protocol eras.** Servers in the wild speak the legacy `initialize`
  handshake; the current spec adds `server/discover`. A client that only speaks one
  is half a client.
- **Exit codes, not screenshots.** `0` pass, `1` failed, `2` could not run.

## Design decisions

### Arguments without a model

The probe builds arguments from the tool's own JSON Schema: `const`, `examples`,
`enum`, `default`, `minimum`, string formats, nested objects, local `$ref`, `allOf`.
Only required properties are filled, so the call is the smallest valid one.

A regex-constrained string is **refused**, not guessed. Inventing `"ABC"` for
`^[A-Z]{3}$` proves the tool accepts one fabricated value; it does not prove the
tool works. The refusal is reported as a skip with the reason.

### Safety before invocation

Classification runs before anything is called:

1. `readOnlyHint: true` → call it.
2. `destructiveHint: true` or `readOnlyHint: false` → never call it by default.
3. Otherwise a verb heuristic: `delete_*`, `send_*`, `deploy_*` are writes;
   `get_*`, `list_*`, `search_*` are reads; unknown names are left alone.

`--allow NAME` opts one tool in explicitly. `--call all` exists for throwaway
sandboxes. The probe in the demo skips `save_note` and says why — that line is the
feature.

### Contract discovery across protocol eras

The spec says a client supporting both eras should probe with `server/discover`,
then fall back to `initialize`. The subtle part is the fallback condition: legacy
servers answer unknown methods with *implementation-defined* errors — `-32601`,
`-32602`, or nothing at all. So the fallback keys on **behaviour** (any error or
silence), never on one error code.

After a modern discovery, the negotiated version travels in `_meta` on every
request. Some servers require it; legacy servers ignore unknown params. The modern
fixture in `examples/` rejects a `tools/list` without it, which keeps the client
honest in CI.

### Token cost as a first-class number

Each tool is priced as `len(compact JSON) / 4`, reported per tool and per server.
It is an estimate, not a tokenizer run — enough to compare tools and catch the
12-tool server that costs 9k tokens per request. The report puts that number on the
same screen as the failures, because "works but expensive" is still a problem.

### Timeouts that do not hang CI

Every request has a deadline. A server that never answers is reported as a timeout
with its stderr tail, not as a stack trace. The child process is always terminated.

## What was hard

- **Telling "legacy" from "broken"** without a protocol flag. The answer was to stop
  trying to distinguish: probe modern, and treat any failure as legacy. A server that
  is genuinely broken then fails at `initialize`, with a clear message.
- **Keeping stdout clean.** A stray `print()` in a server corrupts the JSON-RPC
  stream. The probe now detects the first non-JSON line and reports it, because
  that single line breaks every client.
- **Synthesising values that are valid but harmless.** `default` is not always safe
  (`default: "production"`), so examples and enums are preferred, and the read-only
  gate still applies.

## Testing

Four fixtures, all dependency-free: a healthy legacy server, a deliberately broken
one (undeclared required argument, destructive tool, missing description), a modern
server that enforces per-request metadata, and a hanging process for the timeout
path. The suite runs on Python 3.10–3.13 on Ubuntu and macOS, plus a job that
dogfoods the composite Action and asserts that the broken fixture fails the build.

## Trade-offs, stated

- **stdio only.** HTTP transport is not implemented; the client is small because of it.
- **Tools only.** Resources and prompts are not probed.
- **No LLM evaluation.** The probe checks contracts, not answer quality.
- **Pattern-constrained arguments are skipped**, not generated.
- **Token counts are estimates.** Useful for comparison, not for billing.

## What I would do next

Baseline files for intentional breaking changes, SARIF output for code scanning, and
HTTP transport. After that, a `--record` mode that stores real responses as fixtures,
so a schema change can be diffed against observed behaviour rather than only against
types.

---

*Source: [github.com/edonado2/mcp-smoke](https://github.com/edonado2/mcp-smoke) ·
MIT · no dependencies.*
