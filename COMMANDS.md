# Ordinal Legacy bot: every command, by role

Generated from `app/command_registry.py` (the same list drives `/help`, `/commands` and the Telegram menus). Run `/commands` in the bot to see the list for YOUR role.

| Role | Who | What they can do |
|---|---|---|
| **Player** | everyone | games, wallet, deposits, convert, event features |
| **Admin** | `ADMIN_TELEGRAM_IDS` plus anyone added with `/addadmin` | everything a player can, plus vault, balances, trace, freeze, watch, credits and approvals (capped), event operations |
| **Sudo** | the owner IDs: `1257427765` plus `SUDO_TELEGRAM_IDS` | everything an admin can, plus the high-risk commands below, unlimited credits and approvals |

Sudo-only commands are refused for ordinary admins with a clear message. Admin credits and deposit approvals are limited to **2,000 pearls / 1,000 tickets per action and 6,000 / 3,000 per day** (change with `ADMIN_SINGLE_CAP_PEARLS`, `ADMIN_DAILY_CAP_PEARLS`, and the `_TICKETS` versions).

Admin commands that show money run only in a **private chat** with the bot.

## Players


**🎰 Bet Arena**

| Command | Aliases | What it does |
|---|---|---|
| `/bet` | `/b` `/arena` | Open the games menu. Quick bet: /b dice p 100 h |
| `/casino` |  | Open the Arena (menu + app button) |
| `/blackjack` | `/21` | Play Blackjack: hit, stand or double (1.85x win, 2.2x natural) |
| `/roulette` |  | Roulette: tap a colour, or /roulette p 100 red|17|dozen2 |
| `/towers` |  | Towers: climb 1-6 floors, /towers p 100 3 |
| `/mines` |  | Mines: reveal gems, cash out any time (up to 5x) |
| `/hilo` |  | Hi-Lo: guess higher or lower, cash out |
| `/dice` | `/flip` `/coin` `/rps` `/wheel` `/crash` `/7up` `/dart` `/slots` | Quick bets, e.g. /dice p 100 high, /flip p 50 heads |
| `/odds` |  | True odds and RTP of every game |

**💰 Wallet**

| Command | Aliases | What it does |
|---|---|---|
| `/convert` |  | Pearls/tickets to 🧪 enchants (80 / 40 per enchant, one-way): /convert p 800 |
| `/wallet` | `/balance` `/bal` `/w` | Your pearls, tickets and enchants |
| `/deposit` | `/dep` | Submit a deposit claim: /dep p 500 |
| `/withdraw` |  | Withdrawal status and request |
| `/tip` |  | Tip another player (reply to them): /tip p 100 |
| `/earn` | `/ads` `/free` | Watch ads for free pearls |
| `/profile` |  | Your Bet Arena profile card |

**🏆 Rankings**

| Command | Aliases | What it does |
|---|---|---|
| `/betlb` | `/betleaderboard` | Top Bet Arena winners |

**🪔 Event**

| Command | Aliases | What it does |
|---|---|---|
| `/start` | `/shagun` `/bind` | Start, referral links and the main menu |
| `/verify` |  | Verify you joined the official groups |
| `/play` |  | Event mini-games (chat or app) |
| `/chakri` | `/rangoli` `/mithai` | Event mini-games in chat |
| `/status` |  | Community progress |
| `/mydata` | `/data` | Your event stats and tier rewards |
| `/house` | `/mygharana` | Your Gharana (house) standing |

**🏆 Rankings**

| Command | Aliases | What it does |
|---|---|---|
| `/gharanas` | `/leaderboard` | Gharana standings |
| `/top` | `/tops` `/topusers` | Top players |

**🪔 Event**

| Command | Aliases | What it does |
|---|---|---|
| `/tiers` |  | Milestone ladder and rewards |
| `/stats` |  | Event statistics |
| `/boost` |  | Gharana surge schedule |
| `/squad` | `/invite` | Your invite link |
| `/widget` | `/akhand` | Akhand Jyoti widget |
| `/gifts` | `/gift` | Claim group gifts |
| `/shubh` | `/refill` `/booster` | Daily refill |
| `/deepotsav` | `/aartioffer` `/offering` | Daily offering |
| `/clash` | `/gharanaclash` | Gharana clash card |
| `/eventstatus` | `/pausestatus` | Is the event running or paused? |
| `/rush` | `/aarti` `/finalrush` | Claim the Final Rush wick blessing (when it is active) |
| `/promoter` | `/promo` | Your promoter link and referral count |
| `/captcha` | `/testcaptcha` `/verifyhuman` | Human check |
| `/resetgate` | `/testgate` | Reset YOUR OWN group-verification flag (testing) |

**🎮 Arcade**

| Command | Aliases | What it does |
|---|---|---|
| `/arcade` | `/arcadegames` `/games` | Arcade game menu |
| `/duel` | `/clash_rps` | Duel and RPS clash |
| `/ludo` | `/ludogame` | Ludo |
| `/c4` | `/connect4` | Connect 4 |
| `/2048` | `/game2048` `/play2048` `/satoshis` `/satoshi2048` | 2048 |
| `/wordle` |  | Wordle |

**ℹ️ Help**

| Command | Aliases | What it does |
|---|---|---|
| `/help` | `/menu` | Player guide |
| `/commands` | `/cmds` | Every command you are allowed to use |
| `/showdown` | `/vote` `/event` `/votetop` `/cleanvotes` | Vote Event (ended) |

## Admins (adds to the player list)


**🏦 Vault & security**

| Command | Aliases | What it does |
|---|---|---|
| `/vault` |  | Every deposit, owed vs real holdings, insolvency, biggest holders. /vault recent|top|user ID|csv |
| `/balances` |  | All non-zero balances (private chat) |
| `/trace` |  | Money trail of a player: /trace ID |
| `/freeze` | `/unfreeze` | Block/unblock a player's bets, tips, conversions and withdrawals |
| `/watch` |  | Fairness watch: who wins more than the odds allow. /watch user|restrict|clear ID |
| `/credit` |  | Credit a player: /credit ID pearls|tickets AMOUNT (admins: up to 2,000🔮/1,000🎟 per action and 6,000/3,000 per day; sudo unlimited) |
| `/approve` | `/reject` | Approve/reject a deposit claim (admins up to the same limits) |
| `/pendingdeposits` | `/deposits` | Pending deposit claims |
| `/housestats` |  | House treasury statistics |
| `/betstats` | `/botstats` | Betting statistics |
| `/setwithdraw` |  | Pause/open withdrawals: /setwithdraw pause|open |

**🛠 Admin tools**

| Command | Aliases | What it does |
|---|---|---|
| `/admin` | `/adminhelp` | Admin panel and help pages |
| `/admins` | `/findadmins` | List admins |
| `/adminstats` | `/userstats` `/playerstats` `/eventstats` | Event and player totals |
| `/userinfo` | `/user` | Look up a player: /user ID|@name |
| `/findtier` | `/tierusers` `/tierplayers` | List players by tier: /findtier 0-5 |
| `/broadcast` |  | Message all players |
| `/backup` | `/snapshot` | Create a database backup |
| `/syncbot` | `/synccommands` `/sync` | Refresh the Telegram command menus (per role) and the Arena menu button |
| `/syncreferrals` |  | Reconcile referral counters |
| `/exportrewards` |  | Export the rewards CSV |
| `/setlogschat` | `/setlogs` `/setlog` | Set the log group |
| `/setbackupchat` | `/setbackup` | Set the backup group |
| `/getchats` | `/channels` | Show configured chats |
| `/testlog` | `/testlogs` | Send a test log |
| `/bypassverify` | `/unverify` | Bypass or reset a player's group verification |
| `/setcaptcha` | `/unlockcaptcha` `/clearcaptcha` `/unlockallcaptcha` `/clearcaptchas` `/resetcaptcha` | Captcha controls |

**🎪 Event ops**

| Command | Aliases | What it does |
|---|---|---|
| `/add` | `/addpoints` | Add event points to a player |
| `/setwicks` | `/resetwicks` `/refillallwicks` `/resetallwicks` | Set/reset diya wicks |
| `/setgharana` | `/setsparks` `/settarget` `/resetshubh` `/resetallshubh` | Set gharana, sparks, target; reset refills |
| `/setfestival` | `/switchfestival` `/festival` `/festivals` | Switch the festival theme (also changes the command menu) |
| `/dropbox` | `/luckybox` `/shubhbox` `/dropdiya` `/flashdiya` `/droptrivia` `/riddle` | Drop boxes, diyas and trivia in the group |
| `/rush on|off` |  | Start or stop the Final Rush: /rush on, /rush off |
| `/stopevent` | `/pauseevent` `/resumeevent` `/startevent` `/unpauseevent` | Pause or resume the event |
| `/recoverscores` | `/restorescores` `/syncscores` `/fixscores` `/rollbackscores` `/recoverextra` `/restorediff` `/auditscores` | Score audit, recovery and rollback |

## Sudo owners (adds to the admin list)


**👑 Sudo (owners)**

| Command | Aliases | What it does |
|---|---|---|
| `/addadmin` |  | Add an admin: /addadmin ID |
| `/deladmin` |  | Remove an admin: /deladmin ID |
| `/vault set` |  | Record the REAL deposit-account balance: /vault set pearls 3200 |
| `/clawback` |  | Reverse a wrong credit: /clawback LEDGER_ID |
| `/setreserve` |  | Set the house reserve: /setreserve p 10000 |
| `/query` |  | Run SQL (SELECT by default) |
| `/restore` |  | Restore the database from a backup file |
| `/resetevent` | `/resetscores` `/resetpoints` `/resetreferrals` | Reset event data |
| `/setpoints` |  | Set a player's points |
| `/deleteuser` |  | Delete a player |
| `/cleandummy` | `/purgedummy` | Purge test accounts |
