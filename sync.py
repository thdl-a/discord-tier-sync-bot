"""Tier sync: pure planning logic (testable) + the Discord-side runner."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Collection, Iterable, List, Optional, Sequence, Tuple

import discord

from schedule import record_sync
from sheets import Contract, SheetData, SheetError, norm_status

if TYPE_CHECKING:
    from bot import TierBot

REASON = "ELC tier sync"
MESSAGE_LIMIT = 2000  # Discord's maximum message length


# ---------------------------------------------------------------- pure logic

@dataclass(frozen=True)
class MemberSnapshot:
    id: int
    display: str
    bot: bool
    role_names: frozenset


@dataclass(frozen=True)
class RoleChange:
    member_id: int
    display: str
    before: Tuple[str, ...]  # managed roles currently held
    after: str               # the single managed role they should hold


@dataclass
class SyncPlan:
    changes: List[RoleChange] = field(default_factory=list)
    unchanged: int = 0
    manual: int = 0  # staff-assigned tiers left alone
    skipped: int = 0  # members holding the NoSync role
    bots: int = 0
    unknown_tier: List[Tuple[int, str]] = field(default_factory=list)  # (member_id, tier)
    ambiguous: List[int] = field(default_factory=list)  # member ids
    tiered_before: int = 0  # synced members currently holding a tier role
    demotions: int = 0      # of those, how many would become Spectator


def is_contracted(contract: Optional[Contract], ignore_statuses: Collection[str]) -> bool:
    return bool(contract and contract.mmr.strip() and contract.tier.strip()
                and norm_status(contract.status) not in ignore_statuses)


def plan_clear(members: Iterable[MemberSnapshot], data: SheetData, tier_roles: Sequence[str],
               spectator_role: str, ignore_statuses: Collection[str] = (),
               nosync_role: str = "NoSync") -> List[RoleChange]:
    """Members to strip of their tier: they hold Spectator + a tier role and aren't contracted."""
    tier_set = set(tier_roles)
    changes = []
    for m in members:
        tiers = tuple(sorted(tier_set & m.role_names))
        if m.bot or nosync_role in m.role_names or spectator_role not in m.role_names or not tiers:
            continue
        rsc, contract = data.lookup(m.id)
        if m.id in data.ambiguous_discord_ids or (rsc and rsc in data.ambiguous_rsc_ids):
            continue  # conflicting sheet data: don't guess
        if not is_contracted(contract, ignore_statuses):
            changes.append(RoleChange(m.id, m.display, tiers, spectator_role))
    return changes


def plan_sync(members: Iterable[MemberSnapshot], data: SheetData,
              tier_roles: Sequence[str], spectator_role: str, ignore_statuses: Collection[str] = (),
              nosync_role: str = "NoSync") -> SyncPlan:
    """Work out who needs which role. Tier names match role names case-insensitively.

    Contracted means a Contracts row with an MMR and a tier, whose status isn't in `ignore_statuses`.

    Manual override: a member who isn't contracted but holds both Spectator and a tier role is left alone.
    The sync never assigns both itself, so that combination is a deliberate staff choice.

    Anyone holding `nosync_role` is skipped entirely, contracted or not.
    """
    tier_lookup = {r.strip().lower(): r for r in tier_roles}
    tier_set = set(tier_roles)
    managed = tier_set | {spectator_role}
    plan = SyncPlan()

    for m in members:
        if m.bot:
            plan.bots += 1
            continue
        if nosync_role in m.role_names:
            plan.skipped += 1
            continue
        held = tuple(sorted(r for r in m.role_names if r in managed))
        had_tier = any(r in tier_set for r in held)

        rsc = data.discord_to_rsc.get(m.id)
        if m.id in data.ambiguous_discord_ids or (rsc and rsc in data.ambiguous_rsc_ids):
            plan.ambiguous.append(m.id)
            continue
        contract = data.contracts.get(rsc) if rsc else None
        tier = contract.tier.strip() if is_contracted(contract, ignore_statuses) else ""

        if tier:
            desired = tier_lookup.get(tier.lower())
            if desired is None:
                plan.unknown_tier.append((m.id, tier))
                continue
        elif had_tier and spectator_role in held:
            plan.manual += 1
            continue
        else:
            desired = spectator_role

        if had_tier:
            plan.tiered_before += 1
        if held == (desired,):
            plan.unchanged += 1
            continue
        plan.changes.append(RoleChange(m.id, m.display, held, desired))
        if desired == spectator_role and had_tier:
            plan.demotions += 1

    return plan


def find_unlinked(members: Iterable[MemberSnapshot], data: SheetData, tier_roles: Sequence[str],
                  spectator_role: str) -> List[str]:
    """A line per non-bot member who isn't in the MMS tab, noting any manual tier."""
    tier_set = set(tier_roles)
    lines = []
    for m in sorted(members, key=lambda m: m.display.lower()):
        if m.bot or m.id in data.discord_to_rsc:
            continue
        tiers = sorted(tier_set & m.role_names)
        manual = f" (manual tier: {', '.join(tiers)})" if tiers and spectator_role in m.role_names else ""
        lines.append(f"<@{m.id}>{manual}")
    return lines


def snapshot(members: Iterable[discord.Member]) -> List[MemberSnapshot]:
    return [MemberSnapshot(m.id, m.display_name, m.bot, frozenset(r.name for r in m.roles)) for m in members]


def guard_reason(plan: SyncPlan, max_pct: float, min_count: int = 5) -> Optional[str]:
    """Return why the sync looks unsafe (mass demotion), or None if it's fine."""
    if plan.demotions >= min_count and plan.tiered_before:
        pct = plan.demotions * 100 / plan.tiered_before
        if pct > max_pct:
            return (f"{plan.demotions} of {plan.tiered_before} tiered members ({pct:.0f}%) would become Spectator, "
                    f"above the {max_pct:g}% safety limit. This usually means the sheet changed or broke. "
                    "Check it, then run `/sync force:true` if this is expected.")
    return None


def format_report(plan: Optional[SyncPlan], *, dry_run: bool, spectator_role: str,
                  failures: Sequence[str] = (), notes: Sequence[str] = (), anomalies: Sequence[str] = (),
                  aborted: Optional[str] = None) -> Tuple[str, str]:
    """Return (summary line(s), detailed report text)."""
    title = "Tier sync" + (" (dry run, nothing changed)" if dry_run else "")
    if aborted:
        title += " ABORTED, nothing changed"
    parts = [f"**{title}**"]
    if plan is not None:
        counts = [f"{len(plan.changes)} change(s)", f"{plan.unchanged} unchanged", f"{plan.manual} manual tier(s) kept",
                  f"{plan.skipped} NoSync skipped"]
        if plan.unknown_tier:
            counts.append(f"{len(plan.unknown_tier)} unknown tier")
        if plan.ambiguous:
            counts.append(f"{len(plan.ambiguous)} ambiguous")
        if failures:
            counts.append(f"{len(failures)} failed")
        if anomalies:
            counts.append(f"{len(anomalies)} sheet issue(s)")
        parts.append(", ".join(counts))
    if aborted:
        parts.append(f"Reason: {aborted}")
    summary = "\n".join(parts)

    lines: List[str] = []

    def section(name: str, items: Sequence[str]) -> None:
        if items:
            lines.append(f"**{name} ({len(items)})**")
            lines.extend(f"- {i}" for i in items)
            lines.append("")

    if plan is not None:
        def fmt(c: RoleChange) -> str:
            return f"<@{c.member_id}>: {', '.join(c.before) or 'none'} -> {c.after}"
        section("Tier set/changed", [fmt(c) for c in plan.changes if c.after != spectator_role])
        section(f"Set to {spectator_role}", [fmt(c) for c in plan.changes if c.after == spectator_role])
        section("Tier has no matching role (left untouched)", [f"<@{i}>: {t}" for i, t in plan.unknown_tier])
        section("Conflicting sheet data (left untouched)", [f"<@{i}>" for i in plan.ambiguous])
    section("Failed to update", failures)
    section("Sheet issues", anomalies)
    section("Notes", notes)
    return summary, "\n".join(lines).strip()


def chunk_lines(text: str, limit: int = MESSAGE_LIMIT) -> List[str]:
    """Split text into message-sized chunks, breaking between lines."""
    chunks: List[str] = []
    current = ""
    for line in text.split("\n"):
        line = line[:limit]
        if current and len(current) + 1 + len(line) > limit:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------- Discord side

@dataclass
class SyncResult:
    summary: str
    details: str
    aborted: bool = False


async def send_report(dest, result: SyncResult, **kwargs) -> None:
    """Send a report to a channel or interaction followup. Mentions render but never ping."""
    text = f"{result.summary}\n\n{result.details}" if result.details else result.summary
    for chunk in chunk_lines(text):
        await dest.send(chunk, allowed_mentions=discord.AllowedMentions.none(), **kwargs)


class Abort(Exception):
    """A precondition failed; nothing has been changed."""


@dataclass
class Context:
    guild: discord.Guild
    data: SheetData
    roles_by_name: dict
    tier_roles: List[str]  # configured tiers that exist in the server
    notes: List[str]


async def prepare(bot: "TierBot") -> Context:
    cfg = bot.cfg
    guild = bot.get_guild(cfg.guild_id)
    if guild is None:
        raise Abort(f"Bot is not in the server with GUILD_ID {cfg.guild_id}.")
    if not guild.chunked:
        await guild.chunk()
    try:
        data = await bot.sheets.get(force=True)
    except SheetError as e:
        raise Abort(str(e)) from e

    roles_by_name = {r.name: r for r in guild.roles}
    notes = [f"TIER_ROLES entry {n!r} has no matching Discord role" for n in cfg.tier_roles if n not in roles_by_name]
    tier_roles = [n for n in cfg.tier_roles if n in roles_by_name]
    if cfg.spectator_role not in roles_by_name:
        raise Abort(f"Spectator role {cfg.spectator_role!r} doesn't exist. Create it or fix SPECTATOR_ROLE.")
    too_high = [n for n in (*tier_roles, cfg.spectator_role) if roles_by_name[n] >= guild.me.top_role]
    if too_high:
        raise Abort("The bot's role must be above these roles in Server Settings > Roles: "
                    + ", ".join(sorted(too_high)))
    return Context(guild, data, roles_by_name, tier_roles, notes)


async def apply_changes(ctx: Context, changes: Sequence[RoleChange], spectator_role: str) -> List[str]:
    """Give each member exactly their target role among the managed ones. Returns failures."""
    managed = set(ctx.tier_roles) | {spectator_role}
    failures: List[str] = []
    for ch in changes:
        member = ctx.guild.get_member(ch.member_id)
        if member is None:
            continue  # left the server mid-run
        new_roles = [r for r in member.roles if not r.is_default() and r.name not in managed]
        new_roles.append(ctx.roles_by_name[ch.after])
        try:
            await member.edit(roles=new_roles, reason=REASON)
        except discord.HTTPException as e:
            failures.append(f"<@{ch.member_id}>: {e}")
    return failures


async def run_sync(bot: "TierBot", *, dry_run: bool = False, force: bool = False) -> SyncResult:
    cfg = bot.cfg
    async with bot.sync_lock:
        def abort(reason: str, plan: Optional[SyncPlan] = None, anomalies: Sequence[str] = ()) -> SyncResult:
            s, d = format_report(plan, dry_run=dry_run, spectator_role=cfg.spectator_role,
                                 anomalies=anomalies, aborted=reason)
            return SyncResult(s, d, aborted=True)

        try:
            ctx = await prepare(bot)
        except Abort as e:
            return abort(str(e))

        plan = plan_sync(snapshot(ctx.guild.members), ctx.data, ctx.tier_roles, cfg.spectator_role,
                         cfg.ignore_statuses, cfg.nosync_role)
        notes = list(ctx.notes)
        if cfg.nosync_role not in ctx.roles_by_name:
            notes.append(f"No {cfg.nosync_role!r} role in the server, so nobody is being skipped")
        reason = guard_reason(plan, cfg.max_demote_pct)
        if reason and not force and not dry_run:
            return abort(reason, plan, ctx.data.anomalies)
        if reason and dry_run:
            notes.append("Safety guard would block a live run: " + reason)

        failures = [] if dry_run else await apply_changes(ctx, plan.changes, cfg.spectator_role)
        if not dry_run:
            record_sync()
        s, d = format_report(plan, dry_run=dry_run, spectator_role=cfg.spectator_role,
                             failures=failures, notes=notes, anomalies=ctx.data.anomalies)
        return SyncResult(s, d)


async def run_clear(bot: "TierBot", *, apply: bool) -> SyncResult:
    cfg = bot.cfg
    title = "Clear manual tiers" + ("" if apply else " (preview, nothing changed)")
    async with bot.sync_lock:
        try:
            ctx = await prepare(bot)
        except Abort as e:
            return SyncResult(f"**{title} ABORTED, nothing changed**\nReason: {e}", "", aborted=True)
        changes = plan_clear(snapshot(ctx.guild.members), ctx.data, ctx.tier_roles, cfg.spectator_role,
                             cfg.ignore_statuses, cfg.nosync_role)
        failures = await apply_changes(ctx, changes, cfg.spectator_role) if apply else []
        lines = [f"- <@{c.member_id}>: {', '.join(c.before)} removed" for c in changes]
        if failures:
            lines += ["", "**Failed to update**"] + [f"- {f}" for f in failures]
        return SyncResult(f"**{title}**\n{len(changes)} member(s)", "\n".join(lines))
