import json
from unittest.mock import patch

import district_helper
import multi_account_manager


def test_classify_group_separates_rental_and_non_rental():
    c1 = district_helper.classify_group_for_master("Phòng trọ sinh viên Quận 10", "https://facebook.com/groups/ptq10")
    assert c1["is_rental"] is True
    assert "Quận 10" in c1["districts"]

    c2 = district_helper.classify_group_for_master("CHO THUÊ CĂN HỘ BÌNH THẠNH", "https://facebook.com/groups/chbt")
    assert c2["is_rental"] is True
    assert "Bình Thạnh" in c2["districts"]

    c3 = district_helper.classify_group_for_master("Phòng trọ giá rẻ TP.HCM", "https://facebook.com/groups/pthcm")
    assert c3["is_rental"] is True
    assert "Nhóm chung TP.HCM" in c3["districts"]

    c4 = district_helper.classify_group_for_master("Review Đồ Ăn Quận 1", "https://facebook.com/groups/foodq1")
    assert c4["is_rental"] is False
    assert c4["districts"] == [district_helper.NON_RENTAL_LABEL]

    c5 = district_helper.classify_group_for_master("Tuyển dụng việc làm Quận 3", "https://facebook.com/groups/jobq3")
    assert c5["is_rental"] is False
    assert c5["districts"] == [district_helper.NON_RENTAL_LABEL]

    c6 = district_helper.classify_group_for_master("Hội Bạn Thân Sài Gòn", "https://facebook.com/groups/banthan")
    assert c6["is_rental"] is False
    assert c6["districts"] == [district_helper.NON_RENTAL_LABEL]

    ok, reason = district_helper.is_group_suitable("Review Đồ Ăn Quận 1", ["Quận 1"])
    assert ok is False
    assert reason == district_helper.NON_RENTAL_LABEL

    multi = district_helper.classify_group_for_master("Phòng trọ Quận 5 - Quận 10", "https://facebook.com/groups/ptq5q10")
    assert multi["is_rental"] is True
    assert "Quận 5" in multi["districts"]
    assert "Quận 10" in multi["districts"]
    ok_q5, _ = district_helper.is_group_suitable("Phòng trọ Quận 5 - Quận 10", ["Quận 5"])
    ok_q10, _ = district_helper.is_group_suitable("Phòng trọ Quận 5 - Quận 10", ["Quận 10"])
    assert ok_q5 is True and ok_q10 is True


def test_build_master_groups_syncs_rental_only_to_nick1(tmp_path):
    groups_cfg = tmp_path / "groups_config.json"
    nick1_file = tmp_path / "nick1_groups.json"
    groups_cfg.write_text(
        json.dumps([
            {
                "name": "Quận 10",
                "url": "https://facebook.com/groups/q10known",
                "districts": ["Quận 10"],
                "members_count": 250000,
                "members_text": "250K TV",
                "is_rental": True,
            }
        ]),
        encoding="utf-8",
    )

    scraped = [
        {"name": "Quận 10", "url": "https://facebook.com/groups/q10known", "group_id": "q10known", "members_count": 0},
        {"name": "Phòng Trọ Quận 1", "url": "https://facebook.com/groups/ptq1", "group_id": "ptq1", "members_count": 120000, "members_text": "120K TV"},
        {"name": "Cộng Đồng Game Thủ", "url": "https://facebook.com/groups/gamers", "group_id": "gamers", "members_count": 50000},
    ]

    with patch.object(district_helper, "GROUPS_CACHE_FILE", str(groups_cfg)), \
         patch.object(multi_account_manager, "get_account_joined_groups_file", return_value=str(nick1_file)):
        res = district_helper.build_and_save_master_groups_from_nick1(scraped)
        assert res["total"] == 3
        assert res["rental_count"] == 2
        assert res["non_rental_count"] == 1

        saved_master = json.loads(groups_cfg.read_text(encoding="utf-8"))
        q10 = next(g for g in saved_master if g["url"].endswith("q10known"))
        assert q10["members_count"] == 250000
        assert q10["is_rental"] is True
        assert q10["districts"] == ["Quận 10"]

        gamers = next(g for g in saved_master if g["url"].endswith("gamers"))
        assert gamers["is_rental"] is False
        assert gamers["districts"] == [district_helper.NON_RENTAL_LABEL]

        nick1_saved = json.loads(nick1_file.read_text(encoding="utf-8"))
        nick1_urls = [g["url"] for g in nick1_saved["groups"]]
        assert "https://facebook.com/groups/q10known" in nick1_urls
        assert "https://facebook.com/groups/ptq1" in nick1_urls
        assert "https://facebook.com/groups/gamers" not in nick1_urls
