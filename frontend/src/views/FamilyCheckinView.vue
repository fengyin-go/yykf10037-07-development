<template>
  <section class="page family-checkin" data-testid="family-checkin">
    <header class="page-head">
      <div>
        <h2>家庭入住</h2>
        <p class="page-desc">
          安置员按家庭人数预留床位并生成入住候选单；灾民安置据候选单核销到场人数，
          候补家庭与已安置人数分开统计。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-board" type="button" @click="reload">刷新看板</button>
        <button class="btn primary" data-testid="open-register" type="button" @click="openRegister">
          登记候补家庭
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="board-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text" data-testid="board-notice">{{ notice }}</p>

    <div class="stat-row">
      <article v-for="item in statCards" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value" :data-testid="`metric-${item.key}`">{{ item.value }}</strong>
      </article>
    </div>
    <p class="status-legend">{{ board?.说明 }}</p>

    <!-- 候选场所与可办理名额 -->
    <section class="board-section">
      <h3>候选场所与可办理名额</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>场所名称</th>
            <th>所在区域</th>
            <th>场所状态</th>
            <th>可办理名额</th>
            <th>已预留</th>
            <th>已入住</th>
            <th>现场办理</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="shelter in board?.shelters ?? []"
            :key="shelter.id"
            :data-testid="`shelter-${shelter.id}`"
            :data-quota="shelter.可办理名额"
            :data-open="String(shelter.可办理)"
          >
            <td>{{ shelter.场所名称 }}</td>
            <td>{{ shelter.所在区域 }}</td>
            <td>{{ shelter.场所状态 }}</td>
            <td data-testid="quota-cell">{{ shelter.可办理名额 }}</td>
            <td>{{ shelter.已预留床位数 }}</td>
            <td>{{ shelter.已入住床位数 }}</td>
            <td>
              <button
                v-if="shelter.可办理"
                class="link"
                type="button"
                :data-testid="`use-quota-${shelter.id}`"
                @click="openReserveFromQuota(shelter)"
              >
                从该名额办理入住
              </button>
              <span v-else class="muted-text">{{ shelter.场所状态 === '已关闭' ? '已关闭，不发放床位' : '暂无可办理名额' }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 候补家庭 -->
    <section class="board-section">
      <h3>候补家庭</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>户主</th>
            <th>家庭人数</th>
            <th>状态</th>
            <th>已预留</th>
            <th>已入住</th>
            <th>缺口</th>
            <th>当前候选单</th>
            <th>说明</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="family in board?.families ?? []"
            :key="family.id"
            :data-testid="`family-${family.id}`"
            :data-status="family.状态"
            :data-lodged="family.已入住人数"
            :data-reserved="family.已预留床位数"
          >
            <td>{{ family.户主姓名 }}</td>
            <td>{{ family.家庭人数 }}</td>
            <td>{{ family.状态 }}</td>
            <td>{{ family.已预留床位数 }}</td>
            <td>{{ family.已入住人数 }}</td>
            <td>{{ family.缺口 }}</td>
            <td>{{ family.当前候选单号 ?? '—' }}</td>
            <td class="cell-note">{{ family.最近申请说明 || '—' }}</td>
            <td class="row-actions">
              <button
                v-if="!family.分住同意 && family.状态 === '候补中'"
                class="link"
                type="button"
                :data-testid="`consent-${family.id}`"
                @click="submitConsent(family)"
              >
                登记分住同意
              </button>
              <button
                v-if="family.状态 === '候补中'"
                class="link"
                type="button"
                :data-testid="`reserve-${family.id}`"
                @click="openReserve(family)"
              >
                预留床位
              </button>
              <button
                v-if="family.状态 === '候补中' && family.已预留床位数 === 0"
                class="link"
                type="button"
                :data-testid="`reception-${family.id}`"
                @click="openReception(family)"
              >
                临时等候接待
              </button>
            </td>
          </tr>
          <tr v-if="!(board?.families ?? []).length">
            <td colspan="9" class="empty-state">暂无候补家庭</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 入住候选单 -->
    <section class="board-section">
      <h3>入住候选单</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>候选单号</th>
            <th>户主</th>
            <th>家庭人数</th>
            <th>状态</th>
            <th>场所预留</th>
            <th>已核销</th>
            <th>未到</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="candidate in board?.candidates ?? []"
            :key="candidate.id"
            :data-testid="`candidate-${candidate.id}`"
            :data-status="candidate.状态"
          >
            <td>{{ candidate.候选单号 }}</td>
            <td>{{ candidate.户主姓名 }}</td>
            <td>{{ candidate.家庭人数 }}{{ candidate.分住 ? '（分住）' : '' }}</td>
            <td>{{ candidate.状态 }}</td>
            <td>
              <div v-for="allocation in candidate.allocations" :key="allocation.allocation_id">
                {{ allocation.场所名称 }}：{{ allocation.已核销人数 }}/{{ allocation.预留床位数 }} 人
                <span v-if="allocation.状态 === '已取消'" class="muted-text">（剩余预留已取消）</span>
              </div>
            </td>
            <td>{{ candidate.已核销总数 }}</td>
            <td>{{ candidate.未到人数 }}</td>
            <td class="row-actions">
              <button
                v-if="candidate.可继续办理"
                class="link"
                type="button"
                :data-testid="`continue-${candidate.id}`"
                @click="openCheckin(candidate)"
              >
                继续办理入住
              </button>
              <button
                v-if="candidate.可继续办理"
                class="link"
                type="button"
                :data-testid="`cancel-${candidate.id}`"
                @click="cancelRemaining(candidate)"
              >
                取消剩余预留
              </button>
            </td>
          </tr>
          <tr v-if="!(board?.candidates ?? []).length">
            <td colspan="8" class="empty-state">暂无待入住候选单</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 已入住 -->
    <section class="board-section">
      <h3>已到场入住</h3>
      <table class="data-table">
        <thead>
          <tr><th>户主</th><th>场所</th><th>床位数</th><th>到场人数</th><th>到场家人</th><th>原候选单</th></tr>
        </thead>
        <tbody>
          <tr
            v-for="lodging in board?.lodgings ?? []"
            :key="lodging.id"
            :data-testid="`lodging-${lodging.id}`"
            :data-family="lodging.户主姓名"
            :data-beds="lodging.床位数"
          >
            <td>{{ lodging.户主姓名 }}</td>
            <td>{{ lodging.场所名称 }}</td>
            <td>{{ lodging.床位数 }}</td>
            <td>{{ lodging.到场人数 }}</td>
            <td>{{ lodging.到场成员.join('、') }}</td>
            <td>{{ lodging.候选单号 }}</td>
          </tr>
          <tr v-if="!(board?.lodgings ?? []).length">
            <td colspan="6" class="empty-state">暂无已到场入住</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 临时接待 -->
    <section class="board-section">
      <h3>临时等候接待</h3>
      <p class="status-legend">临时接待只发毯子和热食，家庭仍在候补序列，不占住宿床位。</p>
      <table class="data-table">
        <thead>
          <tr><th>接待单号</th><th>户主</th><th>场所</th><th>状态</th><th>毯子</th><th>热食</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="reception in board?.receptions ?? []" :key="reception.id" :data-testid="`reception-row-${reception.id}`">
            <td>{{ reception.接待单号 }}</td>
            <td>{{ reception.户主姓名 }}</td>
            <td>{{ reception.场所名称 }}</td>
            <td>{{ reception.状态 }}</td>
            <td>{{ reception.毯子发放数量 }}</td>
            <td>{{ reception.热食发放份数 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`issue-${reception.id}`" @click="openIssue(reception)">
                发放毯子/热食
              </button>
            </td>
          </tr>
          <tr v-if="!(board?.receptions ?? []).length">
            <td colspan="7" class="empty-state">暂无临时接待</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 登记候补家庭 -->
    <div v-if="activeModal === 'register'" class="modal-backdrop" data-testid="register-modal">
      <form class="modal" @submit.prevent="submitRegister">
        <h3>登记候补家庭</h3>
        <label class="create-field">
          <span>户主姓名</span>
          <input v-model="registerForm.户主姓名" data-testid="register-name" required />
        </label>
        <label class="create-field">
          <span>家庭人数</span>
          <input v-model.number="registerForm.家庭人数" data-testid="register-size" type="number" min="1" required />
        </label>
        <label class="create-field">
          <span>受灾区域</span>
          <input v-model="registerForm.受灾区域" data-testid="register-area" />
        </label>
        <label class="create-field checkbox-field">
          <input v-model="registerForm.带幼儿" data-testid="register-child" type="checkbox" />
          <span>家中有幼儿</span>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeModal = null">取消</button>
          <button class="btn primary" data-testid="submit-register" type="submit">确认登记</button>
        </div>
      </form>
    </div>

    <!-- 按名额预留床位 -->
    <div v-if="activeModal === 'reserve'" class="modal-backdrop" data-testid="reserve-modal">
      <form class="modal" @submit.prevent="submitReserve">
        <h3>按家庭人数预留床位</h3>
        <p class="status-legend">
          候选单只有在整户可用床位达到家庭人数时才发放；分住需先登记家庭同意。
        </p>
        <label class="create-field">
          <span>家庭</span>
          <select v-model.number="reserveForm.familyId" data-testid="reserve-family" required>
            <option :value="0" disabled>请选择候补家庭</option>
            <option v-for="family in waitingFamilies" :key="family.id" :value="family.id">
              {{ family.户主姓名 }}（{{ family.家庭人数 }} 人，缺口 {{ family.缺口 }}）
            </option>
          </select>
        </label>
        <div v-for="(line, index) in reserveForm.allocations" :key="index" class="allocation-line">
          <label class="create-field">
            <span>候选场所 {{ index + 1 }}</span>
            <select v-model.number="line.shelterId" :data-testid="`reserve-shelter-${index}`">
              <option :value="0" disabled>请选择场所</option>
              <option v-for="shelter in availableShelters" :key="shelter.id" :value="shelter.id">
                {{ shelter.场所名称 }}（可办理 {{ shelter.可办理名额 }} 床）
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>预留床位</span>
            <input
              v-model.number="line.beds"
              :data-testid="`reserve-beds-${index}`"
              type="number"
              min="1"
            />
          </label>
        </div>
        <div class="page-actions">
          <button class="btn ghost" type="button" data-testid="add-allocation" @click="addAllocation">
            增加分住场所
          </button>
          <span class="muted-text">合计 {{ requestedBeds }} 床</span>
        </div>
        <label v-if="reserveForm.allocations.length > 1" class="create-field checkbox-field">
          <input v-model="reserveForm.consent" data-testid="reserve-consent" type="checkbox" />
          <span>已取得家庭分住同意</span>
        </label>
        <p v-if="modalError" class="error-text" data-testid="reserve-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeModal = null">取消</button>
          <button class="btn primary" data-testid="submit-reserve" type="submit">提交申请</button>
        </div>
      </form>
    </div>

    <!-- 核销到场 -->
    <div v-if="activeModal === 'checkin' && checkinCandidate" class="modal-backdrop" data-testid="checkin-modal">
      <form class="modal" @submit.prevent="submitCheckin">
        <h3>核销到场 · {{ checkinCandidate.候选单号 }}</h3>
        <p class="status-legend">
          {{ checkinCandidate.户主姓名 }}一家 {{ checkinCandidate.家庭人数 }} 人，已核销
          {{ checkinCandidate.已核销总数 }} 人。可分段登记，不会抹掉已办部分。
        </p>
        <label class="create-field">
          <span>候选场所</span>
          <select v-model.number="checkinForm.allocationId" data-testid="checkin-allocation" required>
            <option v-for="allocation in checkinAllocations" :key="allocation.allocation_id" :value="allocation.allocation_id">
              {{ allocation.场所名称 }}（已核销 {{ allocation.已核销人数 }}/{{ allocation.预留床位数 }}）
            </option>
          </select>
        </label>
        <label class="create-field">
          <span>本次到场人数</span>
          <input v-model.number="checkinForm.count" data-testid="checkin-count" type="number" min="1" required />
        </label>
        <label class="create-field">
          <span>成员称呼（可选，逗号分隔）</span>
          <input v-model="checkinForm.members" data-testid="checkin-members" placeholder="例如 王芳,王大宝" />
        </label>
        <p v-if="modalError" class="error-text" data-testid="checkin-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeModal = null">稍后继续</button>
          <button class="btn primary" data-testid="submit-checkin" type="submit">确认到场</button>
        </div>
      </form>
    </div>

    <!-- 临时接待 -->
    <div v-if="activeModal === 'reception'" class="modal-backdrop" data-testid="reception-modal">
      <form class="modal" @submit.prevent="submitReception">
        <h3>临时等候接待</h3>
        <p class="status-legend">家庭仍无整户床位，临时接待不占住宿床位，仍在候补序列。</p>
        <label class="create-field">
          <span>家庭</span>
          <input :value="`${receptionForm.户主姓名}（${receptionForm.家庭人数} 人）`" readonly />
        </label>
        <label class="create-field">
          <span>接待场所</span>
          <select v-model.number="receptionForm.shelterId" data-testid="reception-shelter" required>
            <option :value="0" disabled>请选择场所</option>
            <option v-for="shelter in board?.shelters ?? []" :key="shelter.id" :value="shelter.id">
              {{ shelter.场所名称 }}（{{ shelter.场所状态 }}）
            </option>
          </select>
        </label>
        <p v-if="modalError" class="error-text" data-testid="reception-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeModal = null">取消</button>
          <button class="btn primary" data-testid="submit-reception" type="submit">办理接待</button>
        </div>
      </form>
    </div>

    <!-- 发放物资 -->
    <div v-if="activeModal === 'issue' && issueReceptionRow" class="modal-backdrop" data-testid="issue-modal">
      <form class="modal" @submit.prevent="submitIssue">
        <h3>凭接待单发放 · {{ issueReceptionRow.接待单号 }}</h3>
        <label class="create-field">
          <span>毯子数量</span>
          <input v-model.number="issueForm.blankets" data-testid="issue-blankets" type="number" min="0" />
        </label>
        <label class="create-field">
          <span>热食份数</span>
          <input v-model.number="issueForm.meals" data-testid="issue-meals" type="number" min="0" />
        </label>
        <p v-if="modalError" class="error-text" data-testid="issue-error">{{ modalError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="activeModal = null">取消</button>
          <button class="btn primary" data-testid="submit-issue" type="submit">确认发放</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  cancelCandidate,
  checkin,
  createReception,
  issueReception,
  loadFamilyBoard,
  registerConsent,
  registerFamily,
  reserveBeds,
} from '@/api/family-checkin'
import type {
  AllocationRow,
  BoardResult,
  CandidateRow,
  FamilyRow,
  ReceptionRow,
  ShelterBoardRow,
} from '@/api/family-checkin'

type ModalKind = 'register' | 'reserve' | 'checkin' | 'reception' | 'issue' | null

const board = ref<BoardResult | null>(null)
const errorMessage = ref('')
const notice = ref('')
const activeModal = ref<ModalKind>(null)
const modalError = ref('')

const registerForm = ref({ 户主姓名: '', 家庭人数: 1, 受灾区域: '', 带幼儿: false })
const reserveForm = ref({
  familyId: 0,
  allocations: [{ shelterId: 0, beds: 1 }] as Array<{ shelterId: number; beds: number }>,
  consent: false,
})
const checkinCandidate = ref<CandidateRow | null>(null)
const checkinForm = ref({ allocationId: 0, count: 1, members: '' })
const receptionForm = ref({ familyId: 0, 户主姓名: '', 家庭人数: 0, shelterId: 0 })
const issueReceptionRow = ref<ReceptionRow | null>(null)
const issueForm = ref({ blankets: 0, meals: 0 })

const statCards = computed(() => [
  { key: 'shelters', label: '可办理场所', value: board.value?.metrics.可办理场所 ?? 0 },
  { key: 'quota', label: '可办理名额', value: board.value?.metrics.可办理名额 ?? 0 },
  { key: 'pending-tickets', label: '待入住候选单', value: board.value?.metrics.待入住候选单 ?? 0 },
  { key: 'waiting', label: '候补家庭', value: board.value?.metrics.候补家庭 ?? 0 },
  { key: 'admitted', label: '已安置人数', value: board.value?.metrics.已安置人数 ?? 0 },
  { key: 'reserved', label: '已预留未到场床位', value: board.value?.metrics.已预留未到场床位 ?? 0 },
])

const waitingFamilies = computed(() =>
  (board.value?.families ?? []).filter((family) => family.状态 === '候补中'),
)
const availableShelters = computed(() =>
  (board.value?.shelters ?? []).filter((shelter) => shelter.可办理),
)
const requestedBeds = computed(() =>
  reserveForm.value.allocations.reduce((sum, line) => sum + (Number(line.beds) || 0), 0),
)
const checkinAllocations = computed(() =>
  (checkinCandidate.value?.allocations ?? []).filter(
    (allocation) => allocation.状态 !== '已取消' && allocation.已核销人数 < allocation.预留床位数,
  ),
)

async function reload() {
  errorMessage.value = ''
  try {
    board.value = await loadFamilyBoard()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '家庭入住看板读取失败'
  }
}

function showNotice(message: string) {
  notice.value = message
  window.setTimeout(() => { notice.value = '' }, 4000)
}

function openRegister() {
  registerForm.value = { 户主姓名: '', 家庭人数: 1, 受灾区域: '', 带幼儿: false }
  modalError.value = ''
  activeModal.value = 'register'
}

async function submitRegister() {
  modalError.value = ''
  try {
    const result = await registerFamily({ ...registerForm.value })
    if (!result.ok) throw new Error(result.message)
    activeModal.value = null
    showNotice(result.message)
    await reload()
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '登记失败'
  }
}

function openReserveFromQuota(shelter: ShelterBoardRow) {
  reserveForm.value = {
    familyId: 0,
    allocations: [{ shelterId: shelter.id, beds: shelter.可办理名额 }],
    consent: false,
  }
  modalError.value = ''
  activeModal.value = 'reserve'
}

function openReserve(family: FamilyRow) {
  reserveForm.value = {
    familyId: family.id,
    allocations: [{ shelterId: 0, beds: Math.max(1, family.缺口) }],
    consent: family.分住同意,
  }
  modalError.value = ''
  activeModal.value = 'reserve'
}

function addAllocation() {
  reserveForm.value.allocations.push({ shelterId: 0, beds: 1 })
}

async function submitReserve() {
  modalError.value = ''
  try {
    const result = await reserveBeds({
      family_id: reserveForm.value.familyId,
      allocations: reserveForm.value.allocations.map((line) => ({
        shelter_id: line.shelterId,
        床位数: line.beds,
      })),
      分住同意: reserveForm.value.consent,
    })
    if (!result.ok) {
      // 家庭仍在等候时也刷新看板，让现场看到最新名额。
      await reload()
      throw new Error(result.message)
    }
    activeModal.value = null
    showNotice(result.message)
    await reload()
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '预留床位失败'
  }
}

async function submitConsent(family: FamilyRow) {
  modalError.value = ''
  try {
    const result = await registerConsent(family.id)
    if (!result.ok) throw new Error(result.message)
    showNotice(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记分住同意失败'
  }
}

function openCheckin(candidate: CandidateRow) {
  checkinCandidate.value = candidate
  const active = candidate.allocations.filter(
    (allocation) => allocation.状态 !== '已取消' && allocation.已核销人数 < allocation.预留床位数,
  )
  checkinForm.value = {
    allocationId: active[0]?.allocation_id ?? 0,
    count: 1,
    members: '',
  }
  modalError.value = ''
  activeModal.value = 'checkin'
}

async function submitCheckin() {
  if (!checkinCandidate.value) return
  modalError.value = ''
  const members = checkinForm.value.members
    .split(/[,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean)
  try {
    const result = await checkin(checkinCandidate.value.id, {
      allocation_id: checkinForm.value.allocationId,
      delta: checkinForm.value.count,
      members,
    })
    if (!result.ok) {
      await reload()
      throw new Error(result.message)
    }
    activeModal.value = null
    showNotice(result.message)
    await reload()
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '核销到场失败'
  }
}

async function cancelRemaining(candidate: CandidateRow) {
  modalError.value = ''
  try {
    const result = await cancelCandidate(candidate.id, { family_id: candidate.family_id })
    if (!result.ok) throw new Error(result.message)
    showNotice(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '取消失败'
  }
}

function openReception(family: FamilyRow) {
  receptionForm.value = {
    familyId: family.id,
    户主姓名: family.户主姓名,
    家庭人数: family.家庭人数,
    shelterId: (board.value?.shelters ?? []).find((shelter) => shelter.可办理)?.id ?? 0,
  }
  modalError.value = ''
  activeModal.value = 'reception'
}

async function submitReception() {
  modalError.value = ''
  try {
    const result = await createReception({
      family_id: receptionForm.value.familyId,
      shelter_id: receptionForm.value.shelterId,
    })
    if (!result.ok) throw new Error(result.message)
    activeModal.value = null
    showNotice(result.message)
    await reload()
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '办理临时接待失败'
  }
}

function openIssue(reception: ReceptionRow) {
  issueReceptionRow.value = reception
  issueForm.value = { blankets: reception.家庭人数, meals: reception.家庭人数 }
  modalError.value = ''
  activeModal.value = 'issue'
}

async function submitIssue() {
  if (!issueReceptionRow.value) return
  modalError.value = ''
  try {
    const result = await issueReception(issueReceptionRow.value.id, {
      毯子数量: issueForm.value.blankets,
      热食份数: issueForm.value.meals,
    })
    if (!result.ok) throw new Error(result.message)
    activeModal.value = null
    showNotice(result.message)
    await reload()
  } catch (error) {
    modalError.value = error instanceof Error ? error.message : '物资发放失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.board-section { margin: 18px 0; }
.board-section h3 { margin: 0 0 8px; font-size: 15px; }
.notice-text { color: #0f6b3d; font-size: 13px; }
.muted-text { color: var(--muted); font-size: 12px; }
.cell-note { max-width: 260px; font-size: 12px; color: var(--muted); }
.allocation-line { display: flex; gap: 12px; }
.allocation-line .create-field { flex: 1; }
.checkbox-field { display: flex; align-items: center; gap: 8px; }
.checkbox-field span { margin: 0; }
.create-field select {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px;
}
</style>
