A command-line indexer for a folder of music:

- `scan FOLDER --db FILE` reads the tags of every MP3 and FLAC file in FOLDER and its subfolders into the index, and
  prints JSON `{"files": N}`. Files it can't read are skipped, not fatal. Scanning again doesn't duplicate anything.
- `search TEXT --db FILE` prints a JSON array of `{"path", "artist", "title", "album"}` for tracks whose artist, title or
  album contains TEXT, ignoring case. Tags a file doesn't have are null.
