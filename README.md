# mcp-smoke

**Smoke tests and context-token budgets for MCP servers, in one command.**

[![ci](https://github.com/edonado2/mcp-smoke/actions/workflows/ci.yml/badge.svg)](https://github.com/edonado2/mcp-smoke/actions/workflows/ci.yml)
[![python](https://img.shields.io/badge/python-3.10%20to%203.13-3776ab)](https://github.com/edonado2/mcp-smoke)
[![license](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)
[![dependencies](https://img.shields.io/badge/dependencies-zero-d8ff4a)](pyproject.toml)

An agent can only use the tools a server advertises. If a tool's schema requires
an argument it never declares, if its description says nothing, or if it returns
an error the model cannot read, the agent fails at runtime — usually after you
shipped.

`mcp-smoke` starts the server over stdio, negotiates the protocol, prices every
tool schema in context tokens, and calls each **read-only** tool with arguments
derived from its own JSON Schema. It exits non-zero when something is broken, so
CI catches it before an agent does.

- No model calls, no config file, no dependencies.
- Destructive tools are never invoked unless you name them with `--allow`.
- Works with the current protocol (`server/discover`) and the legacy `initialize` handshake.

Read [the case study](docs/case-study.md) for the design decisions and the trade-offs.

![mcp-smoke HTML report](docs/report.png)

## See it run

```console
$ mcp-smoke -- python examples/demo_server.py
mcp-smoke 0.1.0

  server    demo-mcp 0.4.1 (legacy / 2025-06-18)
  tools     5 tools
  context   ~347 tokens per request
  calls     read-only

  + handshake    legacy handshake, protocol 2025-06-18, server demo-mcp 0.4.1
  + tools/list   5 tools

  TOOL           KIND   CALL  LAT   TOKENS  NOTES
  search_docs    read   ok    <1ms  ~125    json · 2 keys
  get_status     read   ok    <1ms  ~49     json · 3 keys
  ping           read   ok    <1ms  ~19     no usable description; a model cannot tell when to use it
  save_note      write  skip  -     ~83     write tool; not called by default
  broken_search  read   skip  -     ~71     FAIL required argument not declared in properties: limit

  FAIL  1 failure
  1. broken_search: required argument not declared in properties: limit
```

The healthy fixture passes:

```console
$ mcp-smoke --quiet -- python examples/clean_server.py
PASS 0 failure(s) · 2 tools · ~100 tokens
```

## What it checks

| Check | Why it matters |
| --- | --- |
| Handshake and protocol era | A server that cannot negotiate a session cannot serve an agent |
| `tools/list` is non-empty, unique, paginated | Duplicate names make tool choice ambiguous; missing pages hide tools |
| Schema is an object; `required` is declared | A required argument with no property is uncallable |
| Properties declare a type | Untyped arguments cannot be generated or validated |
| Descriptions exist | Without one, a model cannot tell when to call the tool |
| Annotations are consistent | `readOnlyHint` + `destructiveHint` is a lie in one direction |
| Context cost per tool and total | Every advertised schema is paid for on every request |
| Read-only tools return valid content | Unparseable content is a silent agent failure |
| Latency per call | A tool that takes 8 s will time out inside an agent loop |
| stdout is pure JSON-RPC | One stray `print()` breaks every client |

### How it differs

- A contract snapshot tells you what changed between two versions. This tells you
  whether the server still works right now.
- The official inspector is for a human at a keyboard: no exit code, no CI story.
- Security scanners look for tool poisoning and prompt injection. This looks for
  broken contracts and the context cost of advertising them.

## Install

```bash
uvx --from git+https://github.com/edonado2/mcp-smoke mcp-smoke -- python server.py
# or
pipx install git+https://github.com/edonado2/mcp-smoke
# or
pip install git+https://github.com/edonado2/mcp-smoke

# or install the built wheel from the release (no PyPI account needed)
pip install https://github.com/edonado2/mcp-smoke/releases/download/v0.1.0/mcp_smoke-0.1.0-py3-none-any.whl
```

## Use

```bash
# probe a local server
mcp-smoke -- python my_server.py

# probe an npm-published server, checking schemas only
mcp-smoke --call none -- npx -y @modelcontextprotocol/server-everything

# allow one write tool explicitly, and write an HTML report
mcp-smoke --allow save_note --html report.html -- python my_server.py

# machine-readable output for a dashboard
mcp-smoke --json -- python my_server.py
```

Exit codes: `0` every check passed, `1` something failed, `2` the server could
not be started or negotiated.

## In CI

```yaml
- uses: edonado2/mcp-smoke@main
  with:
    command: python server.py
    args: --call none
```

Or without the action:

```yaml
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install git+https://github.com/edonado2/mcp-smoke
- run: mcp-smoke -- python server.py
```

## Safety

Tool names are classified before anything is called: explicit `readOnlyHint`
first, then `destructiveHint`, then a verb heuristic (`delete_*`, `send_*`,
`deploy_*`). The default mode calls only read-only tools. `--allow NAME` opts a
specific tool in; `--call all` exists for sandboxes and throwaway servers only.
Every request has a timeout and the child process is always terminated.

## Design notes

- **Arguments without a model.** Values come from the schema: `const`, `examples`,
  `enum`, `default`, `minimum`, string formats. Nested objects and local `$ref`
  are resolved. A regex-constrained string is refused and reported rather than
  guessed at, because a fabricated value proves nothing.
- **Both protocol eras.** Modern servers answer `server/discover`; legacy servers
  error or stay silent, and the fallback to `initialize` is deliberate — keyed to
  behaviour, never to one specific error code. After discovery, protocol metadata
  travels with every request, because modern servers may require it.
- **Timeouts are honest.** A request that never returns is reported as a timeout,
  not as a crash, and the stderr tail is kept so the cause is visible.

## Limits

stdio transport only; tools only (not resources or prompts); no LLM-based
evaluation; the token count is a compact-JSON estimate (characters ÷ 4), useful
for comparing tools, not for billing.

## Roadmap

HTTP transport · `--args` for pattern-constrained schemas · resources and prompts ·
SARIF output · baseline files for intentional breaking changes.

## Releasing

Tags publish through PyPI trusted publishing (`.github/workflows/publish.yml`); no token lives in the repo.

## License

MIT © Ernesto Donado
