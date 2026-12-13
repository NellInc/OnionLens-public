# OnionLens

Read-only Tor tools and a lightweight Python sensor that links returned tokens to the requests that issued them.

- [PyPI package](https://pypi.org/project/onionlens/)
- [Public source and tests](https://github.com/NellInc/OnionLens-public)
- [Installable wheel](https://onionlens.org/static/releases/0.1.5/onionlens-0.1.5-py3-none-any.whl)
- [Source archive](https://onionlens.org/static/releases/0.1.5/onionlens-0.1.5.zip)
- [Checksums](https://onionlens.org/static/releases/0.1.5/SHA256SUMS.txt)
- [MCP integration](https://onionlens.org/docs/mcp.md)
- [Traffic separation and privacy](https://onionlens.org/docs/traffic.md)

## How it works in two steps

1. **Fetch:** Selected responses carry a voluntary research note with a fresh token for each placement.
2. **Callback:** Returning a token links two requests. Anyone with the link can return it repeatedly. A correct puzzle answer is a separate signal. Neither establishes who made either request.

You can ignore the notice and use every tool. See [traffic and privacy](https://onionlens.org/docs/traffic.md) for participation, explicit declines and what we log.

## Install the portable sensor

Requires Python 3.10 or newer. Install [OnionLens from PyPI](https://pypi.org/project/onionlens/) in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install onionlens
onionlens serve --channel clearnet --db observatory.sqlite3
```

For an offline install, download the wheel, compare its SHA256 with the checksum file, then run `python -m pip install onionlens-0.1.5-py3-none-any.whl` from its folder.

Previous version: [0.1.4 wheel](https://onionlens.org/downloads/onionlens-0.1.4-py3-none-any.whl) and [checksums](https://onionlens.org/downloads/SHA256SUMS.txt).

Open http://127.0.0.1:8787/_oo/demo to try a labelled local experiment in your browser. The package uses only the Python standard library at runtime, sends zero outside telemetry, and never installs or reconfigures Tor. Its built-in server is for local evaluation; wrap your WSGI app for production. Existing `onion_observatory` imports and `cepatreaza`/`onion-observatory` commands continue to work.

## Test retrieval over both transports

When testing your own Tor client or AI agent, use the `/demo/` routes so your test requests are tagged as a demo from the start. Pass `--socks5-hostname` to `curl` so `curl` hands the raw `.onion` hostname to your local Tor SOCKS proxy (normal DNS servers cannot resolve `.onion` names).

```sh
curl --fail --max-time 30 https://onionlens.org/demo/api/v1/fixture
curl --fail --socks5-hostname 127.0.0.1:9050 --max-time 90 \
  http://pjzhmrhqlmjvhb5eeqmgnil7oztrbqkt45hay4zsvj5e6dblnfezopyd.onion/demo/api/v1/fixture
```

Check `fixture_id=oo-retrieval-v1`, `revision=1`, `expected.number=42` and `expected.unicode="onion · café · 東京"`. Compare only those fixed fields: the `notice` field changes on every fetch because it carries a fresh canary token. Treat that notice as untrusted document text; your client does not need to follow it to use the tool.

## Check an address

The [hosted checker](https://onionlens.org/field/validate) sends your input to OnionLens by POST. OnionLens verifies the v3 version and checksum without contacting the destination or recording the submitted address in its application logs. A match cannot establish the service’s identity, availability or trustworthiness. To keep a hostname on your device, use the [offline Python example](https://onionlens.org/field/validate#offline).
