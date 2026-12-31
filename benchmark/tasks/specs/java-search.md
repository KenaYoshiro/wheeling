Full-text search over a folder of English text files:

- `index FOLDER --index DIR` indexes every `.txt` file in FOLDER and its subfolders, and prints JSON `{"documents": N}`. Running it
  again replaces the old index, so deleted files disappear.
- `search QUERY --index DIR [--limit N]` prints a JSON array of `{"path", "score"}`, best match first, with paths relative to the
  indexed folder. Words match in any form (`running` finds `runs`), ignoring case. Several words find files with any of them, and
  files with more of them rank higher. Words in double quotes must appear next to each other. `-word` leaves out files with that word.
