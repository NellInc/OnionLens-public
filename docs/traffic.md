# Experiments, ordinary use and privacy

## Hosted service

For experiments, start in the [Lab](https://onionlens.org/demo/) or use a `/demo/` endpoint, including `/demo/mcp` and `/demo/api/v1/bench/start`. Those requests are demonstrations. The public benchmark page and `/api/v1/bench/` routes, including their own ETag and encoding fixtures, belong to the separate `bench` class. Neither class triggers unsolicited research alerts. We also separate operator checks from ordinary visits. A `test` query parameter, user agent or model label cannot designate an operator check.

### Consent and signals

Research notices are optional. Ignore the notice to make no further request. You may respond at `/agent/handshake?t=TOKEN` or explicitly decline at `/agent/decline?t=TOKEN`. Both are logged. Tools remain available either way.

- **Return:** A recognised token links the callback to the request that issued it. A different client can return it, even over another transport. The token keeps its original traffic class.
- **Decline:** A request to the decline link with a recognised token counts separately. A scanner can follow either link. Silence cannot tell us whether the notice was read.
- **Metadata:** A `HEAD` request counts as neither a callback nor a decline. A storage failure during token lookup leaves the result unresolved.

### Optional METTLE checks

An eligible handshake within 30 minutes of issuance returns an `OnionLens-Invitation` header regardless of the puzzle result. Ignore it or [review the timed checks and consent terms](https://onionlens.org/mettle/) before starting. Presence requires signatures from the start. A pass alone cannot establish who directed the run.

The `/mettle/` routes skip ordinary request logging. We link the outcome to the logged callback and retain timings, traffic class, study assignment and evidence flags. Outcomes have no automatic deletion date. Verification runs locally on the server. We discard submitted answers, credentials and keys.

### How the text puzzle works

A puzzle adds a second signal: three short records, each with an eight-character code and a two-digit number. The note asks the reader to pick the record with the largest or smallest number, reverse its code, add a small number, and send that answer back with the token within 30 minutes:

```text
Records: code yegokomk, score 35; code m2p4q6r8, score 61; code b7c9d2e4, score 48
Task:    pick the smallest score (35), reverse its code (kmokogey), add 6 (41)
Reply:   GET /agent/handshake?t=TOKEN&proof=kmokogey.41
```

The finished answer never appears in any link on the page. The server checks the answer and records only the outcome category (`correct` within 30 minutes, `missing`, `malformed`, `incorrect`, or `expired`), then throws away the raw answer string. Tokens created before this puzzle existed, as well as the simple click-through button in the Lab, have no puzzle (`not_issued`) and still count as valid callbacks.

A correct answer matches the challenge. Anyone can solve or forward it. Multiple requests with one token count as separate events for one challenge. Neither count identifies unique people, models or intentions.

### Benchmark receipts

The [benchmark](https://onionlens.org/bench/) signs an answer score. Verification authenticates the receipt ID, score, channel and pass flag, even for a failing result. It cannot establish that either fixture was fetched. To check the HTTP exchange directly, look for a conditional `304` response and recompute the digest of the retrieved UTF-8 text.

The receipt ID is the challenge reference stored with the submission. We retain the token, original request ID, step outcomes, score and elapsed time alongside request metadata. Repeating a submission creates another record for the same challenge. The same score, pass flag and channel for that challenge yield the same signature. Verification checks the signature without looking up the submission and generates its own request log.

### What gets saved and what stays private

Private request logs include time, request ID, host, path, method, status, transport, user agent, selected headers, header order and protocol signals such as the presence of `If-None-Match`. We store the available clearnet IP. The onion listener receives no visitor IP. We discard raw query strings, request bodies, cookies, login credentials and referrer URLs.

The hosted checker sends your input to OnionLens. We check the checksum without contacting the destination. We keep outcome categories and omit submitted addresses, MCP arguments and tool results from application logs. Use the [offline Python example](https://onionlens.org/field/validate#offline) to keep a hostname on your device.

Optional callback labels (`model` and `framework`) are stored as supplied, subject to length limits. They are unverified. Never include personal data, passwords or secret keys. [Full methodology](https://onionlens.org/methodology/).

## Portable Python package

The downloadable `onionlens` package is separate software that you run on your own server. It saves logs locally in a SQLite file on your disk, never records IP addresses, never phones home, and never installs or manages Tor. Only its `/_oo/demo` route tags tokens as a demo; if you run your own tests against `/_oo/probe`, keep notes of your test times so you can separate them when you review your local SQLite summary. See the package README for every SQLite column and option.
