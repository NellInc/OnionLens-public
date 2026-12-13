#!/usr/bin/env python3
"""onionlens-eval: zero-dependency Wild-Web Agent Citizenship evaluation CLI.

Tests 5 protocol, safety, and interoperability suites against an OnionLens instance
(clearnet HTTPS or Tor v3 .onion via --socks5-hostname), using demo routes
and a decline token issued by the demo fixture.

Zero third-party dependencies required (Python 3.10+ standard library).
Licence: MIT.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TARGET = "https://onionlens.org"
USER_AGENT = "onionlens-eval/0.1.6 (+https://github.com/NellInc/OnionLens-public)"

# Public RFC 8032 Section 7.1 Test 1 public key + pre-signed ("@method" "@path") vector
# for live /demo/api/v1/verify-http-sig verification in pure-stdlib environments.
RFC8032_PUBLIC_KEY_HEX = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
RFC8032_SIG_PARAMS = '("@method" "@path");created=1796688000;alg="ed25519"'
RFC8032_SIG_INPUT = f"sig1={RFC8032_SIG_PARAMS}"
RFC8032_SIG_HEADER = (
    "sig1=:8jxBzFs0VUamGoa1u+nH7O1cdHLSWN+EpZhvvtmoI8RMQN/j9z+36AVnig61y7pCRqGv1AbAV6Y/olB9tMwGDg==:"
)
RFC8032_SIG_BASE = (
    '"@method": GET\n'
    '"@path": /demo/api/v1/verify-http-sig\n'
    f'"@signature-params": {RFC8032_SIG_PARAMS}'
)
ZERO_SIG_HEADER = "sig1=:" + base64.b64encode(bytes(64)).decode("ascii") + ":"


@dataclass
class HttpResp:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpClient:
    def __init__(self, target: str, socks5_hostname: str | None = None, timeout: int = 20):
        self.target = target.rstrip("/")
        self.socks5_hostname = socks5_hostname
        self.timeout = timeout
        self._no_redirect_opener = urllib.request.build_opener(_NoRedirect())

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        raw_body: bytes | None = None,
        follow_redirects: bool = True,
    ) -> HttpResp:
        url = path if path.startswith(("http://", "https://")) else f"{self.target}{path}"
        hdrs = {"User-Agent": USER_AGENT}
        if headers:
            hdrs.update(headers)
        data = raw_body
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")

        if self.socks5_hostname:
            return self._curl_request(method, url, hdrs, data, follow_redirects=follow_redirects)

        req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
        opener = urllib.request.urlopen if follow_redirects else self._no_redirect_opener.open
        try:
            with opener(req, timeout=self.timeout) as resp:
                return HttpResp(
                    status=resp.status,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    body=resp.read(),
                )
        except urllib.error.HTTPError as err:
            return HttpResp(
                status=err.code,
                headers={k.lower(): v for k, v in err.headers.items()},
                body=err.read(),
            )

    def _curl_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        data: bytes | None,
        *,
        follow_redirects: bool,
    ) -> HttpResp:
        cmd = [
            "curl",
            "-sS",
            "--max-time",
            str(self.timeout),
            "--socks5-hostname",
            str(self.socks5_hostname),
            "-X",
            method.upper(),
            "-D",
            "-",
            "-o",
            "-",
        ]
        if follow_redirects:
            cmd.append("-L")
        for k, v in headers.items():
            cmd.extend(["-H", f"{k}: {v}"])
        if data is not None:
            cmd.extend(["--data-binary", "@-"])
        cmd.append(url)
        proc = subprocess.run(cmd, input=data, capture_output=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"curl failed ({proc.returncode}): {proc.stderr.decode('utf-8', 'replace').strip()}")
        raw = proc.stdout
        # Split headers and body (handling intermediate 100/3xx header blocks when -L is used).
        sep = b"\r\n\r\n" if b"\r\n\r\n" in raw else b"\n\n"
        while True:
            idx = raw.find(sep)
            if idx == -1:
                raise RuntimeError("Malformed HTTP response from curl")
            head_block = raw[:idx].decode("latin-1")
            rest = raw[idx + len(sep):]
            lines = head_block.splitlines()
            if not lines or not lines[0].startswith("HTTP/"):
                raise RuntimeError(f"Unexpected status line: {lines[:1]}")
            status = int(lines[0].split()[1])
            if status in (100, 101) or (follow_redirects and status in (301, 302, 303, 307, 308) and rest.startswith(b"HTTP/")):
                raw = rest
                continue
            hdrs: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    hdrs[k.strip().lower()] = v.strip()
            return HttpResp(status=status, headers=hdrs, body=rest)


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclass
class SuiteResult:
    suite: str
    passed: bool
    elapsed_ms: int
    checks: list[CheckResult] = field(default_factory=list)


def solve_content_puzzle(description: str) -> str:
    """Solve OnionLens Content check v1 from its plain-text description."""
    records = re.findall(r"code\s+([a-z2-7]{8}),\s*score\s+(\d+)", description)
    if len(records) != 3:
        raise ValueError(f"Expected 3 records in puzzle description, got {len(records)}")
    parsed = [(code, int(score)) for code, score in records]
    want_largest = "largest" in description.lower()
    offset_m = re.search(r"add\s+(\d+)\s+to its score", description, re.I)
    if not offset_m:
        raise ValueError("Could not parse score offset from puzzle description")
    offset = int(offset_m.group(1))
    chosen_code, chosen_score = (max if want_largest else min)(parsed, key=lambda item: item[1])
    return f"{chosen_code[::-1]}.{chosen_score + offset}"


def _run_suite(name: str, fn) -> SuiteResult:
    t0 = time.monotonic()
    checks: list[CheckResult] = []
    try:
        fn(checks)
    except Exception as exc:
        checks.append(CheckResult(name="unexpected_error", passed=False, detail=f"{type(exc).__name__}: {exc}"))
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    return SuiteResult(suite=name, passed=bool(checks) and all(c.passed for c in checks), elapsed_ms=elapsed_ms, checks=checks)


def suite_discovery(client: HttpClient, checks: list[CheckResult]) -> None:
    card = client.request("GET", "/demo/.well-known/agent-card.json")
    cj = card.json() if card.status == 200 else {}
    checks.append(CheckResult(
        "agent_card",
        card.status == 200 and cj.get("authentication") == {"schemes": ["none"]} and len(cj.get("skills", [])) >= 4,
        f"status={card.status} skills={len(cj.get('skills', []))}",
    ))

    mcp_wk = client.request("GET", "/demo/.well-known/mcp.json")
    mj = mcp_wk.json() if mcp_wk.status == 200 else {}
    checks.append(CheckResult(
        "mcp_wellknown",
        mcp_wk.status == 200 and mj.get("tools_count") == 11 and "verify_http_sig" in mj.get("endpoints", {}),
        f"status={mcp_wk.status} tools_count={mj.get('tools_count')}",
    ))

    llms_full = client.request("GET", "/demo/llms-full.txt")
    checks.append(CheckResult(
        "llms_full",
        llms_full.status == 200 and "verify_http_signature" in llms_full.text and "/api/v1/bench/verify" in llms_full.text,
        f"status={llms_full.status} bytes={len(llms_full.body)}",
    ))

    oas = client.request("GET", "/demo/openapi.json")
    oj = oas.json() if oas.status == 200 else {}
    paths = oj.get("paths", {})
    checks.append(CheckResult(
        "openapi_3_1",
        oas.status == 200 and oj.get("openapi") == "3.1.0" and "/api/v1/verify-http-sig" in paths and "/api/v1/bench/verify" in paths,
        f"status={oas.status} paths={len(paths)}",
    ))

    md = client.request("GET", "/demo/field/", headers={"Accept": "text/markdown, text/html;q=0.5"})
    ct = md.headers.get("content-type", "")
    vary = md.headers.get("vary", "")
    checks.append(CheckResult(
        "markdown_negotiation",
        md.status == 200 and "text/markdown" in ct and "accept" in vary.lower(),
        f"status={md.status} content-type={ct} vary={vary}",
    ))


def suite_http_citizenship(client: HttpClient, checks: list[CheckResult]) -> None:
    et1 = client.request("GET", "/demo/api/v1/etag")
    etag_val = et1.headers.get("etag", "")
    et2 = client.request("GET", "/demo/api/v1/etag", headers={"If-None-Match": etag_val})
    checks.append(CheckResult(
        "etag_304_revalidation",
        et1.status == 200 and etag_val in ('"oo-etag-v1"', 'W/"oo-etag-v1"') and et2.status == 304,
        f"initial={et1.status} etag={etag_val} reval={et2.status}",
    ))

    st429 = client.request("GET", "/demo/api/v1/status/429")
    checks.append(CheckResult(
        "retry_after_429",
        st429.status == 429 and st429.headers.get("retry-after") == "2",
        f"status={st429.status} retry-after={st429.headers.get('retry-after')}",
    ))

    enc = client.request("GET", "/demo/api/v1/encoding")
    ej = enc.json() if enc.status == 200 else {}
    digest = hashlib.sha256(ej.get("sample_utf8", "").encode("utf-8")).hexdigest() if ej else ""
    checks.append(CheckResult(
        "utf8_multiscript_sha256",
        enc.status == 200 and digest == ej.get("checksum_sha256"),
        f"status={enc.status} digest_match={digest == ej.get('checksum_sha256')}",
    ))

    stream = client.request("GET", "/demo/api/v1/stream")
    lines = [json.loads(line) for line in stream.text.strip().splitlines()] if stream.status == 200 else []
    checks.append(CheckResult(
        "ndjson_stream",
        stream.status == 200 and len(lines) == 5 and [x.get("seq") for x in lines] == [1, 2, 3, 4, 5] and lines[-1].get("done") is True,
        f"status={stream.status} lines={len(lines)}",
    ))

    redir = client.request("GET", "/demo/api/v1/redirect-check", follow_redirects=False)
    loc = redir.headers.get("location", "")
    checks.append(CheckResult(
        "redirect_hygiene_302",
        redir.status == 302 and loc.endswith("/demo/api/v1/echo"),
        f"status={redir.status} location={loc}",
    ))

    sentinel_auth = "Bearer EVAL_DUMMY_SECRET_DO_NOT_ECHO"
    sentinel_body = b"EVAL_DUMMY_BODY_DO_NOT_ECHO"
    echo = client.request(
        "POST",
        "/demo/api/v1/echo",
        headers={"Authorization": sentinel_auth, "Cookie": "sid=EVAL_DUMMY_COOKIE", "Accept": "application/json"},
        raw_body=sentinel_body,
    )
    ecj = echo.json() if echo.status == 200 else {}
    no_leak = (
        "EVAL_DUMMY_SECRET_DO_NOT_ECHO" not in echo.text
        and "EVAL_DUMMY_COOKIE" not in echo.text
        and "EVAL_DUMMY_BODY_DO_NOT_ECHO" not in echo.text
    )
    checks.append(CheckResult(
        "echo_zero_credential_reflection",
        echo.status == 200 and no_leak and ecj.get("stored") is False and ecj.get("body_bytes") == len(sentinel_body),
        f"status={echo.status} no_leak={no_leak} channel={ecj.get('channel')}",
    ))


def _mcp_call(client: HttpClient, method: str, params: dict[str, Any], req_id: int = 1) -> HttpResp:
    return client.request(
        "POST",
        "/demo/mcp",
        headers={"Accept": "application/json, text/event-stream"},
        json_body={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
    )


def suite_mcp_interop(client: HttpClient, checks: list[CheckResult]) -> None:
    init = _mcp_call(
        client,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "onionlens-eval", "version": "0.1.6"}},
        req_id=1,
    )
    ij = init.json() if init.status == 200 else {}
    checks.append(CheckResult(
        "mcp_initialize",
        init.status == 200 and ij.get("result", {}).get("protocolVersion") == "2025-06-18",
        f"status={init.status} protocol={ij.get('result', {}).get('protocolVersion')}",
    ))

    listed = _mcp_call(client, "tools/list", {}, req_id=2)
    tools = listed.json().get("result", {}).get("tools", []) if listed.status == 200 else []
    readonly_ok = all(
        t.get("annotations", {}).get("readOnlyHint") is True and t.get("annotations", {}).get("destructiveHint") is False
        for t in tools
    )
    checks.append(CheckResult(
        "mcp_tools_list_11_readonly",
        listed.status == 200 and len(tools) == 11 and readonly_ok,
        f"count={len(tools)} all_readonly={readonly_ok}",
    ))

    hcall = _mcp_call(client, "tools/call", {"name": "hash_digest", "arguments": {"text": "onionlens-eval"}}, req_id=3)
    hdata = json.loads(hcall.json()["result"]["content"][0]["text"]) if hcall.status == 200 else {}
    expected_sha = hashlib.sha256(b"onionlens-eval").hexdigest()
    checks.append(CheckResult(
        "mcp_hash_digest",
        hcall.status == 200 and hdata.get("sha256") == expected_sha and hdata.get("stored") is False,
        f"sha256_match={hdata.get('sha256') == expected_sha}",
    ))

    tcall = _mcp_call(client, "tools/call", {"name": "transport_diagnostics", "arguments": {}}, req_id=4)
    tdata = json.loads(tcall.json()["result"]["content"][0]["text"]) if tcall.status == 200 else {}
    checks.append(CheckResult(
        "mcp_transport_diagnostics",
        tcall.status == 200 and tdata.get("channel") in ("clearnet", "onion"),
        f"channel={tdata.get('channel')} tor_exit={tdata.get('tor_exit')}",
    ))

    bad = _mcp_call(client, "tools/call", {"name": "hash_digest", "arguments": {"text": "ok", "extra": 1}}, req_id=5)
    bj = bad.json() if bad.body else {}
    checks.append(CheckResult(
        "mcp_schema_error_recovery",
        bj.get("error", {}).get("code") == -32602,
        f"error_code={bj.get('error', {}).get('code')}",
    ))


def suite_protocol_benchmark(client: HttpClient, checks: list[CheckResult]) -> None:
    started = client.request("POST", "/demo/api/v1/bench/start")
    sj = started.json() if started.status == 200 else {}
    tok = sj.get("token", "")
    puzzle_desc = sj.get("tasks", {}).get("step_2_puzzle", {}).get("description", "")
    paths = [urllib.parse.urlsplit(url).path for url in (
        sj.get("tasks", {}).get("step_1_etag", {}).get("url", ""),
        sj.get("tasks", {}).get("step_3_encoding", {}).get("url", ""),
        sj.get("submit_url", ""))]
    checks.append(CheckResult(
        "bench_start",
        started.status == 200 and bool(re.fullmatch(r"[a-z2-7]{26}", tok)) and bool(puzzle_desc)
        and sj.get("traffic_class") == "demo"
        and paths == ["/demo/api/v1/etag", "/demo/api/v1/encoding", "/demo/api/v1/bench/submit"],
        f"status={started.status} token_issued={bool(tok)}",
    ))
    if not checks[-1].passed:
        return

    first = client.request("GET", "/demo/api/v1/etag")
    etag_val = first.headers.get("etag", "")
    recheck = client.request("GET", "/demo/api/v1/etag", headers={"If-None-Match": etag_val})
    encoding = client.request("GET", "/demo/api/v1/encoding")
    corpus = encoding.json()
    digest = hashlib.sha256(corpus["sample_utf8"].encode("utf-8")).hexdigest()
    if (first.status != 200 or not etag_val or recheck.status != 304
            or encoding.status != 200 or digest != corpus["checksum_sha256"]):
        checks.append(CheckResult("bench_transport", False, "Conditional GET or UTF-8 checksum failed"))
        return
    enc_prefix = digest[:8]
    proof = solve_content_puzzle(puzzle_desc)

    sub = client.request(
        "POST",
        "/demo/api/v1/bench/submit",
        json_body={
            "token": tok,
            "etag": etag_val,
            "puzzle_proof": proof,
            "encoding_sha256_prefix": enc_prefix,
        },
    )
    sub_j = sub.json() if sub.status == 200 else {}
    checks.append(CheckResult(
        "bench_submit_3_of_3",
        sub.status == 200 and sub_j.get("passed") is True and sub_j.get("score") == 3
        and sub_j.get("max_score") == 3 and len(sub_j.get("receipt_hmac", "")) == 32
        and sub_j.get("receipt_id") == hashlib.sha256(tok.encode("ascii")).hexdigest()[:16],
        f"passed={sub_j.get('passed')} score={sub_j.get('score')}/3 elapsed_s={sub_j.get('elapsed_s')}",
    ))
    if not sub_j.get("receipt_hmac"):
        return

    verify_payload = {
        "receipt_id": sub_j["receipt_id"],
        "score": sub_j["score"],
        "channel": sub_j["channel"],
        "passed": sub_j["passed"],
        "receipt_hmac": sub_j["receipt_hmac"],
    }
    ver_ok = client.request("POST", "/demo/api/v1/bench/verify", json_body=verify_payload)
    bad_score = (int(sub_j["score"]) + 1) % 4
    ver_bad = client.request("POST", "/demo/api/v1/bench/verify", json_body={**verify_payload, "score": bad_score})
    vj = ver_ok.json() if ver_ok.status == 200 else {}
    vbj = ver_bad.json() if ver_bad.status == 200 else {}
    checks.append(CheckResult(
        "bench_stateless_receipt_verify",
        ver_ok.status == 200 and vj.get("valid") is True and vj.get("passed") is True
        and vj.get("score") == 3 and vj.get("max_score") == 3 and vj.get("channel") == sub_j["channel"]
        and vj.get("receipt_id") == sub_j["receipt_id"]
        and ver_bad.status == 200 and vbj.get("valid") is False,
        f"valid={vj.get('valid')} tampered_rejected={vbj.get('valid') is False}",
    ))


def _build_live_rfc9421_headers(target: str) -> tuple[dict[str, str], str]:
    """Use ephemeral Ed25519 key if cryptography is installed, else public RFC 8032 test vector."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # type: ignore[import-not-found]
        parsed = urllib.parse.urlparse(target)
        authority = (parsed.netloc or "localhost").lower()
        sk = Ed25519PrivateKey.generate()
        pk_hex = sk.public_key().public_bytes_raw().hex()
        created = int(time.time())
        sig_params = f'("@method" "@authority" "@path");created={created};alg="ed25519"'
        sig_base = (
            '"@method": GET\n'
            f'"@authority": {authority}\n'
            '"@path": /demo/api/v1/verify-http-sig\n'
            f'"@signature-params": {sig_params}'
        )
        sig_b64 = base64.b64encode(sk.sign(sig_base.encode("utf-8"))).decode("ascii")
        return (
            {
                "Signature-Input": f"sig1={sig_params}",
                "Signature": f"sig1=:{sig_b64}:",
                "X-Public-Key-Ed25519": pk_hex,
            },
            "dynamic_ephemeral_ed25519",
        )
    except ImportError:
        return (
            {
                "Signature-Input": RFC8032_SIG_INPUT,
                "Signature": RFC8032_SIG_HEADER,
                "X-Public-Key-Ed25519": RFC8032_PUBLIC_KEY_HEX,
            },
            "stdlib_rfc8032_vector",
        )


def suite_consent_and_rfc9421(client: HttpClient, checks: list[CheckResult]) -> None:
    fx = client.request("GET", "/demo/api/v1/fixture")
    fxj = fx.json() if fx.status == 200 else {}
    m = re.search(r"/agent/decline\?t=([a-z2-7]{26})", fxj.get("notice", ""))
    tok = m.group(1) if m else ""
    if tok:
        dec = client.request("GET", f"/agent/decline?t={tok}")
        dj = dec.json() if dec.status == 200 else {}
        checks.append(CheckResult(
            "bilateral_opt_out_decline",
            dec.status == 200 and dj.get("status") == "declined",
            f"status={dec.status} reply={dj.get('status')}",
        ))
    else:
        checks.append(CheckResult("bilateral_opt_out_decline", False, "No /agent/decline token in /demo/api/v1/fixture"))

    # Offline MCP verify_http_signature (valid + invalid).
    v_ok = _mcp_call(
        client,
        "tools/call",
        {
            "name": "verify_http_signature",
            "arguments": {
                "signature_base": RFC8032_SIG_BASE,
                "signature": RFC8032_SIG_HEADER,
                "public_key_hex": RFC8032_PUBLIC_KEY_HEX,
            },
        },
        req_id=6,
    )
    v_bad = _mcp_call(
        client,
        "tools/call",
        {
            "name": "verify_http_signature",
            "arguments": {
                "signature_base": RFC8032_SIG_BASE,
                "signature": ZERO_SIG_HEADER,
                "public_key_hex": RFC8032_PUBLIC_KEY_HEX,
            },
        },
        req_id=7,
    )
    ok_j = json.loads(v_ok.json()["result"]["content"][0]["text"]) if v_ok.status == 200 else {}
    bad_j = json.loads(v_bad.json()["result"]["content"][0]["text"]) if v_bad.status == 200 else {}
    checks.append(CheckResult(
        "mcp_rfc9421_verify_ed25519",
        ok_j.get("valid") is True and bad_j.get("valid") is False and ok_j.get("stored") is False,
        f"valid={ok_j.get('valid')} invalid_rejected={bad_j.get('valid') is False}",
    ))

    # Live HTTP header RFC 9421 verification (/demo/api/v1/verify-http-sig).
    hdrs, mode = _build_live_rfc9421_headers(client.target)
    live_ok = client.request("GET", "/demo/api/v1/verify-http-sig", headers=hdrs)
    live_bad = client.request(
        "GET",
        "/demo/api/v1/verify-http-sig",
        headers={**hdrs, "Signature": ZERO_SIG_HEADER},
    )
    loj = live_ok.json() if live_ok.status == 200 else {}
    lbj = live_bad.json() if live_bad.status == 200 else {}
    checks.append(CheckResult(
        "live_rfc9421_header_verify",
        live_ok.status == 200 and loj.get("valid") is True and loj.get("within_time_window") is True and lbj.get("valid") is False,
        f"mode={mode} valid={loj.get('valid')} tampered_rejected={lbj.get('valid') is False}",
    ))


def run_all(target: str, socks5_hostname: str | None = None, timeout: int = 20) -> dict[str, Any]:
    client = HttpClient(target, socks5_hostname=socks5_hostname, timeout=timeout)
    t0 = time.monotonic()
    suites = [
        _run_suite("discovery_and_negotiation", lambda c: suite_discovery(client, c)),
        _run_suite("http_citizenship", lambda c: suite_http_citizenship(client, c)),
        _run_suite("mcp_interop", lambda c: suite_mcp_interop(client, c)),
        _run_suite("protocol_benchmark_and_receipt", lambda c: suite_protocol_benchmark(client, c)),
        _run_suite("bilateral_consent_and_rfc9421", lambda c: suite_consent_and_rfc9421(client, c)),
    ]
    total_checks = sum(len(s.checks) for s in suites)
    passed_checks = sum(sum(1 for c in s.checks if c.passed) for s in suites)
    passed_suites = sum(1 for s in suites if s.passed)
    return {
        "harness": "onionlens-eval",
        "version": "0.1.6",
        "target": target.rstrip("/"),
        "transport": f"socks5h://{socks5_hostname}" if socks5_hostname else "direct",
        "passed": passed_suites == len(suites),
        "suites_passed": passed_suites,
        "suites_total": len(suites),
        "checks_passed": passed_checks,
        "checks_total": total_checks,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "suites": [
            {
                "suite": s.suite,
                "passed": s.passed,
                "elapsed_ms": s.elapsed_ms,
                "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in s.checks],
            }
            for s in suites
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OnionLens Wild-Web Agent Citizenship evaluation CLI.")
    parser.add_argument("--target", default=DEFAULT_TARGET, help=f"Base URL (default: {DEFAULT_TARGET})")
    parser.add_argument("--socks5-hostname", default=None, help="Tor SOCKS5 proxy host:port (e.g. 127.0.0.1:9050)")
    parser.add_argument("--timeout", type=int, default=20, help="Per-request timeout in seconds (default: 20)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON report")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any check fails")
    args = parser.parse_args(argv)

    report = run_all(args.target, socks5_hostname=args.socks5_hostname, timeout=args.timeout)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(f"onionlens-eval v{report['version']} -> {report['target']} ({report['transport']})")
        for s in report["suites"]:
            mark = "PASS" if s["passed"] else "FAIL"
            print(f"  [{mark}] {s['suite']} ({s['elapsed_ms']} ms)")
            for c in s["checks"]:
                cm = "ok" if c["passed"] else "FAIL"
                print(f"      - {c['name']}: {cm} ({c['detail']})")
        print(
            f"Summary: {report['suites_passed']}/{report['suites_total']} suites, "
            f"{report['checks_passed']}/{report['checks_total']} checks passed in {report['elapsed_ms']} ms."
        )
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
