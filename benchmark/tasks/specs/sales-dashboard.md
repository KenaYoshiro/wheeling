`render SALES.csv OUT.html --title TITLE` turns a CSV with the columns `date,product,region,amount` into one HTML file that
works offline (no requests to other servers; scripts and styles inline):

- the title as the page's `<title>` and main heading;
- a chart of total sales per month (an `<svg>` or `<canvas>`);
- a table with one row per product and its total, highest first, formatted with two decimals and thousands separators
  (`1,234.50`). The rows are in the HTML itself, not only added by a script.

Fields can be quoted and contain commas, quotes and line breaks. Text from the file is escaped.
