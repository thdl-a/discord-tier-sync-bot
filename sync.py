"""Tier sync: pure planning logic (testable) + the Discord-side runner."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterable, List, Optional, Sequence, Set, Tuple

import discord

from sheets import SheetData, SheetError

if TYPE_CHECKING:
    from bot import TierBot

REASON = "ELC tier sync"
INLINE_LIMIT = 1900  # Discord messages max out at 2000 chars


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
    excluded: int = 0
    bots: int = 0
    unknown_tier: List[Tuple[str, str]] = field(default_factory=list)  # (display, tier)
    ambiguous: List[str] = field(default_factory=list)
    tiered_before: int = 0  # non-excluded members currently holding a tier role
    demotions: int = 0      # of those, how many would become Spectator


def plan_sync(members: Iterable[MemberSnapshot], data: SheetData, excluded_ids: Set[int],
              tier_roles: Sequence[str], spectator_role: str) -> SyncPlan:
    """Work out who needs which role. Tier names match role names case-insensitively."""
    tier_lookup = {r.strip().lower(): r for r in tier_roles}
    tier_set = set(tier_roles)
    managed = tier_set | {spectator_role}
    plan = SyncPlan()

    for m in members:
        if m.bot:
            plan.bots += 1
            continue
        if m.id in excluded_ids:
            plan.excluded += 1
            continue

        held = tuple(sorted(r for r in m.role_names if r in managed))
        had_tier = any(r in tier_set for r in held)

        rsc = data.discord_to_rsc.get(m.id)
        if m.id in data.ambiguous_discord_ids or (rsc and rsc in data.ambiguous_rsc_ids):
            plan.ambiguous.append(m.display)
            continue
        contract = data.contracts.get(rsc) if rsc else None
        tier = contract.tier.strip() if contract else ""

        if tier:
            desired = tier_lookup.get(tier.lower())
            if desired is None:
                plan.unknown_tier.append((m.display, tier))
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
        counts = [f"{len(plan.changes)} change(s)", f"{plan.unchanged} unchanged", f"{plan.excluded} excluded"]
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
            lines.append(f"== {name} ({len(items)}) ==")
            lines.extend(f"- {i}" for i in items)
            lines.append("")

    if plan is not None:
        def fmt(c: RoleChange) -> str:
            return f"{c.display} ({c.member_id}): {', '.join(c.before) or 'none'} -> {c.after}"
        section("Tier set/changed", [fmt(c) for c in plan.changes if c.after != spectator_role])
        section(f"Set to {spectator_role}", [fmt(c) for c in plan.changes if c.after == spectator_role])
        section("Tier has no matching role (left untouched)", [f"{d}: {t!r}" for d, t in plan.unknown_tier])
        section("Conflicting sheet data (left untouched)", plan.ambiguous)
    section("Failed to update", failures)
    section("Sheet issues", anomalies)
    section("Notes", notes)
    return summary, "\n".join(lines).strip()


# ---------------------------------------------------------------- Discord side

@dataclass
class SyncResult:
    summary: str
    details: str
    aborted: bool = False


async def send_report(dest, result: SyncResult, **kwargs) -> None:
    """Send a report to a channel or interaction followup, as a file when it's long."""
    none = discord.AllowedMentions.none()
    if not result.details:
        await dest.send(result.summary, allowed_mentions=none, **kwargs)
    elif len(result.summary) + len(result.details) + 10 <= INLINE_LIMIT:
        await dest.send(f"{result.summary}\n```\n{result.details}\n```", allowed_mentions=none, **kwargs)
    else:
        file = discord.File(io.BytesIO(result.details.encode()), filename="sync-report.txt")
        await dest.send(result.summary, file=file, allowed_mentions=none, **kwargs)


async def run_sync(bot: "TierBot", *, dry_run: bool = False, force: bool = False) -> SyncResult:
    cfg = bot.cfg
    async with bot.sync_lock:
        def abort(reason: str, plan: Optional[SyncPlan] = None, anomalies: Sequence[str] = ()) -> SyncResult:
            s, d = format_report(plan, dry_run=dry_run, spectator_role=cfg.spectator_role,
                                 anomalies=anomalies, aborted=reason)
            return SyncResult(s, d, aborted=True)

        guild = bot.get_guild(cfg.guild_id)
        if guild is None:
            return abort(f"Bot is not in the server with GUILD_ID {cfg.guild_id}.")
        if not guild.chunked:
            await guild.chunk()

        try:
            data = await bot.sheets.get(force=True)
        except SheetError as e:
            return abort(str(e))

        roles_by_name = {r.name: r for r in guild.roles}
        notes = [f"TIER_ROLES entry {n!r} has no matching Discord role" for n in cfg.tier_roles
                 if n not in roles_by_name]
        tier_roles = [n for n in cfg.tier_roles if n in roles_by_name]
        spectator = roles_by_name.get(cfg.spectator_role)
        if spectator is None:
            return abort(f"Spectator role {cfg.spectator_role!r} doesn't exist. Create it or fix SPECTATOR_ROLE.")

        managed_names = set(tier_roles) | {cfg.spectator_role}
        too_high = [n for n in managed_names if roles_by_name[n] >= guild.me.top_role]
        if too_high:
            return abort("The bot's role must be above these roles in Server Settings > Roles: "
                         + ", ".join(sorted(too_high)))

        snapshots = [MemberSnapshot(m.id, m.display_name, m.bot, frozenset(r.name for r in m.roles))
                     for m in guild.members]
        plan = plan_sync(snapshots, data, bot.exclusions.ids, tier_roles, cfg.spectator_role)

        reason = guard_reason(plan, cfg.max_demote_pct)
        if reason and not force and not dry_run:
            return abort(reason, plan, data.anomalies)
        if reason and dry_run:
            notes.append("Safety guard would block a live run: " + reason)

        failures: List[str] = []
        if not dry_run:
            for ch in plan.changes:
                member = guild.get_member(ch.member_id)
                if member is None:
                    continue  # left the server mid-sync
                new_roles = [r for r in member.roles if not r.is_default() and r.name not in managed_names]
                new_roles.append(roles_by_name[ch.after])
                try:
                    await member.edit(roles=new_roles, reason=REASON)
                except discord.HTTPException as e:
                    failures.append(f"{ch.display} ({ch.member_id}): {e}")

        s, d = format_report(plan, dry_run=dry_run, spectator_role=cfg.spectator_role,
                             failures=failures, notes=notes, anomalies=data.anomalies)
        return SyncResult(s, d)
