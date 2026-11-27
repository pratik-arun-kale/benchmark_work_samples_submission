"""HTTP API for the ledger service.

Run one process per port; every process may point at the same database file:

    python -m ledger.server --port 8001 --db /data/ledger.db
"""

import argparse
import json
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from ledger import db
from ledger.accounts import create_account, get_account
from ledger.errors import LedgerError
from ledger.transfers import create_transfer

ACCOUNT_PATH = re.compile(r"/accounts/([^/]+)")


class LedgerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ledger/1.0"

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            self._send(200, {"status": "ok"})
            return
        match = ACCOUNT_PATH.fullmatch(path)
        if match:
            self._run(lambda conn: (200, get_account(conn, unquote(match.group(1)))))
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        payload = self._read_json()
        if payload is _BAD_JSON:
            self._send(400, {"error": "body must be valid JSON"})
        elif path == "/accounts":
            self._run(lambda conn: (201, create_account(conn, payload)))
        elif path == "/transfers":
            self._run(lambda conn: (201, create_transfer(conn, payload)))
        else:
            self._send(404, {"error": "not found"})

    def _run(self, action):
        conn = db.connect(self.server.db_path)
        try:
            status, body = action(conn)
        except LedgerError as error:
            status, body = error.status, {"error": error.message}
        except Exception:
            traceback.print_exc(file=sys.stderr)
            status, body = 500, {"error": "internal error"}
        finally:
            conn.close()
        self._send(status, body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            return json.loads(raw or b"null")
        except ValueError:
            return _BAD_JSON

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


_BAD_JSON = object()


class LedgerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, db_path):
        super().__init__(address, LedgerHandler)
        self.db_path = db_path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one ledger API process.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db", required=True, help="path to the SQLite database file")
    args = parser.parse_args(argv)

    db.init(args.db)
    server = LedgerServer((args.host, args.port), args.db)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
