"""测试家庭入住：整户候选单、分住同意、并发只生效一次、中断恢复、取消释放、临时接待。"""
from __future__ import annotations

import unittest

from app.services.family_checkin import family_checkin
from app.services.shelter import ShelterService
from app.store import store

SPORT = 1       # 福州市体育馆：空 3 床
JINAN = 5       # 福州市晋安区青少年活动中心：空 2 床
CLOSED = 4      # 石家庄市全民健身中心：已关闭


class FamilyCheckinCase(unittest.TestCase):
    def setUp(self) -> None:
        # 每个用例都从同一份示例数据出发，避免病例之间互相污染。
        self._shelter_backup = [dict(row) for row in store.rows("shelter")]
        family_checkin.reset()

    def tearDown(self) -> None:
        store.rows("shelter")[:] = [dict(row) for row in self._shelter_backup]
        family_checkin.reset()

    def _split_family_ticket(self):
        family_checkin.register_consent(1, {"分住同意": True})
        result = family_checkin.reserve({
            "family_id": 1,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 3},
                {"shelter_id": JINAN, "床位数": 2},
            ],
        })
        self.assertTrue(result["ok"], result["message"])
        return result["candidate"]

    def _find_allocation(self, candidate, shelter_id):
        return next(item for item in candidate["allocations"] if item["shelter_id"] == shelter_id)


class TestWholeFamilyTicket(FamilyCheckinCase):
    def test_board_lists_candidate_shelters_and_quota(self):
        board = family_checkin.get_board()
        by_name = {row["场所名称"]: row for row in board["shelters"]}
        self.assertEqual(by_name["福州市体育馆"]["可办理名额"], 3)
        self.assertEqual(by_name["福州市晋安区青少年活动中心"]["可办理名额"], 2)
        self.assertFalse(by_name["石家庄市全民健身中心"]["可办理"])
        self.assertEqual(board["metrics"]["已安置人数"], 0)
        self.assertEqual(board["metrics"]["候补家庭"], 3)

    def test_split_requires_consent_and_keeps_family_waiting(self):
        result = family_checkin.reserve({
            "family_id": 1,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 3},
                {"shelter_id": JINAN, "床位数": 2},
            ],
        })
        self.assertFalse(result["ok"])
        self.assertTrue(result["waiting"])
        self.assertEqual(result["family"]["状态"], "候补中")
        # 未同意分住时不能占用任何床位。
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 3)

    def test_short_of_one_bed_stays_waiting(self):
        family_checkin.register_consent(1, {"分住同意": True})
        result = family_checkin.reserve({
            "family_id": 1,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 3},
                {"shelter_id": JINAN, "床位数": 1},
            ],
        })
        self.assertFalse(result["ok"])
        self.assertEqual(result["本次缺口"], 1)
        self.assertIn("仍在等候", result["message"])
        self.assertEqual(result["family"]["状态"], "候补中")
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 3)
        self.assertEqual(store.find("shelter", JINAN)["空闲床位数"], 2)

    def test_shelter_not_enabled_has_no_quota(self):
        result = family_checkin.reserve({
            "family_id": 2,
            "allocations": [{"shelter_id": 6, "床位数": 3}],
        })
        self.assertFalse(result["ok"])
        self.assertIn("尚未启用", result["message"])

    def test_closed_shelter_rejects_new_family(self):
        result = family_checkin.reserve({
            "family_id": 2,
            "allocations": [{"shelter_id": CLOSED, "床位数": 3}],
        })
        self.assertFalse(result["ok"])
        self.assertIn("已关闭", result["message"])

        service = ShelterService()
        _, message = service.run_action(SPORT, "关闭撤离")
        self.assertIn("不再向新到家庭发放床位", message)
        result = family_checkin.reserve({"family_id": 3, "allocations": [{"shelter_id": SPORT, "床位数": 2}]})
        self.assertFalse(result["ok"])

    def test_concurrent_submit_bed_taken_once(self):
        """另一位值班员同时提交时，同一张床只能被一单占用。"""
        family_checkin.register_consent(1, {"分住同意": True})
        family_checkin.register_consent(2, {"分住同意": True})
        first = family_checkin.reserve({
            "family_id": 1,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 3},
                {"shelter_id": JINAN, "床位数": 2},
            ],
            "request_id": "desk-a",
        })
        second = family_checkin.reserve({
            "family_id": 2,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 2},
                {"shelter_id": JINAN, "床位数": 1},
            ],
            "request_id": "desk-b",
        })
        self.assertTrue(first["ok"])
        self.assertFalse(second["ok"])
        self.assertTrue(second["waiting"])
        self.assertEqual(second["family"]["户主姓名"], "陈强")
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 0)
        self.assertEqual(store.find("shelter", JINAN)["空闲床位数"], 0)

        board = family_checkin.get_board()
        self.assertEqual(board["metrics"]["已预留未到场床位"], 5)
        self.assertEqual(board["metrics"]["已安置人数"], 0)

    def test_replay_same_request_id_does_not_double_reserve(self):
        family_checkin.register_consent(1, {"分住同意": True})
        payload = {
            "family_id": 1,
            "allocations": [
                {"shelter_id": SPORT, "床位数": 3},
                {"shelter_id": JINAN, "床位数": 2},
            ],
            "request_id": "same-ticket",
        }
        first = family_checkin.reserve(payload)
        replay = family_checkin.reserve(payload)
        self.assertEqual(first["candidate"]["候选单号"], replay["candidate"]["候选单号"])
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 0)
        self.assertEqual(len(family_checkin.get_board()["candidates"]), 1)


class TestCheckin(FamilyCheckinCase):
    def test_partial_checkin_survives_reload_and_resume(self):
        candidate = self._split_family_ticket()
        first = family_checkin.checkin(candidate["id"], {
            "shelter_id": SPORT,
            "members": ["王芳", "王大宝", "王二宝"],
        })
        self.assertTrue(first["ok"])
        self.assertEqual(first["family"]["状态"], "部分入住")

        # 刷新页面后重新读取候选单，已到场的三名家人仍在原户。
        reloaded = family_checkin.get_candidate(candidate["id"])
        sport = self._find_allocation(reloaded, SPORT)
        self.assertEqual(sport["已核销人数"], 3)
        self.assertEqual(sport["到场成员"], ["王芳", "王大宝", "王二宝"])
        self.assertEqual(reloaded["family"]["已入住人数"], 3)
        self.assertEqual(reloaded["未到人数"], 2)

        # 换班后由接班人凭原单继续登记剩下的家人。
        second = family_checkin.checkin(candidate["id"], {
            "shelter_id": JINAN,
            "members": ["王三妹", "王小宝"],
        })
        self.assertTrue(second["ok"])
        self.assertEqual(second["candidate"]["状态"], "已入住")
        board = family_checkin.get_board()
        self.assertEqual(board["metrics"]["已安置人数"], 5)
        self.assertEqual(board["metrics"]["待入住候选单"], 0)

    def test_repeat_submit_does_not_erase_completed_checkin(self):
        candidate = self._split_family_ticket()
        family_checkin.checkin(candidate["id"], {
            "shelter_id": SPORT,
            "members": ["王芳", "王大宝", "王二宝"],
        })
        replay = family_checkin.checkin(candidate["id"], {
            "shelter_id": SPORT,
            "members": ["王芳", "王大宝", "王二宝"],
        })
        self.assertFalse(replay["ok"])
        self.assertEqual(replay["candidate"]["已核销总数"], 3)
        self.assertEqual(len(family_checkin.get_board()["lodgings"]), 1)

    def test_checkin_cannot_exceed_reserved_beds(self):
        candidate = self._split_family_ticket()
        result = family_checkin.checkin(candidate["id"], {
            "shelter_id": SPORT,
            "members": ["王芳", "大宝", "二宝", "三宝"],
        })
        self.assertFalse(result["ok"])
        self.assertEqual(self._find_allocation(result["candidate"], SPORT)["已核销人数"], 0)

    def test_waiting_family_not_counted_as_admitted(self):
        candidate = self._split_family_ticket()
        family_checkin.checkin(candidate["id"], {"shelter_id": SPORT, "delta": 3})
        board = family_checkin.get_board()
        waiting = next(item for item in board["families"] if item["户主姓名"] == "陈强")
        self.assertEqual(waiting["状态"], "候补中")
        self.assertEqual(waiting["已入住人数"], 0)
        self.assertEqual(board["metrics"]["已安置人数"], 3)


class TestCancelAndRelease(FamilyCheckinCase):
    def test_cancel_releases_beds_but_keeps_lodged_family(self):
        candidate = self._split_family_ticket()
        family_checkin.checkin(candidate["id"], {
            "shelter_id": SPORT,
            "members": ["王芳", "王大宝", "王二宝"],
        })
        cancel = family_checkin.cancel_candidate(candidate["id"], {"family_id": 1})
        self.assertTrue(cancel["ok"])
        self.assertEqual(cancel["released_beds"], 2)
        self.assertEqual(store.find("shelter", JINAN)["空闲床位数"], 2)
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 0)

        board = family_checkin.get_board()
        self.assertEqual(board["metrics"]["已安置人数"], 3)
        wang = next(item for item in board["families"] if item["户主姓名"] == "王芳")
        self.assertEqual(wang["已入住人数"], 3)
        self.assertEqual(wang["状态"], "部分入住")

        # 两口之家申领释放的两床。
        result = family_checkin.reserve({
            "family_id": 3,
            "allocations": [{"shelter_id": JINAN, "床位数": 2}],
        })
        self.assertTrue(result["ok"])
        liu_ticket = result["candidate"]
        family_checkin.checkin(liu_ticket["id"], {
            "shelter_id": JINAN,
            "members": ["刘敏", "刘洋"],
        })
        lodgings = family_checkin.get_board()["lodgings"]
        self.assertEqual(
            sorted((item["户主姓名"], item["场所名称"], item["床位数"]) for item in lodgings),
            [
                ("刘敏", "福州市晋安区青少年活动中心", 2),
                ("王芳", "福州市体育馆", 3),
            ],
        )

    def test_cancel_only_own_family(self):
        candidate = self._split_family_ticket()
        result = family_checkin.cancel_candidate(candidate["id"], {"family_id": 2})
        self.assertFalse(result["ok"])
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 0)

    def test_cancel_single_allocation(self):
        candidate = self._split_family_ticket()
        jinan = self._find_allocation(candidate, JINAN)
        result = family_checkin.cancel_allocation(candidate["id"], jinan["allocation_id"], {})
        self.assertTrue(result["ok"])
        self.assertEqual(result["released_beds"], 2)
        self.assertEqual(store.find("shelter", SPORT)["空闲床位数"], 0)


class TestTemporaryReception(FamilyCheckinCase):
    def test_waiting_family_gets_reception_without_a_bed(self):
        # 体育馆与晋安都被订满，三口之家仍有缺口。
        self._split_family_ticket()
        family_checkin.cancel_candidate(1, {})
        # 让候补状态干净：直接取消后三口之家仍无床位。
        reception = family_checkin.create_reception({
            "family_id": 2,
            "shelter_id": SPORT,
            "带幼儿": True,
        })
        self.assertTrue(reception["ok"])
        ticket = reception["reception"]
        issued = family_checkin.issue_reception(ticket["id"], {"毯子数量": 3, "热食份数": 3})
        self.assertTrue(issued["ok"])
        self.assertEqual(issued["reception"]["毯子发放数量"], 3)
        self.assertEqual(issued["reception"]["热食发放份数"], 3)

        board = family_checkin.get_board()
        chen = next(item for item in board["families"] if item["户主姓名"] == "陈强")
        self.assertEqual(chen["状态"], "候补中")
        self.assertEqual(chen["已入住人数"], 0)
        self.assertEqual(chen["已预留床位数"], 0)
        self.assertEqual(board["metrics"]["临时接待"], 1)
        self.assertEqual(board["metrics"]["已安置人数"], 0)

    def test_reception_rejected_when_whole_family_beds_exist(self):
        candidate = self._split_family_ticket()
        self.assertEqual(candidate["户主姓名"], "王芳")
        result = family_checkin.create_reception({"family_id": 1, "shelter_id": SPORT})
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
