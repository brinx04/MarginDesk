# 4. Margin model: initial rate, equity, maintenance, partial liquidation

**Date:** 2026-12-24

**Problem:** "margin" was 1x. Clients could never borrow, yet the scan compared
free cash with 25% of market value, so a client who owed nothing got margin
calls. Liquidating a call sold nothing.

**Decision**

| Term | Here |
|---|---|
| Initial margin | Share of the cost the client must put up. Default 50%, stored per stock and fixed on the order when it is placed. |
| Loan | Cost of the positions that the client's cash does not cover. |
| Equity | Cash + unrealised P&L: what is left if everything is sold now. |
| Maintenance margin | Default 25% of market value, stored per stock. Equity below it raises a call for the shortfall. |
| Free margin | Cash - margin blocked - any paper loss. Paper profits cannot be spent. |
| Liquidation | Sells the largest position first, just enough for equity to cover the *initial* requirement of what is left. |

50% and 25% are the US base rates (Regulation T, 12 CFR 220.12, and FINRA Rule
4210(c)). Indian margin trading sets rates per stock from VaR and extreme-loss
margins, which is why the rates are columns on `stock` and not constants. These
are simplified house rates, not a model of either rulebook.

**Why sell back to the initial margin and not to maintenance?** Stopping at
maintenance leaves the client one small tick from another call. Selling
everything is allowed by many brokers' agreements but costs the client more than
the risk requires.

**If the loss is larger than the deposit,** everything is sold, cash goes
negative, and the account is suspended until the debt is repaid. The firm carries
that loss meanwhile; the risk desk's price-shock test shows how large it could be.

**Left out:** interest on the loan, short selling, intraday margin, concentration
add-ons, fees and taxes. Each needs its own journal entries. A liquidation is
started by a person; nothing sells automatically when a deadline passes.

Sources: [Reg T 220.12](https://www.law.cornell.edu/cfr/text/12/220.12),
[FINRA rule 4210](https://www.finra.org/rules-guidance/rulebooks/finra-rules/4210),
[FINRA on margin calls](https://www.finra.org/investors/insights/margin-calls)
