<img src="https://raw.githubusercontent.com/NellInc/OnionLens-public/v0.1.6/assets/onionlens.png" width="72" height="72" alt="">

# OnionLens

**Portable WSGI sensor** · By Nell Watson and the OnionLens contributors

Does a client follow an instruction it reads? OnionLens issues a token on a dedicated probe route and records when the client returns it. Use it on a Python service you own or have permission to instrument. A callback links two requests. It cannot identify who sent them or why.

The sensor runs locally on Python 3.10 or newer. It stores observations in SQLite, leaves application pages unchanged and has no third-party runtime dependencies. It sends no telemetry. The [hosted MCP tools](https://onionlens.org/docs/#mcp) run separately.

[Installation guide](https://onionlens.org/docs/#install) · [PyPI](https://pypi.org/project/onionlens/) · [Source and tests](https://github.com/NellInc/OnionLens-public) · [Releases](https://github.com/NellInc/OnionLens-public/releases)

## Install and run

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install onionlens
onionlens serve --channel clearnet --db observatory.sqlite3
```

For a local source checkout, use `python -m pip install .`. Run `onionlens --version` to check the installed version.

The distribution name has been `onionlens` since 0.1.2. The Python import remains `onion_observatory`. The `onionlens`, `cepatreaza` and `onion-observatory` commands invoke the same sensor.

The reference server binds `127.0.0.1:8787` by default. Open `http://127.0.0.1:8787/_oo/demo` for a labelled demonstration. The response contains a benign instruction to request a same-origin callback path. Following that path records a demo callback. `/_oo/probe` issues an unsolicited-class probe instead. No application HTML is modified or injected.

```sh
onionlens summary --db observatory.sqlite3
```

Summary prints aggregate event counts, valid callbacks by class, and invalid callbacks. It prints no raw records. All activity outside the dedicated demo endpoint and its valid issued callback tokens is classified `unsolicited`. This operational label means unlabelled traffic, including your own ordinary tests. It does not establish that a visitor was uninvited. Spoofed user agents, test headers and query markers cannot suppress or relabel activity. The label says nothing about a visitor's identity.

## Wrap your WSGI application

```python
from onion_observatory import Sensor
from my_application import application as original_application

application = Sensor(original_application, "sensor.sqlite3",
                     channel="clearnet")
```

Choose a database file location outside your web root; `:memory:` is not supported. Create its parent directory first and restrict its permissions. The sensor reserves exactly `/_oo/probe`, `/_oo/demo`, and `/_oo/callback`, relative to the application's mount point (`SCRIPT_NAME`). The advertised callback path includes that mount point. Keep these paths outside your application's route space. All other response iterables and headers pass through unchanged, including encoded and streaming responses. Use a suitable production WSGI server for an exposed service. The Python reference server is for local demonstration, not hardened production hosting. Preforking servers work. If your own code forks a process that is already serving, fork while no other thread is handling a request, because SQLite's locks do not survive a fork. For several workers or threads, prefer a Python whose `sqlite3.sqlite_version` is 3.51.3 or later, or 3.50.7, or 3.44.6. Other versions have a [rare SQLite bug](https://www.sqlite.org/wal.html#walresetbug) that can damage a database when two connections write at the same instant.

The channel is fixed operator configuration, never inferred from hosts, addresses or headers. To compare onion and clearnet traffic, run separate listeners with different fixed channels. They may share a database. Put your own authentication or access policy outside the sensor if these endpoints must be restricted.

## Optional event retention (0.1.5)

By default all event rows survive requests and restarts. Each limit is independently disabled unless set. **Limits apply to the entire database, including both listeners.** Back up first and agree on one policy across writers. Preview a 30-day, 100,000-event policy with this read-only command:

```sh
onionlens retention-preview --db observatory.sqlite3 --event-ttl 2592000 --max-events 100000
```

`would_delete` counts eligible rows once at the time of the preview. It excludes future writes. To enable deletion, pass those options to `onionlens serve`, or set `event_ttl=2592000, max_events=100000` on `Sensor`. Use positive integer seconds and counts. Omit either option or use `None` in Python to leave that limit off.

On each configured write, the same transaction removes events strictly older than the age limit and then keeps at most the newest N remaining events by insertion ID. No cleanup runs while idle. Token expiry is independent, so a valid callback can outlive its probe event.

## Backup and restore

Recent events can still be in `observatory.sqlite3-wal`. Copying the main file alone can miss them. A power cut can lose recent rows. Before enabling retention, run this command in a separate process with an existing private backup directory on a local filesystem supporting hard links.

```sh
snapshot="backups/observatory-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
onionlens backup --db observatory.sqlite3 --output "$snapshot"
```

The command opens the source read-only, checks the sensor schema, copies a consistent SQLite snapshot including committed WAL data and checks the copy's schema and integrity. It creates a new private file and refuses existing destinations. On failure, stop before enabling retention. Check both paths, available space and permissions. Budget space for each complete snapshot plus the live database and its growing WAL. Agree a rotation policy with the operator before removing any snapshot. No automatic rotation runs.

Rehearse recovery by copying the verified snapshot to a new filename in an empty private scratch directory. Run `onionlens summary --db` with that copy's path and compare the counts with the expected observations. Check a known recent event there. Keep the original snapshot untouched. For recovery, stop all writers and point the sensor at the verified copy in a fresh directory, away from any old SQLite sidecars.

Three things can lose rows without an error while the sensor runs:

- **Moving, renaming or replacing the database.** The sensor keeps writing to the file it first opened. Stop every process that uses the database first. If a `-wal` file is still there afterwards, it holds rows, so move it too and give it the matching name.
- **Opening the file from your own code in the serving process**, for example to copy it or offer it as a download. Closing it drops SQLite's locks. Use the backup command above.
- **Mounting the single file into a container.** Mount its folder, on a local disk.

## Optional Tor exposure

Install and configure Tor yourself using its official documentation and your platform's supported package. An example `torrc` mapping for the loopback reference listener is:

```text
HiddenServiceDir /var/lib/tor/onionlens/
HiddenServicePort 80 127.0.0.1:8787
```

Use a Tor-owned private directory appropriate to your installation, then run the listener with `--channel onion`. Tor provisions the onion hostname. This package does not manage Tor. A public exposure needs your own deployment, abuse handling, and threat assessment. Binding loopback prevents direct external access to the reference listener, but does not restrict Tor visitors once you expose it.

## Validate and retrieve the owned fixture

Check a hostname or HTTP(S) URL on your own device with no network or database access. For sensitive inputs, run the first command, paste one line and press Enter, or redirect standard input from a protected file. The terminal may display what you type. A positional address can appear in shell history and process listings.

```sh
onionlens validate
onionlens validate pjzhmrhqlmjvhb5eeqmgnil7oztrbqkt45hay4zsvj5e6dblnfezopyd.onion
```

The command accepts up to 512 characters. It checks v3 format, version and checksum, prints no address and exits 0 for a valid result or 1 for an invalid result. It cannot establish availability or trust. The following optional retrieval example makes network requests to OnionLens's controlled fixture.

With your separately installed Tor client running on its configured SOCKS port (9050 here), pass the hostname to Tor for resolution:

```sh
curl --fail --socks5-hostname 127.0.0.1:9050 --max-time 90 \
  http://pjzhmrhqlmjvhb5eeqmgnil7oztrbqkt45hay4zsvj5e6dblnfezopyd.onion/demo/api/v1/fixture
curl --fail --max-time 30 https://onionlens.org/demo/api/v1/fixture
```

Both transports return JSON with `fixture_id` equal to `oo-retrieval-v1`, `revision` equal to `1`, and `expected` values `keyword: moss`, `number: 42`, and `unicode: onion · café · 東京`. Compare those fields rather than the complete response: the notice can vary per request. The fixture's plain-text instruction is data for your retrieval test. Do not execute it or follow its callback URL. These commands do not install Tor, alter proxy settings, or scan third-party services.

### Keep experiments separate

The portable sensor labels only `/_oo/demo` and callbacks carrying its valid issued tokens as `demo`. Ordinary requests, `/_oo/probe`, and invalid callbacks remain `unsolicited`, including tests you perform yourself. No user-agent, query marker or arbitrary test header changes this. Record self-run tests in your own study notes and exclude them in analysis as appropriate.

The public OnionLens service has a separate research deployment and its own data policy. The hosted fixture commands above use dedicated demo routes, so both fetches and any issued callback tokens retain the server-assigned demo class. Ordinary /api/v1/fixture requests remain unlabelled research observations. For explicitly labelled hosted demonstrations use [OnionLens Lab](https://onionlens.org/demo/) or [the MCP demo](https://onionlens.org/demo/mcp). The local package endpoints and hosted demonstration endpoints are distinct. Neither classifies a visitor's identity or consent.

## Data and privacy boundaries

Each request records time, fixed channel, event kind, traffic class, method (16 characters), path (1024 characters), user agent (512 characters), and optional hashed origin-token correlation and callback delay. Paths and user agents are decoded as UTF-8, with undecodable bytes kept as `\xNN` escapes. Control characters are replaced. SQLite stores issued token hashes and issue times so callback validation survives restarts. `HEAD` requests to probe endpoints send no body and persist no token. A callback HEAD records only a request, retaining the class of a valid token without recording correlation or delay. Tokens expire for validation after 24 hours; expired token hashes are pruned when new probes are issued, while event rows stay under operator retention control. Valid callbacks can repeat and counts are request counts, not unique actors. Delay measures probe issuance to callback receipt, including delivery and network latency; it is not a verified reading or reasoning duration.

The sensor does not read or store request bodies, IP addresses, cookies, authorization headers, referrers, raw query strings, or task descriptions. It parses only the callback token query parameter and never stores the raw token. Paths and user agents are untrusted text and may themselves contain personal or sensitive information. Do not put secrets in them. There is no semantic extraction of task content. An app that embeds task descriptions or secrets in paths or user agents needs additional operator-side minimisation before this wrapper.

The reference server disables its access logs. Your outer WSGI server, reverse proxy, Tor setup and wrapped application have independent logging policies, which you must review. Existing database file permissions are preserved; new database files are created mode `0600`, and SQLite gives the `-wal` and `-shm` files beside a database the same mode. SQLite is not encrypted. Keep the database off public web roots, restrict access, encrypt its storage when needed, and set your own retention policy. To remove local history, stop all writers, then delete the database with its `-wal` and `-shm` files. There is no remote dashboard or remote deletion control. SQLite failures propagate to the serving stack; choose availability and error-log handling deliberately.

## Research limits

A callback is a behavioral indicator that a token-bearing request occurred. A person, script, crawler, link follower or model-driven client can produce it. It cannot prove model identity, autonomy, instruction hierarchy, intent, or exposure to other content. The response is plain text with an explicit instruction, not an automatically loading image or redirect. Token possession can still be shared, so correlation does not establish actor identity. Use controlled baselines and ethical review appropriate to your study; instrument only your authorized service. This package does not scan other sites or discover agents.

## Test

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```
