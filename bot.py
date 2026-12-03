"""ELC tier sync bot entry point."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler

import discord
from discord.ext import commands, tasks

from config import Config, load_config
from schedule import is_due, read_last_sync, record_sync
from sheets import SheetClient, load_sheet_id
from sync import SyncResult, run_sync, send_report

log = logging.getLogger("elc-bot")
SHEET_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sheet_override.json")


class TierBot(commands.Bot):
    def __init__(self, cfg: Config):
        intents = discord.Intents.default()
        intents.members = True  # needs "Server Members Intent" enabled in the Developer Portal
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         allowed_mentions=discord.AllowedMentions.none())
        self.cfg = cfg
        self.sheet_file = SHEET_FILE
        self.sheets = SheetClient(load_sheet_id(SHEET_FILE, cfg.sheet_id), cfg.mms_tab, cfg.contracts_tab,
                                  cfg.columns)
        self.sync_lock = asyncio.Lock()
        # Checked every few minutes (not once a day) so a run missed while off or asleep is made up
        self.scheduler = tasks.loop(minutes=5)(self._check_schedule)
        self.scheduler.before_loop(self.wait_until_ready)
        self.retry_after = datetime.min.replace(tzinfo=timezone.utc)
        self.last_failure = None

    async def setup_hook(self) -> None:
        from cogs.commands import TierCommands

        await self.add_cog(TierCommands(self))
        guild = discord.Object(id=self.cfg.guild_id)
        self.tree.copy_global_to(guild=guild)  # guild-scoped commands appear instantly
        await self.tree.sync(guild=guild)
        self.scheduler.start()

    async def on_ready(self) -> None:
        log.info("Logged in as %s; daily sync at %s", self.user, self.cfg.sync_time)

    async def log_channel(self) -> discord.abc.Messageable:
        channel = self.get_channel(self.cfg.log_channel_id)
        return channel or await self.fetch_channel(self.cfg.log_channel_id)

    async def _check_schedule(self) -> None:
        now = datetime.now(timezone.utc)
        last = read_last_sync()
        if last is None:  # first start on this machine: wait for the next scheduled time
            record_sync()
            return
        if now < self.retry_after or self.sync_lock.locked() or not is_due(last, now, self.cfg.sync_time):
            return
        try:
            result = await run_sync(self)
        except Exception as e:  # never let the loop die silently
            log.exception("Scheduled sync crashed")
            result = SyncResult(f"**Tier sync crashed:** `{e!r}`", "", aborted=True)
        if result.aborted:  # retry hourly, but only report a given problem once
            self.retry_after = now + timedelta(hours=1)
            if result.summary == self.last_failure:
                return
            self.last_failure = result.summary
        else:
            self.last_failure = None
        try:
            await send_report(await self.log_channel(), result)
        except discord.HTTPException:
            log.exception("Couldn't post sync report")


def main() -> None:
    handlers = None
    if sys.stderr is None:  # started with pythonw (no console window), so log to a file instead
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.log")
        handlers = [RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)
    cfg = load_config()
    TierBot(cfg).run(cfg.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
