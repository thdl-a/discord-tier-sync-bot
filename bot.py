"""ELC tier sync bot entry point."""

from __future__ import annotations

import asyncio
import logging
import os

import discord
from discord.ext import commands, tasks

from config import Config, load_config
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
        self.daily_sync = tasks.loop(time=cfg.sync_time)(self._daily_sync)
        self.daily_sync.before_loop(self.wait_until_ready)

    async def setup_hook(self) -> None:
        from cogs.commands import TierCommands

        await self.add_cog(TierCommands(self))
        guild = discord.Object(id=self.cfg.guild_id)
        self.tree.copy_global_to(guild=guild)  # guild-scoped commands appear instantly
        await self.tree.sync(guild=guild)
        self.daily_sync.start()

    async def on_ready(self) -> None:
        log.info("Logged in as %s; daily sync at %s", self.user, self.cfg.sync_time)

    async def log_channel(self) -> discord.abc.Messageable:
        channel = self.get_channel(self.cfg.log_channel_id)
        return channel or await self.fetch_channel(self.cfg.log_channel_id)

    async def _daily_sync(self) -> None:
        try:
            result = await run_sync(self)
        except Exception as e:  # never let the loop die silently
            log.exception("Daily sync crashed")
            result = SyncResult(f"**Tier sync crashed:** `{e!r}`", "", aborted=True)
        try:
            await send_report(await self.log_channel(), result)
        except discord.HTTPException:
            log.exception("Couldn't post sync report")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    TierBot(cfg).run(cfg.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
