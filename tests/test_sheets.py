import pytest

from sheets import SheetColumns, SheetError, build_sheet_data, read_csv

COLS = SheetColumns(mms_rsc="RSC ID", mms_discord="Discord ID", ct_rsc="RSC ID", ct_name="Name",
                    ct_tier="Tier", ct_mmr="MMR", ct_franchise="Franchise", ct_team="Team")

ID_A, ID_B, ID_C = "111111111111111111", "222222222222222222", "333333333333333333"

CONTRACTS = (
    "Name,RSC ID,Franchise,Team,MMR,Tier\n"
    "Alice,rsc001,Wolves,Pups,1500,Elite\n"
    "Bob,RSC002,Bears,Cubs,1200,Veteran\n"
)


def mms(*rows):
    return "Discord ID,RSC ID\n" + "\n".join(rows) + "\n"


def test_header_lookup_is_by_name_and_case_insensitive():
    rows = read_csv("x,rsc id,DISCORD ID\n1,R1,123\n", "MMS", ["RSC ID", "Discord ID"])
    assert rows == [{"RSC ID": "R1", "Discord ID": "123"}]


def test_missing_column_raises():
    with pytest.raises(SheetError, match="missing column"):
        read_csv("Name,Tier\nA,Elite\n", "Contracts", ["RSC ID"])


def test_empty_tab_raises():
    with pytest.raises(SheetError):
        read_csv("RSC ID,Discord ID\n", "MMS", ["RSC ID", "Discord ID"])


def test_builds_mappings_and_normalises_rsc_case():
    data = build_sheet_data(mms(f"{ID_A},RSC001", f"{ID_B},rsc002"), CONTRACTS, COLS)
    assert data.discord_to_rsc == {int(ID_A): "RSC001", int(ID_B): "RSC002"}
    rsc, c = data.lookup(int(ID_A))
    assert rsc == "RSC001" and c.tier == "Elite" and c.mmr == "1500"
    assert not data.anomalies


def test_rounded_or_malformed_discord_ids_are_reported_not_used():
    data = build_sheet_data(mms("1.23457E+17,RSC001", "12345,RSC002"), CONTRACTS, COLS)
    assert data.discord_to_rsc == {}
    assert len(data.anomalies) == 2


def test_blank_discord_id_is_skipped_silently():
    data = build_sheet_data(mms(",RSC001"), CONTRACTS, COLS)
    assert data.discord_to_rsc == {} and not data.anomalies


def test_discord_id_linked_to_two_rsc_ids_is_ambiguous():
    data = build_sheet_data(mms(f"{ID_A},RSC001", f"{ID_A},RSC002"), CONTRACTS, COLS)
    assert int(ID_A) in data.ambiguous_discord_ids
    assert data.anomalies


def test_same_discord_id_same_rsc_twice_is_fine():
    data = build_sheet_data(mms(f"{ID_A},RSC001", f"{ID_A},rsc001"), CONTRACTS, COLS)
    assert not data.ambiguous_discord_ids and not data.anomalies


def test_duplicate_contract_with_different_tier_is_ambiguous():
    contracts = CONTRACTS + "Alice,RSC001,Wolves,Pups,1500,Master\n"
    data = build_sheet_data(mms(f"{ID_C},RSC001"), contracts, COLS)
    assert "RSC001" in data.ambiguous_rsc_ids
