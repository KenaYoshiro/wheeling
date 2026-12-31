A REST API for notes, stored in the SQLite file given by `--db`:

- `serve --db FILE --port PORT` listens on 127.0.0.1:
  - `POST /notes` with `{"title": "...", "body": "..."}` answers 201 with the note: `{"id", "title", "body"}`. An empty or missing
    title answers 400.
  - `GET /notes` answers an array of the notes, oldest first; `GET /notes?q=TEXT` only those whose title or body contains TEXT,
    ignoring case.
  - `GET /notes/ID`, `PUT /notes/ID` and `DELETE /notes/ID` (204) work on one note, and answer 404 if it doesn't exist.
  - Each request writes one JSON line to stderr with at least `method`, `path` and `status`.
- `count --db FILE` prints how many notes there are.
