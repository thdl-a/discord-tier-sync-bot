"""Slash commands: /mmr, /sync, /clearmanual, /unlinked and /contracts."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from sheets import SheetClient, SheetError, extract_sheet_id, save_sheet_id
from sync import chunk_lines, find_unlinked, run_clear, run_sync, send_report, snapshot

if TYPE_CHECKING:
    from bot import TierBot

NO_PINGS = discord.AllowedMentions.none()


class NotStaff(app_commands.CheckFailure):
    pass


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        user = interaction.user
        staff_roles = interaction.client.cfg.staff_roles
        if isinstance(user, discord.Member) and (
            user.guild_permissions.administrator or any(r.name in staff_roles for r in user.roles)
        ):
            return True
        raise NotStaff(f"You need one of these roles to use this command: **{', '.join(staff_roles)}**.")

    return app_commands.check(predicate)


def clear_role_only():
    """Only the CLEAR_ROLE holder; Administrator permission alone isn't enough."""
    async def predicate(interaction: discord.Interaction) -> bool:
        role = interaction.client.cfg.clear_role
        user = interaction.user
        if isinstance(user, discord.Member) and any(r.name == role for r in user.roles):
            return True
        raise NotStaff(f"You need the **{role}** role to use this command.")

    return app_commands.check(predicate)


class TierCommands(commands.Cog):
    def __init__(self, bot: "TierBot"):
        self.bot = bot

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        msg = str(error) if isinstance(error, NotStaff) else f"Something went wrong: `{error}`"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
        if not isinstance(error, NotStaff):
            raise error

    # ------------------------------------------------------------ /mmr

    @app_commands.command(name="mmr", description="Look up a player's RSC tier and MMR")
    @app_commands.describe(player="The player to look up")
    async def mmr(self, interaction: discord.Interaction, player: discord.Member):
        await interaction.response.defer()
        try:
            data = await self.bot.sheets.get()
        except SheetError as e:
            await interaction.followup.send(f"Couldn't read the sheet: {e}")
            return
        rsc, contract = data.lookup(player.id)
        if player.id in data.ambiguous_discord_ids:
            msg = f"{player.mention} is linked to more than one RSC ID in the MMS tab. Ask staff to fix the sheet."
        elif not rsc:
            msg = f"{player.mention} isn't linked to an RSC ID in the MMS tab."
        elif not contract:
            msg = f"{player.mention} isn't on the Contracts sheet."
        else:
            embed = discord.Embed(title=contract.name or player.display_name, color=discord.Color.blurple())
            embed.set_thumbnail(url=player.display_avatar.url)
            embed.add_field(name="Effective MMR", value=contract.mmr or "n/a")
            embed.add_field(name="Base MMR", value=contract.base_mmr or "n/a")
            embed.add_field(name="Tier", value=contract.tier or "n/a")
            embed.add_field(name="Status", value=contract.status or "n/a")
            embed.add_field(name="Franchise", value=contract.franchise or "n/a")
            embed.add_field(name="Team", value=contract.team or "n/a")
            await interaction.followup.send(embed=embed, allowed_mentions=NO_PINGS)
            return
        await interaction.followup.send(msg, allowed_mentions=NO_PINGS)

    # ------------------------------------------------------------ /sync

    @app_commands.command(name="sync", description="Sync tier roles from the sheet now")
    @app_commands.describe(dry_run="Preview changes without applying them",
                           force="Apply even if the mass-demotion safety guard trips")
    @staff_only()
    async def sync(self, interaction: discord.Interaction, dry_run: bool = False, force: bool = False):
        if self.bot.sync_lock.locked():
            await interaction.response.send_message("A sync is already running. Try again shortly.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        result = await run_sync(self.bot, dry_run=dry_run, force=force)
        if dry_run:
            await send_report(interaction.followup, result, ephemeral=True)
            return
        result.summary += f"\nTriggered by {interaction.user.mention}" + (" (forced)" if force else "")
        channel = await self.bot.log_channel()
        await send_report(channel, result)
        status = "aborted" if result.aborted else "done"
        await interaction.followup.send(f"Sync {status}. Report posted in <#{self.bot.cfg.log_channel_id}>.")

    # ------------------------------------------------------------ /clearmanual

    @app_commands.command(name="clearmanual",
                          description="Remove tiers from spectators who aren't contracted")
    @app_commands.describe(confirm="Leave off to preview. Set to True to remove the tiers.")
    @app_commands.guild_only()
    @clear_role_only()
    async def clearmanual(self, interaction: discord.Interaction, confirm: bool = False):
        await interaction.response.defer(ephemeral=True, thinking=True)
        result = await run_clear(self.bot, apply=confirm)
        if not confirm or result.aborted:
            await send_report(interaction.followup, result, ephemeral=True)
            return
        result.summary += f"\nTriggered by {interaction.user.mention}"
        await send_report(await self.bot.log_channel(), result)
        await interaction.followup.send(f"Done. Report posted in <#{self.bot.cfg.log_channel_id}>.", ephemeral=True)

    # ------------------------------------------------------------ /unlinked

    @app_commands.command(name="unlinked", description="List server members who aren't in the MMS tab")
    @app_commands.guild_only()
    @staff_only()
    async def unlinked(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        if not guild.chunked:
            await guild.chunk()
        try:
            data = await self.bot.sheets.get(force=True)
        except SheetError as e:
            await interaction.followup.send(f"Couldn't read the sheet: {e}", ephemeral=True)
            return
        lines = find_unlinked(snapshot(guild.members), data, self.bot.cfg.tier_roles, self.bot.cfg.spectator_role)
        if not lines:
            await interaction.followup.send("Every member is in the MMS tab.", ephemeral=True)
            return
        text = f"**Not in MMS ({len(lines)})**\n" + "\n".join(f"- {line}" for line in lines)
        for chunk in chunk_lines(text):
            await interaction.followup.send(chunk, ephemeral=True, allowed_mentions=NO_PINGS)

    # ------------------------------------------------------------ /contracts

    @app_commands.command(name="contracts", description="Switch to a new season's contracts sheet")
    @app_commands.describe(link="Link to the Google Sheet (viewable by anyone with the link)")
    @staff_only()
    async def contracts(self, interaction: discord.Interaction, link: str):
        sheet_id = extract_sheet_id(link)
        if not sheet_id:
            await interaction.response.send_message(
                "That isn't a Google Sheets link. Paste the full `https://docs.google.com/spreadsheets/d/...` address.",
                ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        cfg = self.bot.cfg
        candidate = SheetClient(sheet_id, cfg.mms_tab, cfg.contracts_tab, cfg.columns)
        try:
            data = await candidate.get(force=True)
        except SheetError as e:
            await interaction.followup.send(f"Kept the current sheet. The new one failed the check: {e}")
            return

        async with self.bot.sync_lock:  # don't switch in the middle of a sync
            save_sheet_id(self.bot.sheet_file, sheet_id, cfg.sheet_id)
            self.bot.sheets.use(sheet_id, data)

        tiers = Counter(c.tier or "(blank)" for c in data.contracts.values())
        breakdown = ", ".join(f"{tier} {count}" for tier, count in tiers.most_common())
        channel = await self.bot.log_channel()
        await channel.send(
            f"**Contracts sheet changed** by {interaction.user.mention}\n"
            f"<https://docs.google.com/spreadsheets/d/{sheet_id}>\n"
            f"{len(data.contracts)} players: {breakdown}\n"
            "Preview of the next sync is below. Check it before the daily run applies it.",
            allowed_mentions=NO_PINGS)
        await send_report(channel, await run_sync(self.bot, dry_run=True))
        await interaction.followup.send(f"Switched. Check the preview in <#{cfg.log_channel_id}>.")
