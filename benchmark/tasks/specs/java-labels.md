`labels PRODUCTS.csv OUTDIR` makes a label image for each product. The CSV has the columns `sku,name,url` in any order; fields can
be quoted and contain commas and quotes.

For each row it writes `OUTDIR/SKU.png`: a QR code holding the URL, with the product's name printed below it, on a white
background and at least 300 pixels wide. It prints a JSON array of the files written, in the CSV's order. A row without a sku or
url is skipped with a message on stderr, and the exit code is then 3 after the other labels are written.
