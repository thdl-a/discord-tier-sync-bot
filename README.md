# ELC Discord Tier Sync Bot

A Discord bot for the ELC 6mans server that keeps each member's **tier role** in sync with the RSC league's public Google Sheet.

- Matches **Discord ID → RSC ID** (MMS tab), then **RSC ID → tier** (Contracts tab).
- Runs **daily** on a schedule, or on demand with `/sync`.
- Members not on the sheet (or with a blank tier) get the **Spectator** role.
- Staff can **exclude** players (e.g. spectators manually given a tier) so the sync never touches them.
- Anyone can look up a player's **MMR** with `/mmr @player`.
- Posts a change report to a staff channel after each sync, and **refuses to run** if the sheet looks broken (e.g. it would demote a large share of players at once).

## Commands

| Command | Who | What it does |
|---|---|---|
| `/mmr @player` | Everyone | Shows name, RSC ID, tier, MMR, franchise, team |
| `/sync [dry_run] [force]` | Staff | Syncs now. `dry_run:true` previews only; `force:true` overrides the safety guard |
| `/exclude add @player [note]` | Staff | Sync stops managing this player's roles |
| `/exclude remove @player` | Staff | Sync manages this player again (from the next sync) |
| `/exclude list` | Staff | Lists excluded players |
| `/exclude restore <file>` | Staff | Restores the list from a backup the bot posted |

"Staff" means the `STAFF_ROLE` role, or the Administrator permission.

## How a sync decides roles

For each member (bots and excluded players are skipped):

1. Discord ID found in MMS → RSC ID → Contracts row with a tier → **that tier's role**.
2. Not in MMS, not in Contracts, or blank tier → **Spectator**.
3. Tier with no matching role in `TIER_ROLES`, or conflicting sheet rows → **left untouched** and listed in the report.

The member ends up with exactly one managed role (a tier or Spectator). Other roles are never touched.

## Setup

### 1. Discord bot (free)
1. In the [Developer Portal](https://discord.com/developers/applications), click **New Application**, open **Bot**, then **Reset Token** and copy the token.
2. On the same page, turn on **Server Members Intent**.
3. Under **OAuth2 → URL Generator**, select scopes `bot` + `applications.commands` and the permission **Manage Roles**. Open the URL and add the bot to the server.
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

### 4. Host 24/7 for free on Google Cloud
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
   git clone https://github.com/thdl-a/elc-discord-tier-association.git
   cd elc-discord-tier-association
   nano .env              # paste the contents of your local .env
   ./deploy/setup.sh      # installs everything and starts the bot as a service
   ```
   The bot restarts automatically if it crashes or the VM reboots.
5. To deploy code updates later: `./deploy/update.sh`.

Useful commands on the VM: `sudo systemctl status elc-bot`, `journalctl -u elc-bot -f`.

## Exclusion list backups
The exclusion list lives in `exclusions.json` on the server. Each time it changes, the bot posts the full file to the staff channel. If the server is ever rebuilt, run `/exclude restore` with the latest posted file.

## Project layout
```
bot.py            entry point, daily scheduler
config.py         .env loading/validation
sheets.py         Google Sheet CSV fetch + parsing
sync.py           role planning (pure) + applying changes
exclusions.py     exclusion list storage
cogs/commands.py  slash commands
deploy/           VM setup, systemd service, update script
tests/            pytest unit tests
```
