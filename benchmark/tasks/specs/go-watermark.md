`stamp IN.pdf OUT.pdf --text DRAFT [--pages 1,3-5]` writes a copy of a PDF with the text drawn diagonally across each page (or
only the pages given), large, grey and half transparent. The original text stays selectable, and the watermark is real text too.
A page that doesn't exist, or a file that isn't a PDF, is an error (non-zero exit code).
