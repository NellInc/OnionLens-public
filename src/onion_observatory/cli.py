"""Local operator commands; the reference server deliberately disables access logs."""
from contextlib import closing
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler, make_server

from . import Sensor, __version__, _retention_filter


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        # The reference handler otherwise logs client IPs and raw query strings.
        pass


def demo_app(environ, start_response):
    body = b"OnionLens local sensor. Probe: /_oo/probe; labelled demo: /_oo/demo\n"
    start_response("200 OK", [("Content-Type", "text/plain; charset=utf-8"),
                              ("Content-Length", str(len(body)))])
    return [] if environ.get("REQUEST_METHOD") == "HEAD" else [body]


def valid_onion(value):
    """Check a v3 hostname or HTTP(S) URL without resolving or echoing it."""
    if not value or len(value) > 512:
        return False
    value = value.strip().lower()
    try:
        parsed = urlsplit(value if "://" in value else "http://" + value)
        if parsed.scheme not in ("http", "https") or "@" in parsed.netloc or parsed.port == 0:
            return False
        labels = (parsed.hostname or "").removesuffix(".").split(".")
    except ValueError:
        return False
    if len(labels) < 2 or labels[-1] != "onion" or not re.fullmatch(r"[a-z2-7]{56}", labels[-2]):
        return False
    if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
               for label in labels[:-2]):
        return False
    raw = base64.b32decode(labels[-2].upper())
    key, checksum, version = raw[:32], raw[32:34], raw[34:]
    expected = hashlib.sha3_256(b".onion checksum" + key + version).digest()[:2]
    return version == b"\x03" and hmac.compare_digest(checksum, expected)


def _read(db, query):
    # Always read through SQLite. Closing the file directly would release every lock that a sensor
    # in this process holds on it.
    path = Path(db).resolve()
    logs = [Path(f"{path}{suffix}") for suffix in ("-wal", "-journal")]

    def run(query, options=""):
        # Read-only mode avoids silently creating an empty database on a typo.
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro{options}", uri=True)) as conn:
            conn.execute("BEGIN")  # One snapshot, so that successive counts agree.
            return query(conn)

    def state():
        info = path.stat()
        return any(log.exists() for log in logs), info.st_size, info.st_mtime_ns

    def uses_wal():
        try:
            run(lambda conn: conn.execute("SELECT 1 FROM sqlite_master").fetchone(), "&nolock=1")
        except sqlite3.OperationalError:
            return True  # SQLite refuses to open a WAL database without locks.
        except sqlite3.Error:
            pass
        return False

    # SQLite adds -wal and -shm files even to read a stopped WAL database, which a read-only folder
    # refuses. So tell it that nothing is changing, and keep the answer only if that stayed true.
    for _ in range(3):
        before = state()
        if before[0] or not uses_wal():
            break
        try:
            result = run(query, "&immutable=1")
        except sqlite3.Error:
            if state() == before:
                raise
        else:
            if state() == before:
                return result
    return run(query)


def _check_sensor(conn):
    # Both the released schema and the candidate have these two tables.
    required = {
        "oo_events": "id observed_at channel kind traffic_class method path user_agent origin_token read_to_act_seconds",
        "oo_tokens": "token_hash issued_at traffic_class",
    }
    for table, columns in required.items():
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,))
        actual = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        if not exists.fetchone() or actual != columns.split():
            raise ValueError("Unexpected sensor schema")


def _backup(db, destination):
    source = Path(db).resolve(strict=True)
    target = Path(destination)
    target = target.parent.resolve(strict=True) / target.name
    if not source.is_file() or os.path.lexists(target):
        raise ValueError("Expected an existing source and a new destination")
    for suffix in ("-wal", "-shm", "-journal"):
        if target == Path(f"{source}{suffix}") or os.path.lexists(f"{target}{suffix}"):
            raise ValueError("Conflicting SQLite sidecar")

    # Stage privately on the destination filesystem. link() publishes exclusively,
    # even if another backup claimed that name during the copy.
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        staged = Path(scratch) / "snapshot"
        staged.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader, \
                closing(sqlite3.connect(staged)) as writer:
            reader.execute("BEGIN")
            _check_sensor(reader)
            reader.backup(writer)
        with closing(sqlite3.connect(staged.as_uri() + "?mode=ro", uri=True)) as copy:
            _check_sensor(copy)
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Snapshot failed integrity check")
        os.link(staged, target)


def summary(db):
    def query(conn):
        classes = dict(conn.execute("SELECT traffic_class, COUNT(*) FROM oo_events "
                                    "GROUP BY traffic_class"))
        callbacks = dict(conn.execute("SELECT traffic_class, COUNT(*) FROM oo_events "
                                     "WHERE kind = 'callback' GROUP BY traffic_class"))
        invalid = conn.execute("SELECT COUNT(*) FROM oo_events "
                               "WHERE kind = 'callback_invalid'").fetchone()[0]
        return {"events": {c: classes.get(c, 0) for c in ("unsolicited", "demo")},
                "valid_callbacks": {c: callbacks.get(c, 0) for c in ("unsolicited", "demo")},
                "invalid_callbacks": invalid}
    return _read(db, query)


def port(value):
    number = int(value)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be 0-65535")
    return number


def positive(value):
    number = int(value)
    if not 0 < number < 2**63:
        raise argparse.ArgumentTypeError("expected a positive 64-bit integer")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="OnionLens records WSGI probes and callbacks in a local SQLite database.",
        epilog="By Nell Watson and the OnionLens contributors. Guide at https://onionlens.org/docs/#install",
    )
    parser.add_argument("--version", action="version", version=f"OnionLens {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run loopback reference demo server")
    serve.add_argument("--db", default="observatory.sqlite3")
    serve.add_argument("--channel", choices=("onion", "clearnet"), required=True)
    serve.add_argument("--host", default="127.0.0.1", help="IPv4 address")
    serve.add_argument("--port", type=port, default=8787)
    report = commands.add_parser("summary", help="print only aggregate local counts")
    report.add_argument("--db", required=True)
    backup = commands.add_parser("backup", help="verify and save a new private sensor snapshot")
    backup.add_argument("--db", required=True)
    backup.add_argument("--output", required=True, help="new file in an existing private directory")
    validate = commands.add_parser("validate", help="check a v3 address locally, without network access")
    validate.add_argument("address", nargs="?", default="-", help="hostname or URL (default: read stdin)")
    preview = commands.add_parser("retention-preview", help="count rows eligible for deletion, read only")
    preview.add_argument("--db", required=True)
    for command in (serve, preview):
        command.add_argument("--event-ttl", type=positive, metavar="SECONDS",
                              help="expire older events across all channels (default: off)")
        command.add_argument("--max-events", type=positive, metavar="N",
                              help="retain only the last N events across all channels (default: unlimited)")
    args = parser.parse_args(argv)
    if args.command == "backup":
        try:
            _backup(args.db, args.output)
        except (OSError, RuntimeError, sqlite3.Error, ValueError):
            parser.exit(1, "Backup failed. Check the sensor database, permissions and unused output path.\n")
        print("Verified sensor snapshot saved.")
        return
    if args.command == "validate":
        value = args.address
        if value == "-":
            value = sys.stdin.readline(515).removesuffix("\n").removesuffix("\r")
        if not valid_onion(value):
            parser.exit(1, "Invalid v3 onion hostname, URL, version or checksum.\n")
        print("Valid v3 format and checksum. Reachability and trust are untested.")
        return
    if args.command in ("summary", "retention-preview"):
        try:
            if args.command == "summary":
                result = summary(args.db)
            else:
                where, params = _retention_filter(time.time(), args.event_ttl, args.max_events)
                result = {"would_delete": _read(args.db, lambda conn: conn.execute(
                    "SELECT COUNT(*) FROM oo_events WHERE " + where, params).fetchone()[0])}
            print(json.dumps(result, indent=2))
        except (OSError, RuntimeError, sqlite3.Error):
            parser.exit(1, "Cannot read an initialized sensor database.\n")
        return
    try:
        # Bind first so a failed bind leaves no new database behind.
        server = make_server(args.host, args.port, None, handler_class=QuietHandler)
    except OSError as error:
        parser.exit(1, f"Cannot listen on {args.host}:{args.port}: {error.strerror or error}\n")
    with server:
        try:
            server.set_app(Sensor(demo_app, args.db, channel=args.channel,
                                  event_ttl=args.event_ttl, max_events=args.max_events))
        except (OSError, ValueError, sqlite3.Error) as error:
            parser.exit(1, f"Cannot open sensor database: {error}\n")
        print(f"Sensor listening at http://{args.host}:{server.server_port}; channel={args.channel}",
              flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
