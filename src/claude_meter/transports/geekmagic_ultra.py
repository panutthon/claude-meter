"""HTTP upload to a GeeKmagic SmallTV-Ultra.

The Ultra firmware (verified on Ultra-V9.0.54) uses a different API from
the plain SmallTV:
  - POST /doUpload?dir=/gif     multipart field "file" -> 80x80 GIF shown
                                on the "Weather Clock Today" theme (1)
  - GET  /set?gif=/gif/<name>   select which GIF that theme shows
  - POST /doUpload?dir=/image/  multipart field "file" -> 240x240 JPEG in
                                the photo album
  - GET  /set?theme=3           switch to the Photo Album theme
  - GET  /set?img=/image/<name> select which album image is shown
  - GET  /filelist?dir=<dir>    HTML listing, used to confirm uploads
Uploading a file with an existing name overwrites it, so we always reuse
one name per mode and never grow the device's filesystem.

The ESP8266 serves one request at a time; requests are spaced out, and a
response that is cut off mid-way is verified against /filelist instead of
being treated as a failure.
"""
from __future__ import annotations

import io
import json
import time
from urllib.parse import quote

import requests
from PIL import Image

REQUEST_GAP_SEC = 0.4
GIF_NAME   = "claude.gif"
PHOTO_NAME = "claude.jpg"
PHOTO_GIF_NAME = "claude.gif"           # animated card (photo240 + gif_path)
GIF_DIR    = "/gif"
PHOTO_DIR  = "/image/"
PHOTO_THEME = 3

_TRANSIENT = (requests.ConnectionError, requests.exceptions.ChunkedEncodingError)


class GeekmagicUltraTransport:
    def __init__(self, host: str, mode: str):
        if mode not in ("gif80", "photo240"):
            raise ValueError(f"unsupported mode for geekmagic-ultra: {mode!r}")
        if not host.startswith("http"):
            host = f"http://{host}"
        self._base = host.rstrip("/")
        self._mode = mode
        self._theme_set = False
        self._last_req = 0.0

    def push(self, payload: bytes) -> int:
        if self._mode == "gif80":
            return self._push_gif(payload)
        return self._push_photo(payload)

    def _push_gif(self, payload: bytes) -> int:
        body = to_gif(payload, (80, 80))
        self._upload(GIF_DIR, GIF_NAME, body, "image/gif")
        self._get(f"/set?gif={quote(f'{GIF_DIR}/{GIF_NAME}', safe='')}")
        return len(body)

    def _push_photo(self, payload: bytes) -> int:
        if payload[:4] == b"GIF8":
            # Animated card: already 240x240, re-encoding would drop frames.
            body, name, ctype = payload, PHOTO_GIF_NAME, "image/gif"
        else:
            body, name, ctype = to_jpeg(payload, (240, 240)), PHOTO_NAME, "image/jpeg"
        self._upload(PHOTO_DIR, name, body, ctype)
        # Switching theme persists a setting; do it once per process
        # rather than on every push.
        if not self._theme_set:
            self._disable_album_autoplay()
            self._get(f"/set?theme={PHOTO_THEME}")
            self._theme_set = True
        self._get(f"/set?img={quote(f'{PHOTO_DIR}{name}', safe='')}")
        return len(body)

    def _disable_album_autoplay(self) -> None:
        """Stop the album cycling to the user's other photos.

        Only writes when autoplay is on, and keeps the user's interval.
        """
        try:
            album = json.loads(self._get("/album.json"))
        except (ValueError, requests.RequestException):
            return
        if not album.get("autoplay"):
            return
        interval = album.get("i_i", 30)
        self._get(f"/set?i_i={interval}&autoplay=0")

    def _upload(self, directory: str, name: str, body: bytes, ctype: str) -> None:
        url = f"{self._base}/doUpload?dir={directory}"
        self._pace()
        try:
            resp = requests.post(
                url,
                files={"file": (name, body, ctype)},
                timeout=(5, 20),
                stream=True,
            )
            try:
                resp.raise_for_status()
            finally:
                resp.close()
        except _TRANSIENT:
            # The device often drops the connection after a good write.
            # Trust the file listing, not the broken response.
            if not self._file_exists(directory, name):
                raise
        finally:
            self._last_req = time.monotonic()

    def _file_exists(self, directory: str, name: str) -> bool:
        path = f"{directory.rstrip('/')}/{name}"
        try:
            html = self._get(f"/filelist?dir={directory}")
        except _TRANSIENT:
            return False
        return f"'{path}'" in html

    def _get(self, path: str) -> str:
        self._pace()
        try:
            resp = requests.get(f"{self._base}{path}", timeout=(5, 10))
            resp.raise_for_status()
            return resp.text
        finally:
            self._last_req = time.monotonic()

    def _pace(self) -> None:
        wait = REQUEST_GAP_SEC - (time.monotonic() - self._last_req)
        if wait > 0:
            time.sleep(wait)


def _decode(payload: bytes, size: tuple[int, int]) -> Image.Image:
    img = Image.open(io.BytesIO(payload)).convert("RGB")
    if img.size != size:
        img = img.resize(size, Image.LANCZOS)
    return img


def to_gif(payload: bytes, size: tuple[int, int]) -> bytes:
    """Re-encode a rendered frame as a single-frame palette GIF."""
    img = _decode(payload, size)
    # The card uses a handful of flat colours; 32 is plenty and keeps
    # the file tiny (fewer bytes written to flash per push).
    pal = img.quantize(colors=32, method=Image.Quantize.MEDIANCUT,
                       dither=Image.Dither.NONE)
    buf = io.BytesIO()
    pal.save(buf, format="GIF", optimize=True)
    return buf.getvalue()


def to_jpeg(payload: bytes, size: tuple[int, int]) -> bytes:
    """Re-encode as a plain baseline JPEG the Ultra's decoder accepts."""
    img = _decode(payload, size)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, progressive=False, optimize=False)
    return buf.getvalue()
