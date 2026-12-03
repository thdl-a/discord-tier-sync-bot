# ELC Discord Tier Sync Bot

A Discord bot for the ELC 6mans server that keeps each member's **tier role** in sync with the RSC league's public Google Sheet.

## Overview

ELC players also compete in the RSC league, where their tier changes from season to season. This bot replaces manual role editing:

1. It matches each member's **Discord ID → RSC ID** (MMS tab), then **RSC ID → contract** (Contracts tab).
2. Contracted players get their tier role. Everyone else gets **Spectator**.
3. It syncs **daily**, or on demand with `/sync`, and posts a change report to a staff channel.

**Features**
- Previews (`dry_run`) and a safety guard that refuses to run if the sheet looks broken.
- Staff overrides: a manual tier for spectators, and a `NoSync` role for players promoted above their sheet tier.
- `/mmr` lookup for everyone, and `/unlinked` to find members missing from MMS.
- New seasons are switched from Discord with `/contracts`.

**Built with** Python (3.9+), discord.py and pytest. No database or paid services: it reads the public sheet as CSV and runs on an ordinary Windows PC or a small Linux server.

See [CHANGELOG.md](CHANGELOG.md) for version history.

## Commands

| Command | Who | What it does |
|---|---|---|
| `/mmr @player` | Everyone | Shows name, tier, effective and base MMR, status, franchise, team |
| `/sync [dry_run] [force]` | Staff | Syncs now. `dry_run:true` previews only; `force:true` overrides the safety guard |
| `/clearmanual [confirm]` | `CLEAR_ROLE` only (default Admin) | Removes tiers from spectators who aren't contracted. Previews unless `confirm:true` |
| `/unlinked` | Staff | Privately lists members who aren't in the MMS tab |
| `/contracts <link>` | Staff | Switches to a new season's sheet after checking it, then posts a preview |

"Staff" means any role listed in `STAFF_ROLE` (comma-separated), or the Administrator permission.

## How a sync decides roles

For each member (bots and `NoSync` holders are skipped):

**Contracted** means a Contracts row with an MMR and a tier, whose status isn't in `IGNORE_STATUSES` (default: Perm FA in Waiting, Former, Dropped).

1. Discord ID found in MMS → RSC ID → contracted → **that tier's role**.
2. Not in MMS or not contracted → **Spectator**, unless they already hold Spectator **and** a tier role (a manual tier, left alone).
3. Tier with no matching role in `TIER_ROLES`, or conflicting sheet rows → **left untouched** and listed in the report.

Apart from manual tiers, the member ends up with exactly one managed role (a tier or Spectator). Other roles are never touched.

## Manual tiers for spectators
To let a spectator play at a tier, add the tier role and **keep Spectator on**. To end it, remove the tier role. If the player later appears on the sheet, the sync takes over: it sets the sheet tier and removes Spectator.

## New season
Run `/contracts link:<new sheet link>` in Discord. The bot checks that the sheet is public and has the expected tabs and columns, switches without a restart, and posts a dry-run preview to the staff channel. If the check fails, it keeps the current sheet. Switch once the new sheet is filled in, because the daily sync uses it from then on.

The choice is saved in `sheet_override.json`. Editing `SHEET_ID` in `.env` (then restarting) overrides it.

## NoSync role
Give a member the `NoSync` role (`NOSYNC_ROLE`) and neither the sync nor `/clearmanual` will change their roles, even if they're contracted. Use it for players promoted above their sheet tier. Remove the role to have the next sync manage them again.

## Clearing manual tiers
`/clearmanual` previews who would lose a tier; `/clearmanual confirm:true` removes it. It only touches members who hold Spectator **and** a tier role and aren't contracted. They keep Spectator. It changes nothing else and never runs on a schedule.

## Setup

### 1. Discord bot (free)
1. In the [Developer Portal](https://discord.com/developers/applications), click **New Application**, open **Bot**, then **Reset Token** and copy the token.
2. On the same page, turn on **Server Members Intent**.
3. Under **OAuth2 → URL Generator**, select scopes `bot` + `applications.commands` and the permission **Manage Roles**, **View Channels**, **Send Messages** and **Embed Links**. Open the URL and add the bot to the server.
4. In **Server Settings → Roles**, drag the bot's role **above** every tier role and Spectator. Create the Spectator role if it doesn't exist.
5. In Discord settings, turn on **Developer Mode**. You can then right-click the server or a channel and choose **Copy ID**.

### 2. Configure
```bash
cp .env.example .env   # then fill it in
```
The sheet must be shared as "Anyone with the link: Viewer". Set the tab names and column headers to match the sheet exactly. `TIER_ROLES` must list every tier role name.

### 3. Run locally (to test)
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest           # unit tests
.venv/bin/python bot.py    # start the bot
```
Run `/sync dry_run:true` first and read the report before doing a live sync.

### 4. Option: host on Linux (e.g. Google Cloud's free tier)
1. Create a Google Cloud account and project. Then go to **Billing → Budgets & alerts** and create a budget of **$1** with email alerts.
2. Create a VM under **Compute Engine → VM instances → Create**:
   - Region **us-west1**, **us-central1**, or **us-east1** (only these are in the free tier)
   - Machine type **e2-micro**
   - Boot disk: **Debian 12**, **Standard persistent disk**, 30 GB or less
   - No GPUs and no extra disks or static IPs
3. Check the [Free Tier page](https://cloud.google.com/free/docs/free-cloud-features#compute) for current limits. After the first day, confirm your billing report shows **$0**.
4. SSH in (the **SSH** button in the console), then:
   ```bash
   sudo apt-get update && sudo apt-get install -y git
   git clone https://github.com/thdl-a/discord-tier-sync-bot.git
   cd discord-tier-sync-bot
   nano .env              # paste the contents of your local .env
   ./deploy/setup.sh      # installs everything and starts the bot as a service
   ```
   The bot restarts automatically if it crashes or the VM reboots.
5. To deploy code updates later: `./deploy/update.sh`.

Useful commands on the VM: `sudo systemctl status elc-bot`, `journalctl -u elc-bot -f`.

### 5. Option: host on a Windows PC
Needs Python 3.9+ and Git. In PowerShell:
```powershell
git clone https://github.com/thdl-a/discord-tier-sync-bot.git
cd discord-tier-sync-bot
# copy your .env into this folder, then:
powershell -ExecutionPolicy Bypass -File deploy\windows\setup.ps1
```
This installs the dependencies and creates a scheduled task, `DiscordTierBot`, that starts the bot (no window) when you log in and restarts it within 5 minutes if it stops. Set the PC not to sleep. If it's off at the sync time, the sync runs after it comes back. Logs are in `bot.log`.

- Update: `powershell -ExecutionPolicy Bypass -File deploy\windows\update.ps1`
- Stop it: `Disable-ScheduledTask DiscordTierBot`, then `Stop-ScheduledTask DiscordTierBot`

Run only one copy of the bot at a time.

## Project layout
```
bot.py            entry point, scheduler
schedule.py       last-sync tracking and missed-run catch-up
config.py         .env loading/validation
sheets.py         Google Sheet CSV fetch + parsing
sync.py           role planning (pure) + applying changes
cogs/commands.py  slash commands
deploy/           Linux and Windows setup and update scripts
tests/            pytest unit tests
```
