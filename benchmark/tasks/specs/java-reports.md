`report ORDERS.json OUT.pdf` turns a JSON array of orders into a PDF report. An order is
`{"id": 1, "customer": "Zoë Kim", "date": "2025-03-01", "lines": [{"product": "Lamp", "quantity": 2, "price": "19.99"}]}`.

The report has a line per order with its id, customer, date and total, then the grand total as `Total: 1234.50`. Orders are
sorted by date. Long reports continue on more pages with nothing cut off. It also prints JSON:
`{"orders": N, "total": "1234.50"}`.

An order with no lines counts as 0.00. Invalid JSON is an error (non-zero exit code).
