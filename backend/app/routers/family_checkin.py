"""家庭入住路由：看板、候补登记、分住同意、候选单、核销、取消和临时接待。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from app.services.family_checkin import family_checkin

router = APIRouter(prefix="/api/family-checkin", tags=["家庭入住"])


@router.get("/board")
def read_board() -> dict[str, Any]:
    """家庭入住看板：候选场所、可办理名额、候选单、候补家庭和临时接待。"""
    return family_checkin.get_board()


@router.post("/families")
def register_family(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """登记等待家庭。"""
    return family_checkin.register_family(payload)


@router.post("/families/{family_id}/consent")
def register_consent(
    family_id: int,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """登记家庭分住同意，分住候选单必须先有同意。"""
    return family_checkin.register_consent(family_id, payload)


@router.post("/candidates")
def create_candidate(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """提交整户床位申请并生成入住候选单。"""
    return family_checkin.reserve(payload)


@router.get("/candidates/{candidate_id}")
def read_candidate(candidate_id: int) -> dict[str, Any]:
    """读取入住候选单，供接班人或中断恢复时按原单继续办理。"""
    candidate = family_checkin.get_candidate(candidate_id)
    return candidate or {"ok": False, "message": f"入住候选单 {candidate_id} 不存在"}


@router.post("/candidates/{candidate_id}/checkin")
def checkin(
    candidate_id: int,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """按候选单核销到场人数，增量登记，不抹掉已办部分。"""
    return family_checkin.checkin(candidate_id, payload)


@router.post("/candidates/{candidate_id}/cancel")
def cancel_candidate(
    candidate_id: int,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """取消候选单剩余预留；带 allocation_id 时只取消该场所名额。"""
    allocation_id = payload.get("allocation_id") or payload.get("allocationId")
    if allocation_id:
        return family_checkin.cancel_allocation(candidate_id, int(allocation_id), payload)
    return family_checkin.cancel_candidate(candidate_id, payload)


@router.get("/receptions")
def list_receptions() -> dict[str, Any]:
    """临时等候接待单列表。"""
    return {"items": family_checkin.list_receptions()}


@router.post("/receptions")
def create_reception(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """办理临时等候接待，家庭仍在候补且不占住宿床位。"""
    return family_checkin.create_reception(payload)


@router.post("/receptions/{reception_id}/issue")
def issue_reception(
    reception_id: int,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """凭接待单发放毯子和热食。"""
    return family_checkin.issue_reception(reception_id, payload)
