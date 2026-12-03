# Fictional ecommerce user trading daily report

Produce one row per user and business date in America/Guatemala. A sale increments sale count and gross amount. A refund contributes its positive amount on the refund's business day. Upstream delivers transaction IDs at least once. A repeated ID with the same content must count once. A corrected transaction with an existing ID replaces the previous version, including when it changes the business date. Recompute both dates for such corrections. Use ingestion time to detect changes. Repeated execution against the same inputs must leave the report unchanged.

Demo input for user 101 includes a USD 25 sale at 2026-04-02 05:59 UTC, its duplicate, a USD 14 sale at 06:00 UTC, and a USD 5 refund at 06:02 UTC. Reconcile April 1 to one sale and USD 25 gross. Reconcile April 2 to one sale, USD 14 gross and USD 5 refunded. Correct the first sale to USD 20 in a later batch. April 1 must change to USD 20. Replaying either batch must preserve the final reconciled totals and avoid duplicate reporting rows.

Confirm tie-breaking for source events with the same ingestion timestamp and treatment of events arriving out of order during Human Review.
