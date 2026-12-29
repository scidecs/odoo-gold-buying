# Gold Buying & Loans

For shops that buy old gold, pawn shops and gold lenders, inside Odoo: ID check, appraisal, offer, payment, melting, assay, bar
sale, profit of each deal, incentives and gold loans. Free, LGPL-3, for Odoo 17, 18, 19 and 20, Community and Enterprise.
Published by [Scidecs](https://www.scidecs.com).

## Install

Copy `scidecs_gold` into your addons folder, restart Odoo, update the apps list and install **Gold Buying & Loans**.
Invoicing is installed with it. Set up a chart of accounts before you pay or lend.
The user *Administrator* gets the role *Gold Manager*; give roles to others in their user form.

## Set up

1. **Settings > Branches.** Cash limit, waiting days, approval amount, loan rules and accounts.
2. **Settings > Rates.** Price per gram of pure gold and silver. Mark one price a day as the closing price.
3. **Settings > Buying Margins.** One margin for each purity band.
4. **Settings > Incentive Rules** and Monthly Targets, if you use them.

## The cycle

Enquiry > ID check > items with photos and tests > offer > purchase and payment > safe > sealed packet > melting lot > bar and
assay > bar sale > profit of each item and deal > feedback and incentives.

## How the sums work

| Figure | Rule |
|---|---|
| Net weight | Gross less stones and other deductions |
| Fine weight | Net weight x purity |
| Price | Fine weight x rate, less the margin of the purity band, less your fee, plus bargaining |
| Expected purity | Fine weight of all items / their net weight |
| Recovery | Fine weight in the bars / fine weight expected |
| Share of an item | Its fine weight / fine weight of the lot. Sale money, costs and recovery are shared this way |
| Profit | Sale share less price paid less costs. Margin, purity and weight, rate change and costs add up to it |
| Loan value | Fine weight x the lower of the 30-day average and the last closing price |
| Loan interest | Loan left x monthly rate x 12 x days / 365. Payments cover interest first |

## Who can do what

| | Front Office | Appraiser | Safe and Melting | Gold Manager |
|---|---|---|---|---|
| Enquiries, customers, payments | yes | yes | yes | yes |
| Items, tests, offers | no | yes | yes | yes |
| Packets, melting, bars, safe count | no | no | yes | yes |
| Approvals, claims, rates, margins, bar sales, profit | no | no | no | yes |

## Limits to know about

- An assay after a mixed melt proves the result of the whole lot, not of one piece. Melt a doubtful piece alone.
- No connection to scales or XRF machines, no rate feed and no HUID lookup. Figures are typed in.
- The app doesn't send notices or messages by itself. WhatsApp opens a chat with the text filled in.
- No tax rate is built in. Purchases are booked without tax; choose the taxes on each bar sale. Ask your accountant.
- The app gives no licence to buy or lend, and makes no regulator reports. The starting loan limits follow the RBI directions
  of 2025 for banks and NBFCs; pawnbroker rules differ by state.
- Incentive statements are not booked to accounts.
- ID documents and photos are personal data. Give access only to people who need it.

## Development

`scripts/make_series.py <17|18|19|20> <dest>` writes the module for one Odoo version. The tests need no demo data.

## Usage reporting and update alerts

After an install or upgrade from Apps, an administrator is asked once for an email or phone number for update alerts and
set-up help. *Skip* sends no contact details and is not asked again.

The app checks once a day for updates and critical fixes and shows them in *Gold Buying > Updates & Alerts*. The daily report
contains an install ID, the Odoo address, company names and country, Odoo and app versions, user counts, record counts for this
app and an alert contact if you entered one. Never customers, IDs, photos, weights, purity, rates or amounts.
Turn it off on the same screen. Each administrator gets one to-do per new version, removed after the upgrade.
