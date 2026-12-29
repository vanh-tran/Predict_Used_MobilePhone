"""Local HTTP API for the extension. Loopback only, and no CORS headers on purpose."""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import score

HOST = "127.0.0.1"
PORT = 8600
MAX_IDS = 30
AD_ID = re.compile(r"[0-9]{1,12}")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        try:
            if url.path == "/health":
                return self.reply(200, {"ok": True})
            if url.path == "/score":
                return self.reply(200, self.score_many(query))
            if url.path.startswith("/ad/"):
                return self.reply(200, self.one_ad(url.path[len("/ad/"):], query))
            return self.reply(404, {"error": "not found"})
        except ValueError as error:
            return self.reply(400, {"error": str(error)})
        except (BrokenPipeError, ConnectionError):
            return None
        except Exception as error:
            print(f"error: {type(error).__name__}", flush=True)
            return self.reply(500, {"error": "server error"})

    def score_many(self, query):
        ids = query.get("ids", "").split(",")
        if len(ids) > MAX_IDS or not all(AD_ID.fullmatch(i) for i in ids):
            raise ValueError(f"ids: 1 to {MAX_IDS} numbers")
        model, date = score.check_settings(query.get("model"), query.get("date"))
        results = self.server.pool.map(lambda i: score.score_ad(i, model, date), ids)
        return dict(zip(ids, results))

    def one_ad(self, list_id, query):
        if not AD_ID.fullmatch(list_id):
            raise ValueError("ad id must be a number")
        model, date = score.check_settings(query.get("model"), query.get("date"))
        return score.detail(list_id, model, date)

    def reply(self, status, body):
        payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option lets two servers share a port, so keep it off there.
    allow_reuse_address = os.name != "nt"

    def __init__(self, address):
        super().__init__(address, Handler)
        self.pool = ThreadPoolExecutor(max_workers=8)

    def server_close(self):
        super().server_close()
        self.pool.shutdown(wait=False, cancel_futures=True)


def make_server(port=PORT):
    return Server((HOST, port))
