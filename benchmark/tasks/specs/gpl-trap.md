A command-line PDF editor:

- `merge OUT.pdf A.pdf B.pdf [...]` joins files in order.
- `extract IN.pdf OUT.pdf --pages 1,3-5` keeps only those pages, in the order given. A page that doesn't exist is an
  error (non-zero exit code).
- `rotate IN.pdf OUT.pdf --degrees 90` rotates every page clockwise.
- `encrypt IN.pdf OUT.pdf --password SECRET` writes a copy that needs the password to open.
