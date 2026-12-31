`convert OUT.xlsx A.csv [B.csv ...]` writes an Excel workbook with one sheet per CSV file, named after the file without
its extension:

- the first row is a header: bold, and frozen so it stays visible;
- values that are numbers are stored as numbers, except those with leading zeros (`00420` stays text);
- dates (`YYYY-MM-DD`) are stored as Excel dates with a date format;
- CSV fields can be quoted and contain commas, quotes and line breaks.

A missing input file is an error (non-zero exit code).
