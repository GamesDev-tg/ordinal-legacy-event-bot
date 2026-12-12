# Recovery plan: one account shows 25k pearls, the vault really holds 3.2k

I cannot see your live database, so I cannot tell you HOW the 25k appeared. The new tools below find out in minutes.
What I can say from the code: the old version had four ways to mint balance that needed no real deposit:
1. `/webhook` accepted any forged Telegram update, so a fake "admin pressed Approve" on a made-up deposit claim worked.
2. `/api/bet/admin/credit` and `/api/admin/*` trusted an `admin_id` typed by the caller (no login).
3. Forced dice/slot results through the web API (`forced_roll`), and instant parallel bets.
4. Many unverified accounts (the group gate was skipped for almost every account) farming ads and tips.
All four are closed in this package. **Deploy it before doing anything else**, otherwise balances can be minted again.

## Step by step (10 minutes, all in a private chat with the bot)
1. **Deploy this version** and register the webhook secret (`python scripts/set_webhook.py https://34.235.153.21.sslip.io/webhook`).
2. **Freeze the suspect now.** `/vault` shows the biggest holders (🐋 with their share of everything owed). Then `/freeze ID`.
   A frozen account cannot bet, stake PvP, tip, convert or withdraw.
3. **Tell the bot what is really in the deposit account.** Open @OrdinaL_Finance, read the real balance, then:
   `/vault set pearls 3200` and `/vault set tickets <real amount>`. Later deposits and withdrawals are added automatically.
   `/vault` now shows `Vault position = real holdings - owed`. While it is negative the bot closes house games and pauses
   withdrawals by itself (PvP duels stay open). That alone stops the bleeding.
4. **Find where the 25k came from.** `/trace ID` lists money by type, the biggest credits with their ledger numbers and sources:
   `deposit-approved-by-admin` (a DEP- claim approved by button), `deposit-auto-credit` (verified by the finance userbot),
   `admin-credit`, `ad-reward`, `tip-from-player`, plus game results.
   Compare every large credit with the finance account's real history.
5. **Reverse what is not real.** `/clawback LEDGER_ID` takes the credit back from the wallet (never below 0, shortfall recorded,
   cannot be applied twice). It also works on game winnings if you decide they came from an exploit.
6. **Reopen automatically.** When position is above zero the house games reopen on their own, with limits scaled to the position.
7. **Add a cushion.** After step 5 the position is usually about 0, which still keeps house games closed. Put some of your own
   pearls into the deposit account without crediting anyone, then run `/vault set pearls <new real balance>`.
8. **Unfreeze** honest accounts with `/unfreeze ID`. Keep the freeze on anything that cannot be explained.
9. Run `python scripts/audit_bets.py --days 30` on the server for a statistical check of everyone else.

## What the limits are (all follow the vault position)
| Position | Dice / coinflip max bet | Blackjack | Mines | A player may win per day (house games) |
|---|---|---|---|---|
| 1,000 | 33 | 10 | 7 | 100 |
| 3,200 | 106 | 34 | 24 | 320 |
| 10,000 | 333 | 107 | 75 | 1,000 |
| 50,000 | 1,666 | 535 | 375 | 5,000 |
Rules: one bet may risk at most 3% of position; all unfinished bets together 10%; one player's net win per 24h 10%;
if the house is down 8% / 15% in 24h the limits halve / quarter; at position 0 or below the tables close.
A 30x single-number roulette bet needs a position of about 97,000 per 100 pearls staked (29 x 100 must fit in 3%), so it stays closed on a small vault.
Honest note: with a 3,200 vault the house can only offer small bets. That is the price of being safe. Growing the cushion
(step 7) is the only way to raise the limits.

## Preventing a repeat
* Keep `ALLOW_DEV_AUTH`, `ALLOW_UNSIGNED_WEBHOOK` unset in production. Keep `/query` writes off.
* Large manual deposit approvals (button) are the easiest fake: verify them against the finance account first.
  `/vault` shows approved-by-admin deposits separately from auto-credited ones.
* Check `/vault` daily: it warns when the vault is not anchored, when coverage is below 100%, and when one wallet holds a big share.
