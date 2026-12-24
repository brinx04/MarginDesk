# 3. Accounting: exact cost, realised P&L in cash, one journal

**Date:** 2026-12-24

**Problem:** a sale released margin at its sale value. After a loss, margin
stayed blocked with no position behind it; after a profit, the profit was
discarded. Cash never changed, so nothing recorded either.

**Decision**

- A position stores its exact `cost_basis`. A sale removes cost at the average,
  rounded once to a cent; closing a position removes whatever is left, so no
  residue can remain. The average price is only calculated for display.
- A sale releases margin for the cost it removed, and posts proceeds minus cost
  to `cash_bal` and to `cash_transaction`, linked to the trade.
- `avail_margin` is a generated column, `cash_bal - margin_used`. The two can no
  longer disagree, because the database will not store a third opinion.
- `cash_bal` may be negative: a loss larger than the client's cash is a debt to
  the firm. Buying and withdrawing are refused while free margin is short.
- `trade`, `cash_transaction` and `audit_log` refuse `UPDATE` and `DELETE`.
  Mistakes are corrected with a new row.

**Options not taken**

- *Reject a sale that would make cash negative:* the client could then not cut a
  losing position, which makes the loss worse.
- *Floor cash at zero:* hides money the firm is owed.
- *FIFO tax lots:* right for tax reports, but a broker's margin uses average cost
  and lots would add a table to every sale.
- *Double-entry ledger with firm accounts:* the full form of this journal, and
  the natural next step if the firm's own books were in scope.

**Always true, and checked** by `v_reconciliation`, `scripts/check_accounts.py`
(which replays every trade in Python, sharing no code with the triggers) and the
end of every test run:

    cash_bal    = deposits - withdrawals + realised P&L = SUM(journal)
    margin_used = SUM(margin blocked by open positions)

**Trade-off:** the settlement trigger now locks the ledger, the order and the
position. Any path that inserts a trade is safe, not only `sp_place_order`, at
the cost of one more locking read per order.
