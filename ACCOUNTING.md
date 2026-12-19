# NSN Accounting (local)

Owner-only Windows tab. Add accounts, record balanced opening balances and manual
journals, record expenses (optional explicitly entered eligible ITC), register
asset acquisitions, reconcile local bank CSV against existing Bank/UPI ledger
lines, and view dated balance sheet, trial balance and cumulative profit/loss.
Ledger CSV export includes every journal line. Does not file GST, fetch bank
data, determine whether ITC is eligible, calculate statutory depreciation, or
replace a CA's review of opening balances and reports. Record depreciation and
disposal as reviewed journal entries. No account credentials required.

Bank CSV header: `date,amount,reference,description`. Date is YYYY-MM-DD;
amount in INR with up to two decimals and no commas (+ for deposit, − typed with
ASCII hyphen for withdrawal); unique stable bank reference is mandatory.
Description optional. The app imports statements for comparison, not ledger
posting. Check the reference and amount before confirming a match. Re-importing
the same bank reference will not create another row. Importing a changed date
or amount for a known reference is refused.

POS integration: initialize ledger once, then post balanced amounts in paise in
the same encompassing DB transaction as bill and stock writes. Cash 1000,
Bank/UPI 1010, receivables 1100, inventory 1200, ITC 1300, fixed assets 1500,
payables 2000, GST output 2100, equity 3000, sales 4000, returns 4900, COGS 5000,
and expenses 6000. `ledger.post` never commits the caller's outer transaction.
Replay same reference with identical memo, source, and ledger entries is
idempotent; do not reuse references for different postings.
