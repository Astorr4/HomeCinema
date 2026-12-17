#!/usr/bin/env python3
"""Issue download tickets behind HomeCinema's existing reverse-proxy authentication."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from subprocess import SubprocessError
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

from homecinema_auth import DOWNLOAD_PREFIX, DownloadTickets, parse_resource
from homecinema_chapters import PATH as CHAPTERS_PATH, PROBES, introdb_segments, parse_file


VIDEO_EXTENSIONS = frozenset(
    "mkv mp4 m4v webm mov avi wmv mpg mpeg ts m2ts vob divx asf 3gp rm rmvb mts trp tp dat".split()
)
TICKET_PATH = "/homecinema-download-ticket"


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def finish_response(self, status, payload=None, headers=None):
        body = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_POST(self):
        if self.path != TICKET_PATH:
            return self.finish_response(405)
        if self.headers.get("Sec-Fetch-Site") not in {None, "same-origin"}:
            return self.finish_response(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid request")
            data = json.loads(self.rfile.read(length))
            parsed = parse_resource(data.get("target") if isinstance(data, dict) else None, "download")
            if not parsed:
                raise ValueError("Invalid target")
            name = unquote(parsed[0].path)[len(DOWNLOAD_PREFIX):]
            if len(name) > 180 or name.rpartition(".")[2].lower() not in VIDEO_EXTENSIONS:
                raise ValueError("Invalid video file")
            file_hash, index, size = parsed[2]
            payload = json.dumps({"action": "get", "hash": file_hash}).encode()
            request = Request("http://127.0.0.1:8090/torrents", data=payload,
                              headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=4) as response:
                metadata = json.loads(response.read(4 * 1024 * 1024))
            if not any(str(entry.get("id")) == index and str(entry.get("length")) == size
                       for entry in metadata.get("file_stats") or []):
                return self.finish_response(404)
            link = self.server.tickets.download(parsed)
        except (ValueError, UnicodeError):
            return self.finish_response(400)
        except (OSError, URLError):
            return self.finish_response(502)
        self.finish_response(200, {"url": link}, {"Cache-Control": "no-store"})

    def do_GET(self):
        if self.path.partition("?")[0] == CHAPTERS_PATH:
            return self.get_chapters()
        parsed = parse_resource(self.path, "download")
        if not parsed:
            return self.finish_response(404)
        file_hash = self.server.tickets.download_hash(parsed[2])
        if not file_hash:
            return self.finish_response(404)
        query = urlencode({"link": file_hash, "index": parsed[2][1], "play": "1"})
        self.finish_response(200, headers={
            "X-Accel-Redirect": "/_homecinema-download-stream?" + query,
        })

    def get_chapters(self):
        try:
            file_hash, index, episode = parse_file(urlsplit(self.path).query)
        except ValueError:
            return self.finish_response(400)
        if episode is None:
            return self.finish_response(200, {"segments": []}, {"Cache-Control": "private, no-store"})
        if not PROBES.acquire(blocking=False):
            return self.finish_response(503)
        try:
            segments = introdb_segments(file_hash, index, episode)
        except FileNotFoundError:
            return self.finish_response(404)
        except HTTPError as error:
            return self.finish_response(404 if error.code == 404 else 502)
        except (OSError, SubprocessError, ValueError):
            return self.finish_response(502)
        finally:
            PROBES.release()
        self.finish_response(200, {"segments": segments}, {"Cache-Control": "private, no-store"})

    def do_HEAD(self):
        if self.path.partition("?")[0] == CHAPTERS_PATH:
            return self.finish_response(405)
        self.do_GET()

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    tickets = DownloadTickets(Path(os.environ["STATE_DIRECTORY"]) / "tickets.sqlite3")
    with ThreadingHTTPServer(("127.0.0.1", 19096), Handler) as server:
        server.tickets = tickets
        server.serve_forever()
