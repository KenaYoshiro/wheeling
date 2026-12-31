A command-line invoicing tool that keeps its data in the file given by `--db FILE`:

- `create --db FILE --client NAME --item "DESCRIPTION:QUANTITY:UNIT_PRICE" [--item ...] [--tax PERCENT]` saves an
  invoice and prints JSON: `{"id": 1, "total": "120.00"}`. Ids count up from 1. The total includes tax, rounded
  half up to cents.
- `list --db FILE` prints a JSON array of `{"id", "client", "total", "paid"}`.
- `pay --db FILE ID` marks an invoice as paid. An unknown id is an error (non-zero exit code).
- `pdf --db FILE ID OUT.pdf` writes the invoice as a PDF with the client, every item's description and the total.
  Client names can contain accents (é, ü, ñ).
