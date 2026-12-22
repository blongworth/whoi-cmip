"""http_session.session: retries transient failures, not others."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from whoi_cmip.http_session import session


class Server:
    """Answers each request with the next (status, headers) in ``script``,
    then 200 forever; records request paths and methods."""

    def __init__(self, script):
        self.script = list(script)
        self.seen: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, body: bool):
                outer.seen.append((self.command, self.path))
                status, headers = outer.script.pop(0) if outer.script else (200, {})
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "2")
                self.end_headers()
                if body:
                    self.wfile.write(b"ok")

            def do_GET(self):
                self._reply(True)

            def do_HEAD(self):
                self._reply(False)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/f.nc"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    made = []

    def make(*script):
        s = Server(script)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()


def fast(**kw):
    return session("whoi-cmip (test)", backoff=0.0, **kw)


def test_retries_server_errors_then_succeeds(server):
    srv = server((503, {}), (502, {}))
    r = fast().get(srv.url, timeout=5)
    assert r.status_code == 200 and r.text == "ok"
    assert len(srv.seen) == 3


def test_gives_up_after_retries(server):
    srv = server(*[(500, {})] * 10)
    r = fast(retries=2).get(srv.url, timeout=5)
    assert r.status_code == 500  # returned, not raised; callers raise_for_status
    assert len(srv.seen) == 3
    with pytest.raises(requests.HTTPError):
        r.raise_for_status()


def test_honors_retry_after(server, monkeypatch):
    waits = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", waits.append)
    srv = server((429, {"Retry-After": "7"}))
    r = fast().get(srv.url, timeout=5)
    assert r.status_code == 200
    assert 7 in waits


def test_does_not_retry_client_errors(server):
    srv = server((404, {}), (403, {}))
    r = fast().get(srv.url, timeout=5)
    assert r.status_code == 404
    assert len(srv.seen) == 1


def test_retries_head(server):
    srv = server((503, {}))
    r = fast().head(srv.url, timeout=5)
    assert r.status_code == 200
    assert [m for m, _ in srv.seen] == ["HEAD", "HEAD"]


def test_retries_connection_refused(monkeypatch, caplog):
    waits = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", waits.append)
    s = session("whoi-cmip (test)", retries=2, backoff=1.0)
    with pytest.raises(requests.ConnectionError):
        s.get("http://127.0.0.1:9/", timeout=2)  # port 9 (discard): refused
    assert sum("Retrying" in r.message for r in caplog.records) == 2
    assert waits == [2.0]  # first retry at once, then backoff x 2


def test_user_agent(server):
    s = session("whoi-cmip (test)")
    assert s.headers["User-Agent"] == "whoi-cmip (test)"
