"""家庭入住领域服务：按家庭人数预留床位、发放候选单、核销到场、释放余床与临时接待。

业务约束
- 候选单只有在整户可用床位达到家庭人数时才发放；不足时家庭明确留在候补状态。
- 分住（跨多个场所）必须先登记家庭同意。
- 床位余量在锁内检查并扣减，同一张床只能被一次申请占用；相同 request_id 重放不会重复扣床。
- 已关闭的场所不再向新到家庭发放床位。
- 入住核销是增量登记：中断后按候选单继续办理，不会抹掉已经到场的家人。
- 取消只释放尚未到场的预留床位，已经入住的床位仍归原家庭。
- 临时等候接待不占用住宿床位，家庭仍留在候补序列。
"""
from __future__ import annotations

import copy
import threading
from datetime import datetime
from typing import Any

from app.store import store

_LOCK = threading.RLock()

FAMILY_STATUS_WAITING = "候补中"
FAMILY_STATUS_READY = "可办理"
FAMILY_STATUS_PARTIAL = "部分入住"
FAMILY_STATUS_LODGED = "已入住"

SEED_FAMILIES: list[dict[str, Any]] = [
    {"户主姓名": "王芳", "家庭人数": 5, "联系电话": "138****1024",
     "受灾区域": "福州市鼓楼区", "带幼儿": False, "备注": "五口之家，同意分住"},
    {"户主姓名": "陈强", "家庭人数": 3, "联系电话": "139****2048",
     "受灾区域": "福州市晋安区", "带幼儿": True, "备注": "三口之家，带一名幼儿"},
    {"户主姓名": "刘敏", "家庭人数": 2, "联系电话": "137****4096",
     "受灾区域": "福州市台江区", "带幼儿": False, "备注": "两口之家"},
]

CANDIDATE_STATUS_PENDING = "待入住"
CANDIDATE_STATUS_PARTIAL = "部分入住"
CANDIDATE_STATUS_LODGED = "已入住"
CANDIDATE_STATUS_CANCELLED = "已取消"

CLOSED_STATUS = "已关闭"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text(value: Any) -> str:
    return str(value or "").strip()


class FamilyCheckinService:
    """家庭入住看板与办理动作的唯一入口。"""

    def __init__(self) -> None:
        self._families: list[dict[str, Any]] = []
        self._candidates: list[dict[str, Any]] = []
        self._lodgings: list[dict[str, Any]] = []
        self._receptions: list[dict[str, Any]] = []
        self._requests: dict[str, dict[str, Any]] = {}
        self._candidate_seq = 0
        self._allocation_seq = 0
        self._lodging_seq = 0
        self._reception_seq = 0
        self._family_seq = 0
        self._ticket_seq = 0
        self._reception_ticket_seq = 0
        self.reset()

    # ------------------------------------------------------------------ 基础
    def reset(self) -> None:
        """清空运行时数据并恢复示例候补家庭，供测试或换班时重新开始。"""
        with _LOCK:
            self._families.clear()
            self._candidates.clear()
            self._lodgings.clear()
            self._receptions.clear()
            self._requests.clear()
            self._candidate_seq = 0
            self._allocation_seq = 0
            self._lodging_seq = 0
            self._reception_seq = 0
            self._family_seq = 0
            self._ticket_seq = 0
            self._reception_ticket_seq = 0
            for index, seed in enumerate(SEED_FAMILIES):
                family = self._new_family(
                    name=seed["户主姓名"],
                    size=seed["家庭人数"],
                    phone=seed.get("联系电话", ""),
                    area=seed.get("受灾区域", ""),
                    with_child=bool(seed.get("带幼儿")),
                    operator="换班交接",
                )
                family["备注"] = seed.get("备注", "")
                family["id"] = index + 1
                self._family_seq = index + 1

    def _next_family_id(self) -> int:
        self._family_seq += 1
        return self._family_seq

    def _next_candidate_id(self) -> int:
        self._candidate_seq += 1
        return self._candidate_seq

    def _next_allocation_id(self) -> int:
        self._allocation_seq += 1
        return self._allocation_seq

    def _next_lodging_id(self) -> int:
        self._lodging_seq += 1
        return self._lodging_seq

    def _next_reception_id(self) -> int:
        self._reception_seq += 1
        return self._reception_seq

    def _next_ticket_no(self) -> str:
        self._ticket_seq += 1
        return f"RC-{_today()}-{self._ticket_seq:03d}"

    def _next_reception_no(self) -> str:
        self._reception_ticket_seq += 1
        return f"JD-{_today()}-{self._reception_ticket_seq:03d}"

    # ------------------------------------------------------------------ 场所
    @staticmethod
    def _shelters() -> list[dict[str, Any]]:
        return store.rows("shelter")

    def _shelter(self, shelter_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in self._shelters() if _as_int(row.get("id")) == shelter_id),
            None,
        )

    @staticmethod
    def _shelter_status(shelter: dict[str, Any]) -> str:
        return _text(shelter.get("status") or shelter.get("场所状态"))

    @staticmethod
    def _free_beds(shelter: dict[str, Any]) -> int:
        return max(0, _as_int(shelter.get("空闲床位数")))

    def _shelter_summary(self, shelter: dict[str, Any]) -> dict[str, Any]:
        shelter_id = _as_int(shelter.get("id"))
        reserved = 0
        lodged = 0
        admitted = 0
        for candidate in self._candidates:
            for allocation in candidate["allocations"]:
                if allocation["shelter_id"] != shelter_id:
                    continue
                if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
                    continue
                reserved += max(0, allocation["预留床位数"] - allocation["已核销人数"])
        for lodging in self._lodgings:
            if lodging["shelter_id"] == shelter_id and lodging["状态"] == "在住":
                lodged += _as_int(lodging["床位数"])
                admitted += _as_int(lodging["到场人数"])
        status = self._shelter_status(shelter)
        free = self._free_beds(shelter)
        available = status == "已启用" and free > 0
        return {
            "id": shelter_id,
            "场所名称": shelter.get("场所名称"),
            "场所类型": shelter.get("场所类型"),
            "所在区域": shelter.get("所在区域"),
            "场所状态": status,
            "空闲床位数": free,
            "已预留床位数": reserved,
            "已入住床位数": lodged,
            "已安置人数": admitted,
            "可办理名额": free if status == "已启用" else 0,
            "可办理": available,
        }

    def get_board(self) -> dict[str, Any]:
        """家庭入住看板：候选场所、可办理名额、候选单、候补家庭和临时接待。"""
        with _LOCK:
            shelters = [self._shelter_summary(row) for row in self._shelters()]
            open_shelters = [row for row in shelters if row["可办理"]]
            candidates = [
                copy.deepcopy(candidate)
                for candidate in self._candidates
                if candidate["状态"] != CANDIDATE_STATUS_CANCELLED
            ]
            families = [copy.deepcopy(family) for family in self._families]
            receptions = [
                copy.deepcopy(item)
                for item in self._receptions
                if item["状态"] in ("接待中", "物资已发放")
            ]
            lodgings = [
                copy.deepcopy(item)
                for item in self._lodgings
                if item["状态"] == "在住"
            ]
            waiting = [
                family for family in families
                if family["状态"] == FAMILY_STATUS_WAITING
            ]
            admitted = sum(_as_int(item["到场人数"]) for item in lodgings)
            reserved_remaining = sum(
                max(0, allocation["预留床位数"] - allocation["已核销人数"])
                for candidate in candidates
                for allocation in candidate["allocations"]
                if allocation["状态"] != CANDIDATE_STATUS_CANCELLED
            )
            return {
                "shelters": shelters,
                "候选场所": open_shelters,
                "families": families,
                "candidates": candidates,
                "lodgings": lodgings,
                "receptions": receptions,
                "metrics": {
                    "可办理场所": len(open_shelters),
                    "可办理名额": sum(row["可办理名额"] for row in shelters),
                    "待入住候选单": sum(
                        1 for item in candidates
                        if item["状态"] in (CANDIDATE_STATUS_PENDING, CANDIDATE_STATUS_PARTIAL)
                    ),
                    "候补家庭": len(waiting),
                    "已安置人数": admitted,
                    "已预留未到场床位": reserved_remaining,
                    "临时接待": len(receptions),
                },
                "说明": "已安置人数只统计实际到场入住人数；候补家庭不占用床位，也不计入已安置数。",
            }

    # ------------------------------------------------------------------ 家庭
    def _find_family(self, family_id: int) -> dict[str, Any] | None:
        return next(
            (item for item in self._families if item["id"] == family_id),
            None,
        )

    def _new_family(
        self,
        *,
        name: str,
        size: int,
        phone: str = "",
        area: str = "",
        with_child: bool = False,
        operator: str = "",
    ) -> dict[str, Any]:
        family = {
            "id": self._next_family_id(),
            "户主姓名": name,
            "家庭人数": size,
            "联系电话": phone,
            "受灾区域": area,
            "带幼儿": with_child,
            "状态": FAMILY_STATUS_WAITING,
            "分住同意": False,
            "分住同意时间": None,
            "已预留床位数": 0,
            "已入住人数": 0,
            "缺口": size,
            "当前候选单号": None,
            "最近申请说明": "",
            "登记时间": _now(),
            "创建人": operator or "安置员",
            "备注": "",
        }
        self._families.append(family)
        return family

    def register_family(self, payload: dict[str, Any]) -> dict[str, Any]:
        """登记等待家庭；已有同名未办结家庭时复用，避免重复排队。"""
        request_key = self._request_key("register", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])

            name = _text(payload.get("户主姓名") or payload.get("name"))
            size = _as_int(payload.get("家庭人数") or payload.get("size"))
            if not name:
                return {"ok": False, "message": "缺少户主姓名"}
            if size <= 0:
                return {"ok": False, "message": "家庭人数必须大于 0"}

            result: dict[str, Any]
            existing = next(
                (item for item in self._families
                 if item["户主姓名"] == name
                 and item["状态"] in (FAMILY_STATUS_WAITING, FAMILY_STATUS_READY)),
                None,
            )
            if existing is not None:
                family = existing
                result = {"ok": True, "message": "该家庭已在候补名单中，无需重复登记",
                          "family": copy.deepcopy(family)}
            else:
                family = self._new_family(
                    name=name,
                    size=size,
                    phone=_text(payload.get("联系电话")),
                    area=_text(payload.get("受灾区域")),
                    with_child=bool(payload.get("带幼儿")),
                    operator=_text(payload.get("operator") or payload.get("办理人")),
                )
                result = {"ok": True, "message": "家庭已登记，等候整户床位",
                          "family": copy.deepcopy(family)}
                self._recalculate_family(family)

            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def register_consent(self, family_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """登记家庭分住同意；分住候选单必须先有这一步。"""
        with _LOCK:
            family = self._find_family(family_id)
            if family is None:
                return {"ok": False, "message": f"家庭 {family_id} 不存在"}
            consent = payload.get("分住同意")
            if consent is None:
                consent = True
            if not bool(consent):
                return {"ok": False, "message": "未登记分住同意，不能发放分住候选单"}
            family["分住同意"] = True
            family["分住同意时间"] = _now()
            if _text(payload.get("operator") or payload.get("办理人")):
                family["分住登记人"] = _text(payload.get("operator") or payload.get("办理人"))
            return {"ok": True, "message": "已登记家庭分住同意", "family": copy.deepcopy(family)}

    # ------------------------------------------------------------------ 候选单
    def _recalculate_family(self, family: dict[str, Any]) -> None:
        lodged = sum(
            _as_int(item["到场人数"])
            for item in self._lodgings
            if item["family_id"] == family["id"] and item["状态"] == "在住"
        )
        reserved_remaining = 0
        active_candidate = False
        for candidate in self._candidates:
            if candidate["family_id"] != family["id"]:
                continue
            if candidate["状态"] == CANDIDATE_STATUS_CANCELLED:
                continue
            for allocation in candidate["allocations"]:
                if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
                    continue
                remaining = max(0, allocation["预留床位数"] - allocation["已核销人数"])
                reserved_remaining += remaining
                if remaining > 0:
                    active_candidate = True
                    family["当前候选单号"] = candidate["候选单号"]
        family["已入住人数"] = lodged
        family["已预留床位数"] = reserved_remaining
        family["缺口"] = max(0, family["家庭人数"] - lodged - reserved_remaining)
        if lodged >= family["家庭人数"]:
            family["状态"] = FAMILY_STATUS_LODGED
        elif lodged > 0:
            family["状态"] = FAMILY_STATUS_PARTIAL
        elif active_candidate:
            family["状态"] = FAMILY_STATUS_READY
        else:
            family["状态"] = FAMILY_STATUS_WAITING
        if not active_candidate:
            family["当前候选单号"] = None

    def _recalculate_candidate(self, candidate: dict[str, Any]) -> None:
        total_reserved = sum(item["预留床位数"] for item in candidate["allocations"])
        total_arrived = sum(item["已核销人数"] for item in candidate["allocations"])
        remaining = any(
            item["状态"] not in (CANDIDATE_STATUS_CANCELLED, CANDIDATE_STATUS_LODGED)
            for item in candidate["allocations"]
        )
        candidate["已核销总数"] = total_arrived
        candidate["未到人数"] = max(0, total_reserved - total_arrived)
        if total_arrived >= candidate["家庭人数"]:
            candidate["状态"] = CANDIDATE_STATUS_LODGED
        elif total_arrived > 0:
            candidate["状态"] = CANDIDATE_STATUS_PARTIAL
        elif remaining:
            candidate["状态"] = CANDIDATE_STATUS_PENDING
        else:
            candidate["状态"] = CANDIDATE_STATUS_CANCELLED
        candidate["可继续办理"] = remaining and total_arrived < candidate["家庭人数"]

    def _recalculate_allocation(self, allocation: dict[str, Any]) -> None:
        if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
            return
        if allocation["已核销人数"] >= allocation["预留床位数"]:
            allocation["状态"] = CANDIDATE_STATUS_LODGED
        elif allocation["已核销人数"] > 0:
            allocation["状态"] = CANDIDATE_STATUS_PARTIAL
        else:
            allocation["状态"] = CANDIDATE_STATUS_PENDING

    def _candidate_view(self, candidate: dict[str, Any]) -> dict[str, Any]:
        data = copy.deepcopy(candidate)
        family = self._find_family(candidate["family_id"])
        data["family"] = copy.deepcopy(family) if family else None
        data["lodgings"] = [
            copy.deepcopy(item) for item in self._lodgings
            if item["family_id"] == candidate["family_id"]
        ]
        data["可继续办理"] = bool(data.get("可继续办理", True))
        return data

    def reserve(self, payload: dict[str, Any]) -> dict[str, Any]:
        """提交整户床位申请；成功发放候选单，失败则家庭留在候补状态。"""
        request_key = self._request_key("reserve", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])

            family: dict[str, Any] | None = None
            family_id = _as_int(payload.get("family_id") or payload.get("familyId"))
            if family_id:
                family = self._find_family(family_id)
                if family is None:
                    return {"ok": False, "message": f"家庭 {family_id} 不存在"}
            if family is None:
                name = _text(payload.get("户主姓名") or payload.get("name"))
                size = _as_int(payload.get("家庭人数") or payload.get("size"))
                if not name or size <= 0:
                    return {"ok": False, "message": "请先登记户主姓名和家庭人数"}
                family = next(
                    (item for item in self._families
                     if item["户主姓名"] == name
                     and item["状态"] in (FAMILY_STATUS_WAITING, FAMILY_STATUS_READY)),
                    None,
                )
                if family is None:
                    family = self._new_family(
                        name=name,
                        size=size,
                        phone=_text(payload.get("联系电话")),
                        area=_text(payload.get("受灾区域")),
                        with_child=bool(payload.get("带幼儿")),
                        operator=_text(payload.get("operator") or payload.get("办理人")),
                    )
            if family["状态"] in (FAMILY_STATUS_LODGED, FAMILY_STATUS_PARTIAL):
                return {
                    "ok": False,
                    "message": f"{family['户主姓名']}一家已入住 {family['已入住人数']} 人，无需重复申请",
                    "family": copy.deepcopy(family),
                }

            allocations_input = payload.get("allocations") or payload.get("场所分配") or []
            if not isinstance(allocations_input, list) or not allocations_input:
                return self._waiting_result(family, "请选择候选场所和预留床位数")

            wanted: dict[int, int] = {}
            for item in allocations_input:
                if not isinstance(item, dict):
                    return self._waiting_result(family, "场所分配格式不正确")
                shelter_id = _as_int(item.get("shelter_id") or item.get("场所id"))
                beds = _as_int(item.get("床位数") or item.get("beds"))
                if shelter_id <= 0 or beds <= 0:
                    return self._waiting_result(family, "每个候选场所都要填写正数的预留床位数")
                wanted[shelter_id] = wanted.get(shelter_id, 0) + beds

            total_requested = sum(wanted.values())
            family_size = _as_int(family["家庭人数"])
            if total_requested < family_size:
                return self._waiting_result(
                    family,
                    f"整户还差 {family_size - total_requested} 张床位，家庭仍在等候",
                    shortfall=family_size - total_requested,
                )
            if total_requested > family_size:
                return self._waiting_result(
                    family,
                    f"预留床位 {total_requested} 张超过家庭人数 {family_size} 人，请按整户调整",
                )

            split = len(wanted) > 1
            consent = bool(payload.get("分住同意") or family.get("分住同意"))
            if split and not consent:
                return self._waiting_result(
                    family, "该家庭需要分住，请先登记家庭的分住同意后再次提交",
                )
            if split:
                family["分住同意"] = True
                family["分住同意时间"] = family.get("分住同意时间") or _now()

            # 先整体校验，再统一扣床：任何一处不足都不占用任何床位。
            checks: list[tuple[dict[str, Any], int]] = []
            for shelter_id, beds in wanted.items():
                shelter = self._shelter(shelter_id)
                if shelter is None:
                    return self._waiting_result(family, f"候选场所 {shelter_id} 不存在")
                status = self._shelter_status(shelter)
                if status == CLOSED_STATUS:
                    return self._waiting_result(
                        family, f"{shelter.get('场所名称')} 已关闭，不能向新到家庭发放床位",
                    )
                if status != "已启用":
                    return self._waiting_result(
                        family,
                        f"{shelter.get('场所名称')} 尚未启用，可办理名额为 0，家庭仍在等候",
                    )
                free = self._free_beds(shelter)
                if free < beds:
                    return self._waiting_result(
                        family,
                        f"{shelter.get('场所名称')} 只剩 {free} 张可办理床位，"
                        f"需要 {beds} 张；整户尚未凑齐，家庭仍在等候",
                        shortfall=beds - free,
                    )
                checks.append((shelter, beds))

            # 扣减与建单在同一把锁内完成，两位值班员同时提交时只有一单生效。
            for shelter, beds in checks:
                shelter["空闲床位数"] = self._free_beds(shelter) - beds

            candidate = {
                "id": self._next_candidate_id(),
                "候选单号": self._next_ticket_no(),
                "family_id": family["id"],
                "户主姓名": family["户主姓名"],
                "家庭人数": family_size,
                "分住": split,
                "分住同意": bool(family.get("分住同意")),
                "状态": CANDIDATE_STATUS_PENDING,
                "已核销总数": 0,
                "未到人数": family_size,
                "创建时间": _now(),
                "办理人": _text(payload.get("operator") or payload.get("办理人")) or "安置员",
                "取消时间": None,
                "备注": _text(payload.get("备注")),
                "allocations": [],
            }
            for shelter_id, beds in sorted(wanted.items()):
                shelter = self._shelter(shelter_id)
                candidate["allocations"].append({
                    "allocation_id": self._next_allocation_id(),
                    "shelter_id": shelter_id,
                    "场所名称": shelter.get("场所名称") if shelter else str(shelter_id),
                    "预留床位数": beds,
                    "已核销人数": 0,
                    "到场成员": [],
                    "状态": CANDIDATE_STATUS_PENDING,
                    "已释放床位数": 0,
                    "取消时间": None,
                })
            self._candidates.append(candidate)
            family["当前候选单号"] = candidate["候选单号"]
            family["最近申请说明"] = ""
            self._recalculate_candidate(candidate)
            self._recalculate_family(family)

            result = {
                "ok": True,
                "message": (
                    f"入住候选单 {candidate['候选单号']} 已发放："
                    + "、".join(
                        f"{allocation['场所名称']} {allocation['预留床位数']} 床"
                        for allocation in candidate["allocations"]
                    )
                    + ("（分住，已登记同意）" if split else "")
                ),
                "candidate": self._candidate_view(candidate),
                "family": copy.deepcopy(family),
            }
            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def _waiting_result(
        self,
        family: dict[str, Any],
        message: str,
        *,
        shortfall: int | None = None,
    ) -> dict[str, Any]:
        family["状态"] = FAMILY_STATUS_WAITING
        family["最近申请说明"] = message
        if shortfall is not None:
            family["最近缺口"] = shortfall
        candidates = [
            self._shelter_summary(row)
            for row in self._shelters()
            if self._shelter_summary(row)["可办理"]
        ]
        result = {
            "ok": False,
            "message": message,
            "waiting": True,
            "family": copy.deepcopy(family),
            "缺口": family.get("缺口", family["家庭人数"]),
            "本次缺口": shortfall if shortfall is not None else 0,
            "可办理场所": candidates,
        }
        return result

    def get_candidate(self, candidate_id: int) -> dict[str, Any] | None:
        with _LOCK:
            candidate = next(
                (item for item in self._candidates if item["id"] == candidate_id),
                None,
            )
            if candidate is None:
                return None
            return self._candidate_view(candidate)

    # ------------------------------------------------------------------ 入住核销
    def checkin(self, candidate_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """按候选单核销到场人数；增量登记，重复提交不会抹掉已办部分。"""
        request_key = self._request_key("checkin", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])

            candidate = next(
                (item for item in self._candidates if item["id"] == candidate_id),
                None,
            )
            if candidate is None:
                return {"ok": False, "message": f"入住候选单 {candidate_id} 不存在"}
            if candidate["状态"] == CANDIDATE_STATUS_CANCELLED:
                return {"ok": False, "message": "该候选单已取消，不能再办理入住"}

            allocation = self._resolve_allocation(candidate, payload)
            if allocation is None:
                return {
                    "ok": False,
                    "message": "该家庭为分住家庭，请指定要登记到场的候选场所",
                    "candidate": self._candidate_view(candidate),
                }
            if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
                return {"ok": False, "message": "该场所名额已取消，不能再登记到场"}
            if allocation["状态"] == CANDIDATE_STATUS_LODGED:
                return {
                    "ok": False,
                    "message": "该场所预留名额已全部办理入住，无需重复登记",
                    "candidate": self._candidate_view(candidate),
                }

            shelter = self._shelter(allocation["shelter_id"])
            if shelter is not None and self._shelter_status(shelter) == CLOSED_STATUS:
                return {"ok": False, "message": f"{allocation['场所名称']} 已关闭，无法继续办理入住"}

            existing_members = list(allocation.get("到场成员") or [])
            incoming_members = payload.get("members") or payload.get("到场成员") or []
            new_members = _normalise_members(
                incoming_members,
                existing=existing_members,
                delta=_as_int(payload.get("新增到场人数") or payload.get("delta")),
                prefix=_text(payload.get("成员称呼") or payload.get("member_label")) or "家人",
            )
            if not new_members:
                return {
                    "ok": False,
                    "message": "没有新的到场家人需要登记",
                    "candidate": self._candidate_view(candidate),
                }

            arrived_now = allocation["已核销人数"] + len(new_members)
            if arrived_now > allocation["预留床位数"]:
                return {
                    "ok": False,
                    "message": (
                        f"预留 {allocation['预留床位数']} 床，已到场 {allocation['已核销人数']} 人，"
                        f"最多还能登记 {allocation['预留床位数'] - allocation['已核销人数']} 人"
                    ),
                    "candidate": self._candidate_view(candidate),
                }

            allocation["到场成员"] = existing_members + new_members
            allocation["已核销人数"] = arrived_now
            self._recalculate_allocation(allocation)
            self._recalculate_candidate(candidate)
            lodging = self._upsert_lodging(candidate, allocation, arrived_now)
            family = self._find_family(candidate["family_id"])
            if family is not None:
                self._recalculate_family(family)

            result = {
                "ok": True,
                "message": (
                    f"{candidate['户主姓名']}一家在{allocation['场所名称']}登记到场 {arrived_now} 人"
                    + ("，候选单仍可继续为未到家人办理" if candidate["可继续办理"] else "，该候选单已办结")
                    + "；已到场记录保留在原户"
                ),
                "candidate": self._candidate_view(candidate),
                "allocation": copy.deepcopy(allocation),
                "lodging": copy.deepcopy(lodging),
                "family": copy.deepcopy(family) if family else None,
                "request_id": request_key,
            }
            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def _resolve_allocation(
        self,
        candidate: dict[str, Any],
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        allocation_id = _as_int(payload.get("allocation_id") or payload.get("allocationId"))
        shelter_id = _as_int(payload.get("shelter_id") or payload.get("场所id"))
        active = [
            item for item in candidate["allocations"]
            if item["状态"] != CANDIDATE_STATUS_CANCELLED
        ]
        if allocation_id:
            return next(
                (item for item in candidate["allocations"]
                 if item["allocation_id"] == allocation_id),
                None,
            )
        if shelter_id:
            return next(
                (item for item in active if item["shelter_id"] == shelter_id),
                None,
            )
        if len(active) == 1:
            return active[0]
        return None

    def _upsert_lodging(
        self,
        candidate: dict[str, Any],
        allocation: dict[str, Any],
        arrived_now: int,
    ) -> dict[str, Any]:
        lodging = next(
            (
                item for item in self._lodgings
                if item["family_id"] == candidate["family_id"]
                and item["shelter_id"] == allocation["shelter_id"]
                and item["状态"] == "在住"
            ),
            None,
        )
        if lodging is None:
            lodging = {
                "id": self._next_lodging_id(),
                "候选单号": candidate["候选单号"],
                "family_id": candidate["family_id"],
                "户主姓名": candidate["户主姓名"],
                "shelter_id": allocation["shelter_id"],
                "场所名称": allocation["场所名称"],
                "预留床位数": allocation["预留床位数"],
                "床位数": arrived_now,
                "到场人数": arrived_now,
                "到场成员": list(allocation.get("到场成员") or []),
                "状态": "在住",
                "入住时间": _now(),
                "备注": "已到场家人留在原户，后续家人可凭原候选单继续登记",
            }
            self._lodgings.append(lodging)
        else:
            lodging["床位数"] = arrived_now
            lodging["到场人数"] = arrived_now
            lodging["到场成员"] = list(allocation.get("到场成员") or [])
            lodging["预留床位数"] = allocation["预留床位数"]
        return lodging

    # ------------------------------------------------------------------ 取消
    def cancel_allocation(
        self,
        candidate_id: int,
        allocation_id: int,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """取消某场所的剩余预留，只释放还没到场的床位。"""
        request_key = self._request_key("cancel_allocation", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])
            candidate = next(
                (item for item in self._candidates if item["id"] == candidate_id),
                None,
            )
            if candidate is None:
                return {"ok": False, "message": f"入住候选单 {candidate_id} 不存在"}
            allocation = next(
                (item for item in candidate["allocations"]
                 if item["allocation_id"] == allocation_id),
                None,
            )
            if allocation is None:
                return {"ok": False, "message": f"候选单 {candidate_id} 没有该场所名额"}
            family_id = _as_int(payload.get("family_id") or payload.get("familyId"))
            family = self._find_family(candidate["family_id"])
            if family_id and family_id != candidate["family_id"]:
                return {"ok": False, "message": "只能由本户办理取消剩余预留"}
            if family is not None and not family_id:
                # 缺省按本户办理；候选单本身已经绑定户主。
                family_id = family["id"]

            outcome = self._cancel_allocation_locked(candidate, allocation, family)
            if request_key:
                self._requests[request_key] = copy.deepcopy(outcome)
            return outcome

    def cancel_candidate(self, candidate_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """按候选单取消所有尚未到场的预留，已入住部分保留。"""
        request_key = self._request_key("cancel_candidate", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])
            candidate = next(
                (item for item in self._candidates if item["id"] == candidate_id),
                None,
            )
            if candidate is None:
                return {"ok": False, "message": f"入住候选单 {candidate_id} 不存在"}
            family_id = _as_int(payload.get("family_id") or payload.get("familyId"))
            if family_id and family_id != candidate["family_id"]:
                return {"ok": False, "message": "只能由本户办理取消剩余预留"}
            family = self._find_family(candidate["family_id"])

            released_total = 0
            cancelled_any = False
            for allocation in candidate["allocations"]:
                if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
                    continue
                outcome = self._cancel_allocation_locked(candidate, allocation, family, remember=False)
                if outcome["ok"]:
                    cancelled_any = True
                    released_total += _as_int(outcome.get("released_beds"))
            self._recalculate_candidate(candidate)
            if family is not None:
                self._recalculate_family(family)
            result = {
                "ok": True,
                "message": (
                    f"已取消 {candidate['户主姓名']} 一家未到场的剩余预留，释放 {released_total} 张床位；"
                    f"已入住 {family['已入住人数'] if family else 0} 人仍归原家庭"
                ),
                "released_beds": released_total,
                "candidate": self._candidate_view(candidate),
                "family": copy.deepcopy(family) if family else None,
                "cancelled": cancelled_any,
            }
            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def _cancel_allocation_locked(
        self,
        candidate: dict[str, Any],
        allocation: dict[str, Any],
        family: dict[str, Any] | None,
        *,
        remember: bool = True,
    ) -> dict[str, Any]:
        if allocation["状态"] == CANDIDATE_STATUS_CANCELLED:
            return {"ok": True, "message": "该名额此前已取消", "released_beds": 0,
                    "candidate": self._candidate_view(candidate)}
        arrived = _as_int(allocation["已核销人数"])
        released = max(0, allocation["预留床位数"] - arrived)
        allocation["已释放床位数"] += released
        allocation["已核销人数"] = arrived
        allocation["状态"] = CANDIDATE_STATUS_CANCELLED
        allocation["取消时间"] = _now()

        shelter = self._shelter(allocation["shelter_id"])
        if shelter is not None and released:
            shelter["空闲床位数"] = self._free_beds(shelter) + released

        lodging = next(
            (
                item for item in self._lodgings
                if item["family_id"] == candidate["family_id"]
                and item["shelter_id"] == allocation["shelter_id"]
                and item["状态"] == "在住"
            ),
            None,
        )
        if lodging is not None:
            # 已到场的家人不退床，床位继续归原家庭。
            lodging["床位数"] = arrived
            lodging["到场人数"] = arrived
            lodging["预留床位数"] = arrived

        self._recalculate_candidate(candidate)
        if family is not None:
            self._recalculate_family(family)
        result = {
            "ok": True,
            "message": (
                f"已取消{allocation['场所名称']}未到场的 {released} 张预留床位，"
                f"已入住 {arrived} 人仍归原家庭"
            ),
            "released_beds": released,
            "allocation": copy.deepcopy(allocation),
            "candidate": self._candidate_view(candidate),
            "lodging": copy.deepcopy(lodging) if lodging else None,
            "family": copy.deepcopy(family) if family else None,
        }
        return result

    # ------------------------------------------------------------------ 临时接待
    def create_reception(self, payload: dict[str, Any]) -> dict[str, Any]:
        """为还没有整户床位的家庭办理临时等候接待；不占住宿床位。"""
        request_key = self._request_key("reception", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])

            family_id = _as_int(payload.get("family_id") or payload.get("familyId"))
            family = self._find_family(family_id) if family_id else None
            if family is None:
                name = _text(payload.get("户主姓名") or payload.get("name"))
                size = _as_int(payload.get("家庭人数") or payload.get("size"))
                if not name or size <= 0:
                    return {"ok": False, "message": "请指定需要临时接待的家庭"}
                family = self._new_family(
                    name=name,
                    size=size,
                    with_child=bool(payload.get("带幼儿")),
                    operator=_text(payload.get("operator") or payload.get("办理人")),
                )

            covered = family["已入住人数"] + family["已预留床位数"]
            if covered >= family["家庭人数"]:
                return {
                    "ok": False,
                    "message": "该家庭已有整户候选床位，无需临时等候接待",
                    "family": copy.deepcopy(family),
                }

            shelter_id = _as_int(payload.get("shelter_id") or payload.get("场所id"))
            shelter = self._shelter(shelter_id) if shelter_id else None
            if shelter is None:
                return {"ok": False, "message": "请选择提供临时接待的场所"}
            if self._shelter_status(shelter) == CLOSED_STATUS:
                return {"ok": False, "message": f"{shelter.get('场所名称')} 已关闭，不能办理临时接待"}

            reception = {
                "id": self._next_reception_id(),
                "接待单号": self._next_reception_no(),
                "family_id": family["id"],
                "户主姓名": family["户主姓名"],
                "家庭人数": family["家庭人数"],
                "带幼儿": bool(payload.get("带幼儿") or family.get("带幼儿")),
                "shelter_id": shelter_id,
                "场所名称": shelter.get("场所名称"),
                "状态": "接待中",
                "毯子发放数量": 0,
                "热食发放份数": 0,
                "发放记录": [],
                "创建时间": _now(),
                "办理人": _text(payload.get("operator") or payload.get("办理人")) or "值班员",
                "备注": _text(payload.get("备注")) or "家庭仍在候补，临时接待不占住宿床位",
            }
            self._receptions.append(reception)
            family["临时接待单号"] = reception["接待单号"]
            family["带幼儿"] = reception["带幼儿"]
            family["状态"] = FAMILY_STATUS_WAITING
            self._recalculate_family(family)
            family["状态"] = FAMILY_STATUS_WAITING

            result = {
                "ok": True,
                "message": f"临时等候接待单 {reception['接待单号']} 已办理，家庭仍在候补且不占住宿床位",
                "reception": copy.deepcopy(reception),
                "family": copy.deepcopy(family),
            }
            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def issue_reception(self, reception_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """凭接待单发放毯子和热食，可分批发放；家庭仍留在候补。"""
        request_key = self._request_key("issue", payload)
        with _LOCK:
            if request_key and request_key in self._requests:
                return copy.deepcopy(self._requests[request_key])
            reception = next(
                (item for item in self._receptions if item["id"] == reception_id),
                None,
            )
            if reception is None:
                return {"ok": False, "message": f"接待单 {reception_id} 不存在"}

            blankets = max(0, _as_int(payload.get("毯子数量") or payload.get("blankets")))
            meals = max(0, _as_int(payload.get("热食份数") or payload.get("meals")))
            if blankets == 0 and meals == 0:
                return {"ok": False, "message": "请填写本次发放的毯子数量或热食份数"}

            reception["毯子发放数量"] += blankets
            reception["热食发放份数"] += meals
            reception["状态"] = "物资已发放"
            reception["发放记录"].append({
                "时间": _now(),
                "毯子数量": blankets,
                "热食份数": meals,
                "发放人": _text(payload.get("operator") or payload.get("办理人")) or "值班员",
            })

            family = self._find_family(reception["family_id"])
            if family is not None:
                # 临时接待只发物资，家庭仍在候补且不占床。
                self._recalculate_family(family)
                if family["状态"] != FAMILY_STATUS_WAITING and family["已预留床位数"] == 0 and family["已入住人数"] == 0:
                    family["状态"] = FAMILY_STATUS_WAITING

            result = {
                "ok": True,
                "message": (
                    f"接待单 {reception['接待单号']} 已发放毯子 {blankets} 条、热食 {meals} 份；"
                    "家庭仍在候补，不占住宿床位"
                ),
                "reception": copy.deepcopy(reception),
                "family": copy.deepcopy(family) if family else None,
            }
            if request_key:
                self._requests[request_key] = copy.deepcopy(result)
            return result

    def list_receptions(self) -> list[dict[str, Any]]:
        with _LOCK:
            return [copy.deepcopy(item) for item in self._receptions]

    def _request_key(self, kind: str, payload: dict[str, Any]) -> str:
        raw = payload.get("request_id") or payload.get("idempotency_key")
        if not raw:
            return ""
        return f"{kind}:{_text(raw)}"


def _normalise_members(
    incoming: Any,
    *,
    existing: list[str],
    delta: int,
    prefix: str = "家人",
) -> list[str]:
    """把本次登记的到场家人整理成新增成员：同名成员不重复计数。"""
    new_members: list[str] = []
    if isinstance(incoming, list):
        for index, raw in enumerate(incoming, start=1):
            name = _text(raw) if not isinstance(raw, dict) else _text(
                raw.get("姓名") or raw.get("name")
            )
            if not name:
                name = f"{prefix}{len(existing) + len(new_members) + 1}"
            if name in existing or name in new_members:
                continue
            new_members.append(name)
    if delta > 0:
        for _ in range(delta):
            new_members.append(f"{prefix}{len(existing) + len(new_members) + 1}")
    return new_members


family_checkin = FamilyCheckinService()
