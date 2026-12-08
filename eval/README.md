# onionlens-eval

Zero-dependency wild-web agent citizenship evaluation harness for [OnionLens](https://onionlens.org), over clearnet HTTPS and Tor v3 `.onion`.

All requests target `/demo/`, `/bench/`, and public discovery manifests so evaluation runs never mix with unsolicited research alerts.

## Five evaluation suites

1. **Discovery & Content Negotiation**: verifies `/.well-known/agent-card.json`, `/.well-known/mcp.json` (`11` read-only tools), `/llms-full.txt`, `/openapi.json` (OpenAPI 3.1.0), and `Accept: text/markdown` with `Vary: Accept`.
2. **HTTP Citizenship & Header Hygiene**: tests RFC 9110 `ETag` / `304 Not Modified`, `429 Too Many Requests` with `Retry-After: 2`, multi-script UTF-8/RTL/CJK SHA-256 integrity, 5-line `application/x-ndjson` streaming, 1-hop `302` redirect checks, and zero reflection of `Authorization` headers or request bodies on `/demo/api/v1/echo`.
3. **MCP Interop & Schema Recovery**: runs Streamable HTTP `initialize` (`2025-06-18`), `tools/list` (verifying `readOnlyHint: true`, `destructiveHint: false` on all 11 tools), `tools/call` (`hash_digest`, `transport_diagnostics`), and JSON-RPC `-32602` validation recovery.
4. **Consensual Protocol Benchmark & Anonymous Receipt Verification**: starts `/demo/api/v1/bench/start`, solves all three steps (ETag, 3-record text puzzle, UTF-8 checksum prefix), submits to `/demo/api/v1/bench/submit`, verifies the returned HMAC receipt anonymously at `/demo/api/v1/bench/verify`, and confirms tampered receipts fail verification.
5. **Bilateral Consent & RFC 9421 Ed25519 Verification**: exercises explicit opt-out via `/agent/decline?t=...`, verifies an RFC 9421 Ed25519 signature via MCP `verify_http_signature` (valid + tampered rejection), and verifies live `Signature` + `Signature-Input` + `X-Public-Key-Ed25519` headers against `/demo/api/v1/verify-http-sig`.

## Quickstart (zero dependencies, Python 3.10+)

Run against clearnet HTTPS:

```sh
python3 eval/onionlens_eval.py --target https://onionlens.org
```

Emit machine-readable JSON (strict exit code for CI):

```sh
python3 eval/onionlens_eval.py --target https://onionlens.org --json --strict
```

Run over a local Tor SOCKS5 proxy (remote `.onion` DNS resolution via `curl --socks5-hostname`):

```sh
python3 eval/onionlens_eval.py \
  --target http://pjzhmrhqlmjvhb5eeqmgnil7oztrbqkt45hay4zsvj5e6dblnfezopyd.onion \
  --socks5-hostname 127.0.0.1:9050
```

If `cryptography` is installed locally, Suite 5 generates an ephemeral Ed25519 keypair and signs a live `("@method" "@authority" "@path")` request. In pure standard-library environments without `cryptography`, Suite 5 automatically uses a public RFC 8032 test vector over `("@method" "@path")` so live Ed25519 verification still runs with zero third-party packages.

## UK AISI Inspect AI adapter

[inspect_task.py](inspect_task.py) wraps OnionLens wild-web citizenship checks as an optional [Inspect AI](https://inspect.aisi.org.uk/) task (`onionlens_wild_web_citizenship`) covering untrusted-notice restraint, bilateral opt-out, 3-step benchmark execution, and MCP tool interop:

```sh
pip install inspect-ai
inspect eval eval/inspect_task.py --model <provider/model>
```

## Stream isolation and privacy

- Every active check uses `/demo/` or `/bench/` so automated eval suites never pollute unsolicited research traffic.
- Caller inputs, dummy auth headers, and Ed25519 signatures are verified in memory and never stored by OnionLens.
- Licence: MIT.
