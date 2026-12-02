# -*- coding: utf-8 -*-
"""Jellyfin 图片上传版本自适应：12.x(Base64) / 旧版(raw) / 缓存 / 错误可读。"""
import base64
import http.server
import json
import os
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import poster_meta as PM  # noqa: E402

OK, FAIL = [], []


def add(name, cond, detail=""):
    (OK if cond else FAIL).append(name)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name,
                       (" · " + detail) if detail else ""))


def hdr(text):
    print("\n" + text)


JPEG = b"\xff\xd8\xff\xdb" + b"0123456789" * 32 + b"\xff\xd9"


class FakeJF(http.server.BaseHTTPRequestHandler):
    """strict='b64' 模拟 12.4；strict='raw' 模拟旧版。"""
    protocol_version = "HTTP/1.1"
    reqs = []

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        FakeJF.reqs.append(("GET", self.path, b""))
        if self.path.startswith("/System/Info/Public"):
            return self._send(200, json.dumps({"Version": self.server.version}).encode())
        return self._send(404, b"{}")

    def do_POST(self):
        body = self._body()
        FakeJF.reqs.append(("POST", self.path, body))
        if "/Images/" not in self.path:
            return self._send(200, b"{}")
        if self.server.strict == "b64":
            try:
                decoded = base64.b64decode(body, validate=True)
            except Exception:
                return self._send(500, b"FormatException: invalid base64", "text/plain")
            if decoded != JPEG:
                return self._send(500, b"FormatException: decoded bytes differ", "text/plain")
        else:
            if body != JPEG:
                return self._send(400, b"Incorrect ContentType.", "text/plain")
        return self._send(204)


def serve(strict, version):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeJF)
    srv.strict, srv.version = strict, version
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def base_of(srv):
    return "http://127.0.0.1:%d" % srv.server_address[1]


def posts(srv):
    return [x for x in FakeJF.reqs if x[0] == "POST" and "/Images/" in x[1]]


d = tempfile.mkdtemp(prefix="jfcompat-")
poster = os.path.join(d, "ABC-123-poster.jpg")
with open(poster, "wb") as f:
    f.write(JPEG)
empty = os.path.join(d, "empty.jpg")
open(empty, "wb").close()

hdr("A · Jellyfin 12.4（Base64 body）")
s = serve("b64", "12.4.0")
FakeJF.reqs = []
cfg = {"jellyfin_url": base_of(s), "jellyfin_token": "t"}
ok, msg = PM.upload_poster(cfg, "item-1", poster)
add("A1 12.4 服务器：base64 优先上传成功", ok and len(posts(s)) == 1, msg[:90])
add("A2 请求体是纯 Base64（非 raw / 非 multipart）",
    bool(posts(s)) and base64.b64decode(posts(s)[0][2], validate=True) == JPEG)
add("A3 成功原因带版本与接口",
    "12.4.0" in msg and "/Images/Primary" in msg and "base64" in msg, msg[:90])
FakeJF.reqs = []
PM.upload_poster(cfg, "item-2", poster)
add("A4 同地址第二次直接走缓存模式（不再试错）", len(posts(s)) == 1)
s.shutdown()

hdr("B · 旧版 Jellyfin（raw body）")
s2 = serve("raw", "10.8.13")
FakeJF.reqs = []
cfg2 = {"jellyfin_url": base_of(s2), "jellyfin_token": "t"}
ok2, msg2 = PM.upload_poster(cfg2, "item-3", poster)
add("B1 旧版：base64 被拒后 raw 兜底成功", ok2 and len(posts(s2)) == 2, msg2[:90])
add("B2 第一次 base64、第二次 raw",
    len(posts(s2)) == 2 and posts(s2)[0][2] != JPEG and posts(s2)[1][2] == JPEG)
add("B3 成功原因标出 raw 模式", "raw" in msg2 and "10.8.13" in msg2, msg2[:90])
s2.shutdown()

hdr("C · 失败路径可读")
s3 = serve("b64", "12.4.0")
cfg3 = {"jellyfin_url": base_of(s3), "jellyfin_token": "t"}
ok3, msg3 = PM.upload_poster(cfg3, "item-4", empty)
add("C1 0 字节图拒绝上传", not ok3 and "0 字节" in msg3, msg3[:90])
ok4, msg4 = PM.upload_poster(cfg3, "item-4", os.path.join(d, "missing.jpg"))
add("C2 文件不存在有明确原因", not ok4 and "不存在" in msg4, msg4[:90])
PM._UPLOAD_MODE_CACHE.pop(base_of(s3), None)
class BadJF(FakeJF):
    def do_POST(self):
        body = self._body()
        FakeJF.reqs.append(("POST", self.path, body))
        return self._send(500, b"disk full", "text/plain")
s4 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), BadJF)
s4.strict, s4.version = "b64", "12.4.0"
threading.Thread(target=s4.serve_forever, daemon=True).start()
cfg4 = {"jellyfin_url": base_of(s4), "jellyfin_token": "t"}
ok5, msg5 = PM.upload_poster(cfg4, "item-5", poster)
add("C3 全部失败：原因含版本/接口/HTTP/本地路径/字节数",
    not ok5 and all(x in msg5 for x in ("12.4.0", "/Images/Primary", "HTTP 500",
                                        poster, str(len(JPEG)))), msg5[:120])
s3.shutdown()
s4.shutdown()

print("合计：%d / %d" % (len(OK), len(OK) + len(FAIL)))
sys.exit(1 if FAIL else 0)
