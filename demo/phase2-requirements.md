# Fictional user daily transaction report

Create one report row per user and business day. Count successful sales, sum gross sale amount and refund amount, and report net amount as gross minus refunds. Exclude pending and cancelled transactions. The source must define how the report recognizes successful sales and excluded status values.

Transactions can arrive around midnight. The product owner must decide both the reporting timezone and whether the day is based on creation or payment completion. Decide whether a refund belongs to the refund day or the original sale day, and how the refund links to its sale.

Load newly ingested events incrementally. Repeated execution over the same input must produce the same report values. Confirm whether corrections to historical events require rebuilding past days and how late corrections are detected. Use event identity to reconcile duplicates.

Reconcile user and day subtotals to source sale counts, sale totals and refunds. Define how a report consumer obtains net amount from the report schema. Record and review discrepancies before considering the report complete.
