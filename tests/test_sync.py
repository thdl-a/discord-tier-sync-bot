from sheets import Contract, SheetData, norm_status
from sync import MemberSnapshot, chunk_lines, find_unlinked, format_report, guard_reason, plan_clear, plan_sync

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


def plan(members, data):
    return plan_sync(members, data, TIERS, SPEC)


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


def test_bots_are_skipped():
    p = plan([member(1, "Elite", bot=True)], SheetData())
    assert not p.changes and p.bots == 1


def test_spectator_plus_tier_off_the_sheet_is_kept():
    p = plan([member(1, SPEC, "Elite")], SheetData())
    assert not p.changes and p.manual == 1 and p.demotions == 0


def test_blank_tier_also_counts_as_off_the_sheet():
    p = plan([member(1, SPEC, "Elite")], sheet(m1=""))
    assert not p.changes and p.manual == 1


def test_manual_spectator_who_joins_the_sheet_is_synced():
    p = plan([member(1, SPEC, "Elite")], sheet(m1="Veteran"))
    assert p.changes[0].after == "Veteran" and p.manual == 0


def test_unknown_tier_is_left_untouched_and_reported():
    p = plan([member(1, "Elite")], sheet(m1="Galactic"))
    assert not p.changes and p.unknown_tier == [(1, "Galactic")]


def test_ambiguous_member_is_left_untouched():
    data = sheet(m1="Elite")
    data.ambiguous_discord_ids.add(1)
    p = plan([member(1, "Veteran")], data)
    assert not p.changes and p.ambiguous == [1]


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
    assert "- <@1>: Veteran -> Elite" in details
    assert "- <@2>: Elite -> Spectator" in details


def test_long_reports_split_between_lines():
    lines = [f"- <@{i}>: Veteran -> Rival" for i in range(200)]
    chunks = chunk_lines("\n".join(lines))
    assert len(chunks) > 1 and all(len(c) <= 2000 for c in chunks)
    assert "\n".join(chunks).split("\n") == lines


def test_unlinked_lists_only_members_missing_from_mms():
    members = [member(1), member(2, SPEC, "Elite"), member(3, SPEC), member(4, bot=True)]
    lines = find_unlinked(members, sheet(m1="Elite"), TIERS, SPEC)
    assert lines == ["<@2> (manual tier: Elite)", "<@3>"]


def contract_sheet(mmr="1000", status="Rostered"):
    return SheetData(discord_to_rsc={1: "RSC1"},
                     contracts={"RSC1": Contract("RSC1", "P", "Elite", mmr, "F", "T", status=status)})


def test_no_mmr_is_not_contracted():
    assert plan([member(1, "Elite")], contract_sheet(mmr=" ")).changes[0].after == SPEC


def test_ignored_status_is_not_contracted():
    data = contract_sheet(status="Perm FA in Waiting.")
    p = plan_sync([member(1, "Elite")], data, TIERS, SPEC, {norm_status("permfa in waiting")})
    assert p.changes[0].after == SPEC


def test_other_free_agent_statuses_still_count():
    p = plan_sync([member(1)], contract_sheet(status="Permanent Free Agent"), TIERS, SPEC, {"permfainwaiting"})
    assert p.changes[0].after == "Elite"


def test_clear_only_strips_uncontracted_spectators_with_a_tier():
    members = [member(1, SPEC, "Elite"),    # not on sheet: cleared
               member(2, SPEC, "Veteran"),  # contracted: left alone
               member(3, "Master"),         # no Spectator: left alone
               member(4, SPEC),             # no tier: left alone
               member(5, SPEC, "Elite", bot=True)]
    changes = plan_clear(members, sheet(m2="Veteran"), TIERS, SPEC)
    assert [(c.member_id, c.before, c.after) for c in changes] == [(1, ("Elite",), SPEC)]


def test_clear_treats_ignored_status_as_not_contracted():
    data = contract_sheet(status="Former")
    assert len(plan_clear([member(1, SPEC, "Elite")], data, TIERS, SPEC, {"former"})) == 1


def test_nosync_role_skips_contracted_and_uncontracted_members():
    members = [member(1, "Elite", "NoSync"), member(2, "Master", "NoSync")]
    p = plan(members, sheet(m1="Veteran"))
    assert not p.changes and p.skipped == 2 and p.demotions == 0


def test_clear_leaves_nosync_members_alone():
    assert plan_clear([member(1, SPEC, "Elite", "NoSync")], SheetData(), TIERS, SPEC) == []
