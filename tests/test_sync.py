from sheets import Contract, SheetData
from sync import MemberSnapshot, format_report, guard_reason, plan_sync

TIERS = ["Elite", "Veteran", "Master"]
SPEC = "Spectator"


def member(i, *roles, bot=False):
    return MemberSnapshot(i, f"user{i}", bot, frozenset(roles))


def sheet(**tiers_by_id):
    """sheet(m1="Elite") -> member 1 linked to RSC1 with tier Elite."""
    data = SheetData()
    for key, tier in tiers_by_id.items():
        i = int(key[1:])
        data.discord_to_rsc[i] = f"RSC{i}"
        data.contracts[f"RSC{i}"] = Contract(f"RSC{i}", f"P{i}", tier, "1000", "F", "T")
    return data


def plan(members, data, excluded=()):
    return plan_sync(members, data, set(excluded), TIERS, SPEC)


def test_assigns_tier_to_member_without_roles():
    p = plan([member(1, "Other")], sheet(m1="Elite"))
    assert [(c.member_id, c.before, c.after) for c in p.changes] == [(1, (), "Elite")]


def test_correct_role_is_unchanged():
    p = plan([member(1, "Elite", "Other")], sheet(m1="Elite"))
    assert not p.changes and p.unchanged == 1


def test_tier_change_replaces_old_tier():
    p = plan([member(1, "Veteran")], sheet(m1="Elite"))
    assert p.changes[0].before == ("Veteran",) and p.changes[0].after == "Elite"


def test_multiple_stale_roles_are_cleaned_up():
    p = plan([member(1, "Elite", "Veteran", SPEC)], sheet(m1="Elite"))
    assert p.changes[0].after == "Elite"
    assert set(p.changes[0].before) == {"Elite", "Veteran", SPEC}


def test_tier_name_match_is_case_insensitive():
    p = plan([member(1)], sheet(m1=" elite "))
    assert p.changes[0].after == "Elite"


def test_not_in_mms_becomes_spectator():
    p = plan([member(1, "Elite")], SheetData())
    assert p.changes[0].after == SPEC and p.demotions == 1


def test_in_mms_but_not_in_contracts_becomes_spectator():
    data = SheetData(discord_to_rsc={1: "RSC1"})
    assert plan([member(1)], data).changes[0].after == SPEC


def test_blank_tier_becomes_spectator():
    assert plan([member(1)], sheet(m1="")).changes[0].after == SPEC


def test_existing_spectator_unchanged():
    p = plan([member(1, SPEC)], SheetData())
    assert not p.changes and p.unchanged == 1


def test_excluded_and_bots_are_skipped():
    p = plan([member(1, "Elite"), member(2, bot=True)], SheetData(), excluded={1})
    assert not p.changes and p.excluded == 1 and p.bots == 1


def test_unknown_tier_is_left_untouched_and_reported():
    p = plan([member(1, "Elite")], sheet(m1="Galactic"))
    assert not p.changes and p.unknown_tier == [("user1", "Galactic")]


def test_ambiguous_member_is_left_untouched():
    data = sheet(m1="Elite")
    data.ambiguous_discord_ids.add(1)
    p = plan([member(1, "Veteran")], data)
    assert not p.changes and p.ambiguous == ["user1"]


def test_guard_trips_on_mass_demotion():
    members = [member(i, "Elite") for i in range(10)]
    p = plan(members, SheetData())  # sheet "empty": everyone would be demoted
    assert p.demotions == 10 and p.tiered_before == 10
    assert guard_reason(p, max_pct=30) is not None


def test_guard_ignores_small_numbers():
    members = [member(i, "Elite") for i in range(3)]
    assert guard_reason(plan(members, SheetData()), max_pct=30) is None


def test_guard_allows_normal_churn():
    members = [member(i, "Elite") for i in range(20)]
    data = sheet(**{f"m{i}": "Elite" for i in range(15)})  # 5 of 20 = 25%
    p = plan(members, data)
    assert p.demotions == 5
    assert guard_reason(p, max_pct=30) is None


def test_report_lists_changes():
    p = plan([member(1, "Veteran"), member(2, "Elite")], sheet(m1="Elite"))
    summary, details = format_report(p, dry_run=True, spectator_role=SPEC)
    assert "dry run" in summary and "2 change(s)" in summary
    assert "user1 (1): Veteran -> Elite" in details
    assert "user2 (2): Elite -> Spectator" in details
