#!/usr/bin/env python3
"""Static server with gzip -6 for YGG measurements (plan 2.1). WS-1 original; copies byte-identical.

Usage: serve_gzip.py ROOT PORT [--mount /prefix/=DIR ...]
- ROOT is served at "/", each --mount maps a URL prefix to another directory (the 4 sites on one origin).
- Text responses are gzip-compressed at level 6 when the client sends Accept-Encoding: gzip.
- Missing paths return the ROOT /404.html body with status 404.
Do not use `python3 -m http.server` for weight measurements (no compression).
"""
from __future__ import annotations

import argparse
import gzip
import mimetypes
import posixpath
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

COMPRESSIBLE = ("text/", "application/javascript", "application/json", "application/xml", "image/svg+xml")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("font/woff2", ".woff2")


def make_handler(root: Path, mounts: list[tuple[str, Path]]):
    mounts = sorted(mounts, key=lambda m: -len(m[0]))

    class Handler(BaseHTTPRequestHandler):
        server_version = "ygg-serve-gzip"

        def log_message(self, fmt, *args):  # quiet
            pass

        def _resolve(self, url_path: str) -> Path | None:
            path = posixpath.normpath(urllib.parse.unquote(url_path.split("?", 1)[0].split("#", 1)[0]))
            if url_path.endswith("/") and not path.endswith("/"):
                path += "/"
            base, rel = root, path
            for prefix, d in mounts:
                p = prefix.rstrip("/")
                if path == p or path.startswith(p + "/"):
                    base, rel = d, path[len(p):] or "/"
                    break
            target = (base / rel.lstrip("/")).resolve()
            try:
                target.relative_to(base.resolve())
            except ValueError:
                return None
            if target.is_dir():
                if not url_path.split("?", 1)[0].endswith("/"):
                    return target  # caller redirects
                target = target / "index.html"
            return target if target.is_file() else None

        def _send(self, status: int, body: bytes, ctype: str, head_only: bool = False):
            gz = "gzip" in (self.headers.get("Accept-Encoding") or "") and ctype.startswith(COMPRESSIBLE)
            if gz:
                body = gzip.compress(body, compresslevel=6, mtime=0)
            self.send_response(status)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("json") or ctype.endswith("javascript") else ""))
            if gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def do_GET(self, head_only: bool = False):
            target = self._resolve(self.path)
            if target is not None and target.is_dir():
                self.send_response(301)
                self.send_header("Location", self.path.split("?", 1)[0] + "/")
                self.end_headers()
                return
            if target is None:
                nf = root / "404.html"
                body = nf.read_bytes() if nf.is_file() else b"<!doctype html><title>404</title><h1>404</h1>"
                return self._send(404, body, "text/html", head_only)
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, target.read_bytes(), ctype, head_only)

        def do_HEAD(self):
            self.do_GET(head_only=True)

    return Handler


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("port", type=int)
    ap.add_argument("--mount", action="append", default=[], help="/prefix/=DIR")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args(argv)
    mounts = []
    for m in a.mount:
        prefix, _, d = m.partition("=")
        mounts.append((prefix, Path(d)))
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(Path(a.root), mounts))
    print(f"serve_gzip: http://{a.host}:{a.port}/ root={a.root} mounts={len(mounts)}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
