A command-line tool for product names in any language:

- `slug NAME` prints an ASCII URL slug: lower case, words joined by single hyphens, other scripts transliterated
  (`Crème Brûlée 2×` starts with `creme-brulee-2`; `Москва` gives `moskva`; Greek, Chinese and others also give letters).
- `duplicates FILE.xlsx --threshold 90` reads the product names in the first column of the first sheet (the first row is
  a header) and prints a JSON array of `[NAME_A, NAME_B, SCORE]` for every pair whose similarity, from 0 to 100, reaches
  the threshold. Case, accents, punctuation and word order don't matter: `USB Cable, 2m` and `2m usb càble` score 100.
