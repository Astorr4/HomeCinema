from concurrent.futures import ThreadPoolExecutor, as_completed, wait
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
from urllib.parse import urlsplit

import homecinema_ratings
from lampa_tmdb import IMAGE_PATH, PATH, Tmdb


def load_response(_key, fetch, _ttl):
    return fetch()


relay = Tmdb(load_response)
images = (
    Tmdb(load_response, host="image.tmdb.org"),
    Tmdb(load_response, host="nl.imagetmdb.com"),
)


image_workers = ThreadPoolExecutor(max_workers=32)
image_unavailable = (502, "text/plain", b"")


def fetch_image(upstream, endpoint):
    try:
        return upstream.get_image(endpoint)
    except (OSError, ValueError, http.client.HTTPException):
        return image_unavailable


def get_first_image(endpoint):
    primary = image_workers.submit(fetch_image, images[0], endpoint)
    done, _ = wait((primary,), timeout=0.35)
    if done and primary.result()[0] == 200:
        return primary.result()
    fallback = image_workers.submit(fetch_image, images[1], endpoint)
    not_found = None
    for future in as_completed((primary, fallback)):
        response = future.result()
        if response[0] == 200:
            primary.cancel()
            fallback.cancel()
            return response
        if response[0] in (404, 410):
            not_found = response
    return not_found or image_unavailable


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        target = urlsplit(self.path)
        if target.path == homecinema_ratings.PATH:
            try:
                status, payload = 200, homecinema_ratings.ratings(target.query)
            except ValueError:
                status, payload = 400, {}
            except (OSError, http.client.HTTPException):
                status, payload = 502, {}
            self.reply(status, "application/json; charset=utf-8", json.dumps(payload).encode())
            return
        image = IMAGE_PATH.fullmatch(target.path)
        if image:
            self.send_image(image["endpoint"])
            return
        match = PATH.fullmatch(target.path)
        if not match:
            self.send_error(404)
            return
        try:
            status, payload = relay.get(match["endpoint"], target.query)
        except ValueError:
            status, payload = 400, {}
        except (OSError, http.client.HTTPException):
            status, payload = 502, {}
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.reply(status, "application/json; charset=utf-8", body)

    def send_image(self, endpoint):
        self.reply(*get_first_image(endpoint))

    def reply(self, status, mime, body):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


ThreadingHTTPServer(("127.0.0.1", 19097), Handler).serve_forever()
