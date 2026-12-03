import asyncio

import pytest

from sheets import (SheetClient, SheetColumns, SheetData, SheetError, build_sheet_data, extract_sheet_id,
                    load_sheet_id, read_csv, save_sheet_id)

COLS = SheetColumns(mms_rsc="RSC ID", mms_discord="Discord ID", ct_rsc="RSC ID", ct_name="Name",
                    ct_tier="Tier", ct_mmr="Current MMR", ct_base_mmr="Base MMR",
                    ct_status="Contract Status",
                    ct_franchise="Franchise", ct_team="Team")

ID_A, ID_B, ID_C = "111111111111111111", "222222222222222222", "333333333333333333"

CONTRACTS = (
    "Name,RSC ID,Franchise,Team,Base MMR,Current MMR,Tier,Contract Status\n"
    "Alice,rsc001,Wolves,Pups,1450,1500,Elite,Rostered\n"
    "Bob,RSC002,Bears,Cubs,1200,1200,Veteran,Free Agent\n"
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
    assert rsc == "RSC001" and c.tier == "Elite" and c.mmr == "1500" and c.base_mmr == "1450" and c.status == "Rostered"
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
    contracts = CONTRACTS + "Alice,RSC001,Wolves,Pups,1450,1500,Master\n"
    data = build_sheet_data(mms(f"{ID_C},RSC001"), contracts, COLS)
    assert "RSC001" in data.ambiguous_rsc_ids


NEW_ID = "1AbC-dEf_GhIjKlMnOpQrStUvWxYz012345"


@pytest.mark.parametrize("link", [
    f"https://docs.google.com/spreadsheets/d/{NEW_ID}/edit?gid=0#gid=0",
    f" https://docs.google.com/spreadsheets/u/1/d/{NEW_ID} ",
])
def test_sheet_id_from_link(link):
    assert extract_sheet_id(link) == NEW_ID


@pytest.mark.parametrize("link", ["hello", "https://example.com/d/" + NEW_ID,
                                  "https://docs.google.com/spreadsheets/d/e/2PACX-abc/pubhtml"])
def test_bad_links_are_rejected(link):
    assert extract_sheet_id(link) is None


def test_saved_sheet_wins_until_env_is_edited(tmp_path):
    path = str(tmp_path / "s.json")
    assert load_sheet_id(path, "env1") == "env1"
    save_sheet_id(path, "season28", "env1")
    assert load_sheet_id(path, "env1") == "season28"
    assert load_sheet_id(path, "env2") == "env2"


def test_switching_during_a_fetch_does_not_cache_the_old_sheet():
    client = SheetClient("old", "MMS", "Contracts", COLS)
    new_data = SheetData()

    async def fake_fetch(session, sheet_id, tab):
        client.use("new", new_data)
        return mms(f"{ID_A},RSC001") if tab == "MMS" else CONTRACTS

    client._fetch = fake_fetch

    async def run():
        await client.get(force=True)
        return await client.get()

    assert asyncio.run(run()) is new_data
