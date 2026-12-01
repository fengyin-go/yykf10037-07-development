import { request } from './client'

export type ShelterBoardRow = {
  id: number
  场所名称: string
  场所类型: string
  所在区域: string
  场所状态: string
  空闲床位数: number
  已预留床位数: number
  已入住床位数: number
  已安置人数: number
  可办理名额: number
  可办理: boolean
}

export type FamilyRow = {
  id: number
  户主姓名: string
  家庭人数: number
  联系电话: string
  受灾区域: string
  带幼儿: boolean
  状态: string
  分住同意: boolean
  已预留床位数: number
  已入住人数: number
  缺口: number
  当前候选单号: string | null
  最近申请说明: string
  临时接待单号?: string
}

export type AllocationRow = {
  allocation_id: number
  shelter_id: number
  场所名称: string
  预留床位数: number
  已核销人数: number
  到场成员: string[]
  状态: string
  已释放床位数: number
}

export type CandidateRow = {
  id: number
  候选单号: string
  family_id: number
  户主姓名: string
  家庭人数: number
  分住: boolean
  分住同意: boolean
  状态: string
  已核销总数: number
  未到人数: number
  可继续办理: boolean
  allocations: AllocationRow[]
  family: FamilyRow | null
}

export type LodgingRow = {
  id: number
  候选单号: string
  family_id: number
  户主姓名: string
  shelter_id: number
  场所名称: string
  预留床位数: number
  床位数: number
  到场人数: number
  到场成员: string[]
  状态: string
}

export type ReceptionRow = {
  id: number
  接待单号: string
  family_id: number
  户主姓名: string
  家庭人数: number
  带幼儿: boolean
  场所名称: string
  状态: string
  毯子发放数量: number
  热食发放份数: number
}

export type BoardResult = {
  shelters: ShelterBoardRow[]
  候选场所: ShelterBoardRow[]
  families: FamilyRow[]
  candidates: CandidateRow[]
  lodgings: LodgingRow[]
  receptions: ReceptionRow[]
  metrics: {
    可办理场所: number
    可办理名额: number
    待入住候选单: number
    候补家庭: number
    已安置人数: number
    已预留未到场床位: number
    临时接待: number
  }
  说明: string
}

export type CandidateResult = {
  ok: boolean
  message: string
  waiting?: boolean
  candidate?: CandidateRow
  family?: FamilyRow
  本次缺口?: number
}

export type CheckinResult = CandidateResult & { candidate?: CandidateRow; lodging?: LodgingRow }

export type ReceptionResult = {
  ok: boolean
  message: string
  reception?: ReceptionRow
  family?: FamilyRow
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload?.detail ?? '家庭入住操作失败')
  return payload as T
}

export async function loadFamilyBoard(): Promise<BoardResult> {
  return await getJson<BoardResult>('/api/family-checkin/board')
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error('家庭入住看板读取失败')
  return (await response.json()) as T
}

export function loadCandidate(candidateId: number) {
  return getJson<CandidateRow & { ok?: boolean; message?: string }>(
    `/api/family-checkin/candidates/${candidateId}`,
  )
}

export function registerFamily(values: Record<string, unknown>) {
  return postJson<CandidateResult>('/api/family-checkin/families', values)
}

export function registerConsent(familyId: number, consent = true) {
  return postJson<CandidateResult>(`/api/family-checkin/families/${familyId}/consent`, {
    分住同意: consent,
  })
}

export function reserveBeds(values: Record<string, unknown>) {
  return postJson<CandidateResult>('/api/family-checkin/candidates', values)
}

export function checkin(candidateId: number, values: Record<string, unknown>) {
  return postJson<CheckinResult>(`/api/family-checkin/candidates/${candidateId}/checkin`, values)
}

export function cancelCandidate(candidateId: number, values: Record<string, unknown> = {}) {
  return postJson<CandidateResult & { released_beds?: number }>(
    `/api/family-checkin/candidates/${candidateId}/cancel`,
    values,
  )
}

export function createReception(values: Record<string, unknown>) {
  return postJson<ReceptionResult>('/api/family-checkin/receptions', values)
}

export function issueReception(receptionId: number, values: Record<string, unknown>) {
  return postJson<ReceptionResult>(`/api/family-checkin/receptions/${receptionId}/issue`, values)
}
