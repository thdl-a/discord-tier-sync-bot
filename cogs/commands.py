"""Slash commands: /mmr, /sync, /exclude add|remove|list|restore."""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING, Optional

import discord
from discord import app_commands
from discord.ext import commands

from sheets import SheetError
from sync import run_sync, send_report

if TYPE_CHECKING:
    from bot import TierBot

NO_PINGS = discord.AllowedMentions.none()


class NotStaff(app_commands.CheckFailure):
    pass


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        user = interaction.user
        staff_role = interaction.client.cfg.staff_role
        if isinstance(user, discord.Member) and (
            user.guild_permissions.administrator or any(r.name == staff_role for r in user.roles)
        ):
            return True
        raise NotStaff(f"You need the **{staff_role}** role to use this command.")

    return app_commands.check(predicate)


class TierCommands(commands.Cog):
    exclude = app_commands.Group(name="exclude", description="Manage players the tier sync won't touch")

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

    async def _post_backup(self, action: str) -> None:
        """Post the full exclusion list to the staff channel so it can be restored if the server is lost."""
        store = self.bot.exclusions
        file = discord.File(io.BytesIO(store.to_json().encode()), filename="exclusions.json")
        channel = await self.bot.log_channel()
        await channel.send(f"**Exclusion list backup** ({len(store)} player(s)). {action}\n"
                           "Restore with `/exclude restore` and this file.", file=file, allowed_mentions=NO_PINGS)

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
            msg = f"{player.mention} (RSC ID `{rsc}`) isn't on the Contracts sheet."
        else:
            embed = discord.Embed(title=contract.name or player.display_name, color=discord.Color.blurple())
            embed.set_thumbnail(url=player.display_avatar.url)
            embed.add_field(name="MMR", value=contract.mmr or "n/a")
            embed.add_field(name="Tier", value=contract.tier or "n/a")
            embed.add_field(name="RSC ID", value=contract.rsc_id)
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
            await send_report(interaction.followup, result)
            return
        result.summary += f"\nTriggered by {interaction.user.display_name}" + (" (forced)" if force else "")
        channel = await self.bot.log_channel()
        await send_report(channel, result)
        status = "aborted" if result.aborted else "done"
        await interaction.followup.send(f"Sync {status}. Report posted in <#{self.bot.cfg.log_channel_id}>.")

    # ------------------------------------------------------------ /exclude

    @exclude.command(name="add", description="Stop the tier sync from changing this player's roles")
    @app_commands.describe(player="Player to exclude", note="Optional reason, e.g. 'spectator, manually set to Elite'")
    @staff_only()
    async def exclude_add(self, interaction: discord.Interaction, player: discord.Member, note: Optional[str] = None):
        added = self.bot.exclusions.add(player.id, player.display_name, note, interaction.user.display_name)
        if not added:
            await interaction.response.send_message(f"{player.mention} is already excluded.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Excluded {player.mention}. The sync will no longer change their roles.", allowed_mentions=NO_PINGS)
        await self._post_backup(f"Added {player.display_name} ({player.id}).")

    @exclude.command(name="remove", description="Let the tier sync manage this player's roles again")
    @app_commands.describe(player="Player to remove from the exclusion list")
    @staff_only()
    async def exclude_remove(self, interaction: discord.Interaction, player: discord.User):
        if self.bot.exclusions.remove(player.id) is None:
            await interaction.response.send_message(f"{player.mention} isn't on the exclusion list.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Removed {player.mention} from the exclusion list. The next sync will manage their roles.",
            allowed_mentions=NO_PINGS)
        await self._post_backup(f"Removed {player.display_name} ({player.id}).")

    @exclude.command(name="list", description="Show players the tier sync won't touch")
    @staff_only()
    async def exclude_list(self, interaction: discord.Interaction):
        entries = self.bot.exclusions.entries()
        if not entries:
            await interaction.response.send_message("The exclusion list is empty.", ephemeral=True)
            return
        lines = []
        for did, e in sorted(entries.items(), key=lambda kv: kv[1].get("name", "").lower()):
            note = f": {e['note']}" if e.get("note") else ""
            lines.append(f"<@{did}> ({e.get('name', '?')}){note}")
        text = f"**Excluded players ({len(lines)})**\n" + "\n".join(lines)
        if len(text) <= 2000:
            await interaction.response.send_message(text, ephemeral=True, allowed_mentions=NO_PINGS)
        else:
            file = discord.File(io.BytesIO(self.bot.exclusions.to_json().encode()), filename="exclusions.json")
            await interaction.response.send_message(f"{len(lines)} excluded players (see file).", file=file,
                                                    ephemeral=True)

    @exclude.command(name="restore", description="Replace the exclusion list with a backup file")
    @app_commands.describe(file="An exclusions.json backup posted by the bot")
    @staff_only()
    async def exclude_restore(self, interaction: discord.Interaction, file: discord.Attachment):
        try:
            entries = self.bot.exclusions.parse((await file.read()).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as e:
            await interaction.response.send_message(f"That file isn't a valid exclusion backup: {e}", ephemeral=True)
            return
        self.bot.exclusions.replace(entries)
        await interaction.response.send_message(f"Restored {len(entries)} exclusion(s).")
        await self._post_backup(f"Restored from backup by {interaction.user.display_name}.")
