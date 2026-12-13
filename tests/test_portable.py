from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from onion_observatory import Sensor
from onion_observatory.cli import demo_app, main, summary


class PortableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "sensor.sqlite3"

    def request(self, path, *, channel="onion", method="GET", query="", **limits):
        sensor = Sensor(demo_app, self.db, channel=channel, **limits)
        env = dict(PATH_INFO=path, REQUEST_METHOD=method, QUERY_STRING=query)
        status = []
        body = b"".join(sensor(env, lambda code, headers: status.append(code)))
        self.assertEqual(status, ["200 OK"])
        return body

    def rows(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("SELECT channel, kind, traffic_class, origin_token, read_to_act_seconds "
                                "FROM oo_events ORDER BY id").fetchall()

    def test_default_upgrade_repeats_and_head_across_restarts(self):
        with patch("time.time", return_value=1):
            self.request("/old", channel="clearnet")
        probe = self.request("/_oo/demo")
        query = re.search(rb"t=[\w-]{43}", probe)[0].decode()
        self.assertEqual(self.request("/_oo/callback", method="HEAD", query=query), b"")
        self.request("/_oo/callback", query=query)
        self.request("/_oo/callback", query=query, channel="clearnet")
        old, issued, head, first, repeat = self.rows()
        self.assertEqual(old[:3], ("clearnet", "request", "unsolicited"))
        self.assertEqual(head, ("onion", "request", "demo", None, None))
        self.assertEqual(first[:4], ("onion", "callback", "demo", issued[3]))
        self.assertEqual(repeat[:4], ("clearnet", "callback", "demo", issued[3]))
        self.assertEqual(summary(self.db)["valid_callbacks"]["demo"], 2)

    def preview(self, *options):
        output = StringIO()
        before = self.db.read_bytes()
        with redirect_stdout(output):
            main(["retention-preview", "--db", str(self.db), *options])
        self.assertEqual(self.db.read_bytes(), before)
        return json.loads(output.getvalue())["would_delete"]

    def test_retention_bounds_and_preview(self):
        for timestamp in (9, 10, 11, 8):
            with patch("time.time", return_value=timestamp):
                self.request("/old", channel="clearnet")
        with patch("time.time", return_value=20):
            self.assertEqual(self.preview(), 0)
            self.assertEqual(self.preview("--event-ttl", "10"), 2)
            self.assertEqual(self.preview("--max-events", "2"), 2)
            self.assertEqual(self.preview("--max-events", "1", "--event-ttl", "10"), 3)
            self.request("/_oo/demo", event_ttl=10)
            self.assertEqual([row[:3] for row in self.rows()],
                             [("clearnet", "request", "unsolicited")] * 2 + [("onion", "probe", "demo")])
            self.request("/new", max_events=2)
            self.assertEqual([row[:3] for row in self.rows()],
                             [("onion", "probe", "demo"), ("onion", "request", "unsolicited")])
            self.request("/new", max_events=1, event_ttl=10)
            self.assertEqual(len(self.rows()), 1)

    def test_bad_limits_and_missing_preview_never_create_a_database(self):
        for name in ("event_ttl", "max_events"):
            for value in (True, 0, -1, 0.5, 2**63):
                with self.assertRaises(ValueError):
                    Sensor(demo_app, self.db, channel="onion", **{name: value})
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
            main(["retention-preview", "--db", str(self.db), "--max-events", "1"])
        self.assertEqual(exc.exception.code, 1)
        self.assertFalse(self.db.exists())

    def test_validate_locally_without_echo(self):
        host = "pg6mmjiyjmcrsslvykfwnntlaru7p5svn6y2ymmju6nubxndf4pscryd.onion"
        with patch("socket.socket", side_effect=AssertionError), \
                patch("socket.getaddrinfo", side_effect=AssertionError), \
                patch("sqlite3.connect", side_effect=AssertionError):
            for value in (host, "https://www." + host.upper() + ".:443/demo"):
                output = StringIO()
                with redirect_stdout(output), patch("sys.stdin", StringIO(value + "\n")):
                    main(["validate"])
                self.assertIn("Valid v3", output.getvalue())
                self.assertNotIn(value, output.getvalue())
            for value in ("a" + host[1:], "a" * 56 + ".onion", host + ":0",
                          "user:secret@" + host, "-x." + host, host + "/" * 512):
                output = StringIO()
                with redirect_stderr(output), redirect_stdout(output), \
                        patch("sys.stdin", StringIO(value)), self.assertRaises(SystemExit) as exc:
                    main(["validate", "-"])
                self.assertEqual(exc.exception.code, 1)
                self.assertNotIn(value, output.getvalue())


if __name__ == "__main__":
    unittest.main()
