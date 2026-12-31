`scan FOLDER [--min-size BYTES] [--exclude GLOB ...]` finds files with identical contents in a folder and its subfolders and
prints JSON: `{"groups": [{"size": BYTES, "files": ["a.txt", "sub/b.txt"]}], "wasted": BYTES}`.

- Paths are relative to FOLDER with `/` separators, sorted. Groups are sorted by wasted space, largest first, where a group
  wastes its size times the number of extra copies.
- Empty files and symbolic links are ignored. `--min-size` skips smaller files; `--exclude` skips paths that match (`*.log`
  in any folder, `cache/**`).
- Files that can't be read are reported on stderr, and the scan goes on.
