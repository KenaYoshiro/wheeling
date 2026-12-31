A web server started with `serve --db FILE --port PORT` (listening on 127.0.0.1), with these routes:

- `POST /links` with JSON `{"url": "https://..."}` answers 201 with `{"code": "..."}`. Anything that isn't an http or
  https URL answers a 4xx status.
- `GET /CODE` redirects to the URL (status 301, 302, 307 or 308) and counts the click. An unknown code answers 404.
- `GET /CODE/qr.png` answers a PNG image (`image/png`) of a QR code holding the original URL.
- `GET /CODE/stats` answers JSON `{"clicks": N, "browsers": {"Firefox": N, ...}}`, with browser families read from the
  User-Agent header (Firefox, Chrome, Safari, Edge...).

Links and clicks survive a restart.
