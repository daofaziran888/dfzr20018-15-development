<template>
  <section class="page patrol-page" data-testid="patrol-view">
    <header class="page-head">
      <div>
        <h2>巡田验收汇单</h2>
        <p class="page-desc">
          按观测日期与巡田轮次整组批量确认成熟核对：逐地块出具回执，回执重试幂等不重复出单；
          样片归属争议挂账不阻塞无争议观测；采收人员只为本轮已通过核对且在批准范围内的地块办理开工与采收。
        </p>
      </div>
      <div class="page-actions">
        <label class="operator-box">
          <span>核对人</span>
          <input v-model="operator" data-testid="patrol-operator" placeholder="如：核验员-刘芳" />
        </label>
        <button class="btn" data-testid="patrol-refresh" type="button" @click="reloadAll">刷新数据</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">验收汇单</span><strong class="stat-value">{{ overview['汇单总数'] ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">已回执地块</span><strong class="stat-value">{{ overview['已回执地块'] ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">争议更正中</span><strong class="stat-value warn">{{ overview['争议更正中'] ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">凭据占用中</span><strong class="stat-value">{{ overview['凭据占用中'] ?? '—' }}</strong></article>
      <article class="stat-card"><span class="stat-label">已开工</span><strong class="stat-value ok">{{ overview['已开工'] ?? '—' }}</strong></article>
    </div>

    <div class="panel">
      <div class="panel-title">验收汇单（同一轮巡田一张汇单）</div>
      <div class="sheet-tabs">
        <button
          v-for="s in sheets"
          :key="String(s.id)"
          type="button"
          class="sheet-tab"
          :class="{ active: s['汇单编号'] === selectedRef }"
          :data-testid="`sheet-tab-${s['汇单编号']}`"
          @click="selectSheet(String(s['汇单编号']))"
        >
          <strong>{{ s['汇单编号'] }}</strong>
          <span>{{ s['巡田日期'] }} · {{ s['轮次编号'] }}</span>
          <em :class="statusClass(s['状态'])">{{ s['状态'] }}</em>
        </button>
      </div>
    </div>

    <p v-if="errorMessage" class="error-text" role="alert" data-testid="patrol-error">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text" role="status" data-testid="patrol-notice">{{ notice }}</p>

    <template v-if="sheet">
      <div class="panel sheet-meta">
        <div class="meta-grid">
          <div><span>汇单名称</span><strong>{{ sheet['汇单名称'] }}</strong></div>
          <div><span>观测日期</span><strong>{{ sheet['观测日期'] }}</strong></div>
          <div><span>巡田轮次</span><strong>{{ sheet['轮次编号'] }}</strong></div>
          <div><span>巡田组</span><strong>{{ sheet['组名'] }}</strong></div>
          <div><span>负责人</span><strong>{{ sheet['负责人'] }}</strong></div>
          <div><span>批准范围</span><strong>{{ sheet['批准范围编号'] || '未关联' }}</strong></div>
          <div><span>汇单状态</span><strong><em :class="statusClass(sheet['状态'])">{{ sheet['状态'] }}</em></strong></div>
          <div><span>组卷/确认时间</span><strong>{{ sheet['创建时间'] }}<template v-if="sheet['确认时间']"> / {{ sheet['确认时间'] }}</template></strong></div>
        </div>
        <div class="batch-bar">
          <input
            v-model="batchKey"
            class="batch-key-input"
            data-testid="batch-key"
            placeholder="批次幂等键（可选；整组重试请保持与首次相同）"
          />
          <button class="btn primary" type="button" data-testid="batch-confirm" :disabled="busy === 'batch'" @click="runBatch">
            {{ busy === 'batch' ? '批量确认中…' : '整组批量确认' }}
          </button>
          <button class="btn ghost" type="button" data-testid="batch-reload" @click="loadSheet(selectedRef)">重读汇单</button>
        </div>
      </div>

      <div v-if="batchResult" class="panel batch-result" data-testid="batch-result">
        <div :class="batchResult.ok ? 'result-head ok-line' : 'result-head warn-line'">
          {{ batchResult.message }}
          <span class="batch-meta">成功 {{ batchResult.success_count ?? '—' }} / 失败 {{ batchResult.failed_count ?? '—' }} / 重放 {{ batchResult.replayed_count ?? 0 }}</span>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>地块</th><th>结果</th><th>代码</th><th>说明 / 回执</th></tr>
            </thead>
            <tbody>
              <tr v-for="(r, idx) in batchResult.results" :key="idx" :data-testid="`batch-result-${r['地块编号'] || idx}`">
                <td>{{ r['地块名称'] || r['地块编号'] }}</td>
                <td>
                  <span :class="r.ok ? 'tag tag-ok' : 'tag tag-err'">{{ r.ok ? (r.replayed ? '原回执重放' : '通过') : '有误' }}</span>
                </td>
                <td><code>{{ r.code }}</code></td>
                <td>{{ r.message }}<template v-if="r.receipt?.['回执编号']">；回执 {{ r.receipt['回执编号'] }}</template></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="table-scroll">
        <table class="data-table patrol-items">
          <thead>
            <tr>
              <th>地块</th>
              <th>本轮测量（精确到轮次/序号）</th>
              <th>合格凭据 / 核对锁</th>
              <th>样片与归属争议</th>
              <th>核对状态</th>
              <th>验收回执</th>
              <th>办理动作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in sheet.items" :key="String(item.item_key)" :data-testid="`item-${item['地块编号']}`" :data-status="item['核对状态']">
              <td>
                <strong>{{ item['地块名称'] }}</strong>
                <div class="muted">{{ item['地块编号'] }}</div>
                <div v-if="item['开工状态'] && item['开工状态'] !== '未申请'" class="tag tag-info">开工：{{ item['开工状态'] }}</div>
                <div v-if="item['关联采收批次']" class="tag tag-ok">采收批次 {{ item['关联采收批次'] }}</div>
              </td>
              <td>
                <div v-for="obsNo in item['观测编号列表']" :key="obsNo" class="obs-line">
                  <code>{{ obsNo }}</code>
                  <span v-if="obsMap[obsNo]">
                    {{ obsMap[obsNo]['观测日期'] }} · 第{{ obsMap[obsNo]['测量序号'] }}次
                    ｜株高 {{ obsMap[obsNo]['株高厘米'] }}cm ｜叶片 {{ obsMap[obsNo]['叶片数'] }}
                  </span>
                  <span v-else class="muted">（组卷后补录，核对时按提交编号取值）</span>
                </div>
                <div v-if="item['核对快照']" class="snapshot-mini">
                  已固化核对快照：{{ snapshotCount(item) }} 条测量
                </div>
              </td>
              <td>
                <div><code>{{ item['凭据编号'] || '—' }}</code></div>
                <div v-if="credLocks[item['凭据编号']]" class="tag tag-warn">锁持有：{{ credLocks[item['凭据编号']] }}</div>
                <div v-if="claimTokens[item['凭据编号']]" class="muted">已取得令牌</div>
                <button class="link" type="button" :data-testid="`claim-${item['地块编号']}`" @click="claimFor(item)">领取独占核对锁</button>
              </td>
              <td>
                <div v-for="sampleNo in item['样片编号列表']" :key="sampleNo" class="sample-line">
                  <code>{{ sampleNo }}</code>
                  <span :class="sampleDisputeClass(sampleNo)">{{ sampleState(sampleNo) }}</span>
                </div>
                <div v-for="d in item['争议事项'] || []" :key="d['更正编号'] + d['样片编号']" class="dispute-line" :class="{ blocking: d.blocking }">
                  <span class="tag" :class="d.blocking ? 'tag-err' : 'tag-warn'">{{ d.blocking ? '阻塞' : '挂账' }}</span>
                  {{ d['更正编号'] }}：{{ d['方向'] }}（{{ d['状态'] }}）
                </div>
              </td>
              <td>
                <span class="tag" :class="itemStateClass(item['核对状态'])">{{ item['核对状态'] }}</span>
                <div v-for="msg in item['错误'] || []" :key="msg" class="error-mini">{{ msg }}</div>
                <div v-if="item['成熟结论']" class="muted">成熟结论：{{ item['成熟结论'] }}（{{ item['核对人'] }} {{ item['核对时间'] }}）</div>
              </td>
              <td>
                <template v-if="item['回执编号']">
                  <strong><code>{{ item['回执编号'] }}</code></strong>
                  <div class="muted">{{ item['核对人'] }} · {{ item['核对时间'] }}</div>
                </template>
                <span v-else class="muted">未出具</span>
              </td>
              <td class="row-actions patrol-actions">
                <button class="link" type="button" :data-testid="`confirm-${item['地块编号']}`" :disabled="busy === `confirm-${item['地块编号']}`" @click="confirmOne(item)">单独核对</button>
                <button class="link" type="button" :data-testid="`snapshot-${item['地块编号']}`" @click="showSnapshot(item)">核对快照</button>
                <button class="link" type="button" :data-testid="`workstart-${item['地块编号']}`" @click="applyStart(item)">开工申请</button>
                <button class="link" type="button" :data-testid="`release-${item['地块编号']}`" @click="releaseOne(item)">批准放行</button>
                <button class="link" type="button" :data-testid="`harvest-${item['地块编号']}`" @click="openHarvest(item)">登记采收</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <div class="panel workflow-panels">
      <div class="workflow-col">
        <div class="panel-title">样片归属更正（在途 → 更正/裁定）</div>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>更正单</th><th>样片</th><th>原归属 → 主张</th><th>状态</th><th>裁定</th></tr></thead>
            <tbody>
              <tr v-for="c in corrections" :key="String(c.id)" :data-testid="`correction-${c['更正编号']}`">
                <td><code>{{ c['更正编号'] }}</code><div class="muted">{{ c['提出人'] }} · {{ c['提出时间'] }}</div></td>
                <td><code>{{ c['样片编号'] }}</code></td>
                <td>{{ c['原归属地块名称'] }} → {{ c['主张归属地块名称'] }}</td>
                <td><span class="tag" :class="c['状态'] === '更正中' ? 'tag-warn' : 'tag-ok'">{{ c['状态'] }}</span>
                  <div v-if="c['裁定结果']" class="muted">{{ c['裁定结果'] }}（{{ c['裁定人'] }}）</div>
                </td>
                <td class="row-actions">
                  <button v-if="c['状态'] === '更正中'" class="link" type="button" :data-testid="`resolve-keep-${c['更正编号']}`" @click="resolveCorrection(c, '维持原归属')">裁定维持</button>
                  <button v-if="c['状态'] === '更正中'" class="link" type="button" :data-testid="`resolve-move-${c['更正编号']}`" @click="resolveCorrection(c, '改归主张地块')">裁定改归</button>
                  <span v-else class="muted">已裁定</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <form class="inline-form" data-testid="correction-form" @submit.prevent="createCorrection">
          <input v-model="corrForm['样片编号']" placeholder="样片编号" data-testid="corr-sample" />
          <input v-model="corrForm['主张归属地块编号']" placeholder="主张归属地块编号" data-testid="corr-target" />
          <input v-model="corrForm['提出人']" placeholder="提出人" data-testid="corr-filer" />
          <input v-model="corrForm['更正说明']" placeholder="更正说明" data-testid="corr-reason" />
          <button class="btn primary" type="submit">提交归属更正</button>
        </form>
      </div>

      <div class="workflow-col">
        <div class="panel-title">观测数据更正与核对值追溯</div>
        <form class="inline-form" data-testid="data-correction-form" @submit.prevent="submitDataCorrection">
          <input v-model="dcForm['观测编号']" placeholder="观测编号" data-testid="dc-obs" />
          <input v-model="dcForm['字段']" placeholder="更正字段（如 株高厘米）" data-testid="dc-field" />
          <input v-model="dcForm['新值']" placeholder="新值" data-testid="dc-value" />
          <input v-model="dcForm['原因']" placeholder="更正原因" data-testid="dc-reason" />
          <input v-model="dcForm['更正人']" placeholder="更正人" data-testid="dc-operator" />
          <button class="btn primary" type="submit">记录数据更正</button>
        </form>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>更正单</th><th>观测</th><th>变更</th><th>采收已开始</th></tr></thead>
            <tbody>
              <tr v-for="c in dataCorrections" :key="String(c.id)">
                <td><code>{{ c['更正编号'] }}</code><div class="muted">{{ c['更正人'] }} · {{ c['更正时间'] }}</div></td>
                <td><code>{{ c['观测编号'] }}</code></td>
                <td><span v-for="ch in c['字段变更']" :key="ch['字段']" class="change-line">{{ ch['字段'] }}: {{ ch['旧值'] }} → {{ ch['新值'] }}</span></td>
                <td><span class="tag" :class="c['采收已开始'] ? 'tag-err' : 'tag-info'">{{ c['采收已开始'] ? '是（快照仍可查）' : '否' }}</span></td>
              </tr>
              <tr v-if="!dataCorrections.length"><td colspan="4" class="empty-state">暂无数据更正</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 核对快照弹窗 -->
    <div v-if="snapshot" class="modal-backdrop" data-testid="snapshot-modal" @click.self="snapshot = null">
      <div class="modal modal-wide">
        <h3>核对当时实际值 — {{ snapshot['地块名称'] }}（{{ snapshot['回执编号'] }}）</h3>
        <p class="muted">{{ snapshot['追溯说明'] }}</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr><th>观测编号</th><th>核对当时株高</th><th>核对当时叶片</th><th>当前株高</th><th>当前叶片</th><th>版本</th></tr></thead>
            <tbody>
              <tr v-for="obsNo in Object.keys(snapshot['核对当时实际值'] || {})" :key="obsNo">
                <td><code>{{ obsNo }}</code></td>
                <td>{{ snapshot['核对当时实际值'][obsNo]['株高厘米'] }}</td>
                <td>{{ snapshot['核对当时实际值'][obsNo]['叶片数'] }}</td>
                <td>{{ currentOf(obsNo, '株高厘米') }}</td>
                <td>{{ currentOf(obsNo, '叶片数') }}</td>
                <td>{{ currentOf(obsNo, '数据版本') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="snapshot['数据更正记录']?.length" class="correction-trace">
          <strong>后续更正留痕：</strong>
          <div v-for="c in snapshot['数据更正记录']" :key="String(c.id)" class="change-line">
            {{ c['更正编号'] }} {{ c['更正时间'] }} {{ c['原因'] }}（采收已开始={{ String(c['采收已开始']) }}）
          </div>
        </div>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="snapshot = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 开工核对范围弹窗 -->
    <div v-if="scopeModal" class="modal-backdrop" data-testid="scope-modal" @click.self="scopeModal = null">
      <div class="modal modal-wide">
        <h3>开工核对范围 — {{ scopeModal['work_start']?.['地块名称'] }}</h3>
        <p>{{ scopeModal.message }}</p>
        <template v-if="scopeModal['核对范围']">
          <h4>无争议观测（成熟核对依据）</h4>
          <table class="data-table">
            <thead><tr><th>观测编号</th><th>日期</th><th>次序</th><th>株高</th><th>叶片</th><th>结论</th></tr></thead>
            <tbody>
              <tr v-for="o in scopeModal['核对范围']['无争议观测']" :key="o['观测编号']">
                <td><code>{{ o['观测编号'] }}</code></td><td>{{ o['观测日期'] }}</td><td>第{{ o['测量序号'] }}次</td>
                <td>{{ o['株高厘米'] }}</td><td>{{ o['叶片数'] }}</td><td><span class="tag tag-ok">{{ o['成熟结论'] }}</span></td>
              </tr>
            </tbody>
          </table>
          <h4>发生争议的样片（在途挂账，可补核）</h4>
          <table class="data-table">
            <thead><tr><th>样片</th><th>归属状态</th><th>补核</th><th>更正单</th><th>方向</th><th>阻塞</th></tr></thead>
            <tbody>
              <tr v-for="s in scopeModal['核对范围']['争议样片']" :key="s['样片编号']">
                <td><code>{{ s['样片编号'] }}</code></td><td>{{ s['归属状态'] }}</td><td>{{ s['补核状态'] }}</td>
                <td><code>{{ s['更正编号'] }}</code></td><td>{{ s['方向'] }}</td>
                <td><span class="tag" :class="s['是否阻塞'] ? 'tag-err' : 'tag-warn'">{{ s['是否阻塞'] ? '是' : '否' }}</span></td>
              </tr>
              <tr v-if="!scopeModal['核对范围']['争议样片'].length"><td colspan="6" class="empty-state">本块无争议样片</td></tr>
            </tbody>
          </table>
        </template>
        <div class="page-actions"><button class="btn primary" type="button" @click="scopeModal = null">知道了</button></div>
      </div>
    </div>

    <!-- 采收登记弹窗 -->
    <div v-if="harvestTarget" class="modal-backdrop" data-testid="harvest-modal">
      <form class="modal" @submit.prevent="submitHarvest">
        <h3>登记采收 · 关联 {{ sheet?.['汇单编号'] }} / {{ harvestTarget['地块名称'] }}</h3>
        <label class="create-field"><span>采收日期</span><input v-model="harvestForm['采收日期']" data-testid="hv-date" required /></label>
        <label class="create-field"><span>采收部位</span><input v-model="harvestForm['采收部位']" data-testid="hv-part" required /></label>
        <label class="create-field"><span>鲜重公斤</span><input v-model="harvestForm['鲜重公斤']" data-testid="hv-weight" required /></label>
        <label class="create-field"><span>采收方法</span><input v-model="harvestForm['采收方法']" data-testid="hv-method" /></label>
        <label class="create-field"><span>负责人</span><input v-model="harvestForm['负责人']" data-testid="hv-operator" /></label>
        <p class="muted">关联地块：{{ harvestTarget['地块编号'] }}；汇单回执：{{ harvestTarget['回执编号'] }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="harvestTarget = null">取消</button>
          <button class="btn primary" type="submit" :disabled="busy === 'harvest'">{{ busy === 'harvest' ? '提交中…' : '确认登记采收' }}</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { patrolApi } from '@/api/patrol'

type Doc = Record<string, any>

const overview = ref<Doc>({})
const sheets = ref<Doc[]>([])
const corrections = ref<Doc[]>([])
const dataCorrections = ref<Doc[]>([])
const selectedRef = ref<string>('PAS-20261204-R1')
const sheet = ref<Doc | null>(null)
const operator = ref('核验员-刘芳')
const batchKey = ref('')
const batchResult = ref<Doc | null>(null)
const busy = ref('')
const errorMessage = ref('')
const notice = ref('')
const snapshot = ref<Doc | null>(null)
const scopeModal = ref<Doc | null>(null)
const harvestTarget = ref<Doc | null>(null)
const claimTokens = reactive<Record<string, string>>({})
const credLocks = reactive<Record<string, string>>({})

const corrForm = reactive<Record<string, string>>({
  样片编号: 'SMP-20261204-XI-01',
  主张归属地块编号: 'PTL-PLOT-DONG',
  提出人: '王守义',
  更正说明: '复核发现样片采集垄位与东地相邻、标签一致，可能来自东地',
})
const dcForm = reactive<Record<string, string>>({
  观测编号: 'GROW-DONG-20261204-R1-S1',
  字段: '株高厘米',
  新值: '',
  原因: '',
  更正人: '张建国',
})
const harvestForm = reactive<Record<string, string>>({
  采收日期: '2026-12-04',
  采收部位: '根部（全根）',
  鲜重公斤: '',
  采收方法: '人工采挖',
  负责人: '张建国',
})

const obsMap = computed<Record<string, Doc>>(() => {
  const map: Record<string, Doc> = {}
  for (const obs of observationCache.value) {
    map[String(obs['观测编号'])] = obs
  }
  return map
})
const observationCache = ref<Doc[]>([])

function statusClass(status: unknown): string {
  if (status === '核对通过' || status === '已关闭' || status === '已裁定' || status === '有效') return 'tag-ok'
  if (status === '部分通过') return 'tag-warn'
  return 'tag-err'
}
function itemStateClass(state: unknown): string {
  if (state === '核对通过') return 'tag-ok'
  if (state === '待核对') return 'tag-info'
  return 'tag-err'
}
function sampleState(sampleNo: string): string {
  const sample = samplesCache.value.find((s) => s['样片编号'] === sampleNo)
  return sample ? String(sample['归属状态'] || sample['status'] || '') : '已登记'
}
function sampleDisputeClass(sampleNo: string): string {
  const state = sampleState(sampleNo)
  return state.includes('更正') ? 'dispute-text' : 'muted'
}
function snapshotCount(item: Doc): number {
  return Object.keys(item['核对快照'] || {}).length
}
function currentOf(obsNo: string, field: string): string {
  const obs = observationCache.value.find((o) => o['观测编号'] === obsNo)
  return obs ? String(obs[field] ?? '—') : '—'
}

const samplesCache = ref<Doc[]>([])

async function safeCall(label: string, key: string, fn: () => Promise<Doc>): Promise<Doc | null> {
  errorMessage.value = ''
  notice.value = ''
  busy.value = key
  try {
    const result = await fn()
    if (result && result.ok === false) {
      errorMessage.value = `[${label}] ${result.message || result.code || '操作未通过'}`
    } else if (result && result.message) {
      notice.value = result.message
    }
    return result
  } catch (err) {
    errorMessage.value = `[${label}] ${err instanceof Error ? err.message : '请求失败'}`
    return null
  } finally {
    busy.value = ''
  }
}

async function reloadAll() {
  const [ov, sheetsPage, corrPage, dcPage, samplesPage, obsPage] = await Promise.all([
    patrolApi.overview().catch(() => ({})),
    patrolApi.sheets().catch(() => ({ items: [] })),
    patrolApi.corrections().catch(() => ({ items: [] })),
    patrolApi.dataCorrections().catch(() => ({ items: [] })),
    patrolApi.samples().catch(() => ({ items: [] })),
    patrolApi.observations().catch(() => ({ items: [] })),
  ])
  overview.value = ov as Doc
  sheets.value = sheetsPage.items || []
  corrections.value = corrPage.items || []
  dataCorrections.value = dcPage.items || []
  samplesCache.value = samplesPage.items || []
  observationCache.value = obsPage.items || []
  if (!sheets.value.some((s) => String(s['汇单编号']) === selectedRef.value) && sheets.value.length) {
    selectedRef.value = String(sheets.value[0]['汇单编号'])
  }
  await loadSheet(selectedRef.value)
}

async function loadSheet(ref: string) {
  const result = await patrolApi.sheet(ref).catch((err) => {
    errorMessage.value = err instanceof Error ? err.message : '汇单读取失败'
    return null
  })
  if (result?.entry) {
    sheet.value = result.entry
    batchResult.value = null
    // 同步凭据锁占用展示
    for (const item of result.entry.items || []) {
      const cred = item['凭据编号']
      if (cred) credLocks[cred] = ''
    }
  }
}

async function selectSheet(ref: string) {
  selectedRef.value = ref
  batchResult.value = null
  await loadSheet(ref)
}

async function claimFor(item: Doc) {
  const cred = item['凭据编号']
  if (!cred) {
    errorMessage.value = '该地块没有关联合格凭据'
    return
  }
  const res = await safeCall('领取凭据锁', `claim-${item['地块编号']}`,
    () => patrolApi.claimCredential(String(cred), operator.value))
  if (res?.ok) {
    if (res.token) claimTokens[String(cred)] = String(res.token)
    credLocks[String(cred)] = String(res.lock_holder || operator.value)
  } else if (res?.code === 'CREDENTIAL_LOCKED') {
    credLocks[String(cred)] = String(res.lock_holder || '他人')
  }
}

async function confirmOne(item: Doc) {
  const cred = item['凭据编号']
  const res = await safeCall('单独核对', `confirm-${item['地块编号']}`, () =>
    patrolApi.confirmItem(selectedRef.value, String(item['地块编号']), {
      核对人: operator.value,
      lock_token: cred && claimTokens[String(cred)] ? claimTokens[String(cred)] : undefined,
    }))
  if (res?.ok) {
    if (res.receipt?.['回执编号']) notice.value = `${res.message}（${res.receipt['回执编号']}）`
    await loadSheet(selectedRef.value)
    await reloadOverviewOnly()
  }
}

async function runBatch() {
  const res = await safeCall('整组批量确认', 'batch', () =>
    patrolApi.batchConfirm(selectedRef.value, {
      核对人: operator.value,
      幂等键: batchKey.value.trim() || undefined,
    }))
  if (res) {
    batchResult.value = res
    await loadSheet(selectedRef.value)
    await reloadOverviewOnly()
  }
}

async function resolveCorrection(c: Doc, decision: string) {
  const res = await safeCall('归属裁定', `resolve-${c['更正编号']}`, () =>
    patrolApi.resolveCorrection(String(c['更正编号']), { 裁定结果: decision, 裁定人: operator.value }))
  if (res?.ok) {
    await reloadAll()
  }
}

async function createCorrection() {
  const res = await safeCall('提交归属更正', 'corr-create', () =>
    patrolApi.createCorrection({
      样片编号: corrForm['样片编号'],
      主张归属地块编号: corrForm['主张归属地块编号'],
      提出人: corrForm['提出人'],
      更正说明: corrForm['更正说明'],
    }))
  if (res?.ok) await reloadAll()
}

async function submitDataCorrection() {
  const field = dcForm['字段'].trim()
  if (!field || !dcForm['新值'].trim()) {
    errorMessage.value = '请填写更正字段与新值'
    return
  }
  const res = await safeCall('数据更正', 'dc-create', () =>
    patrolApi.correctObservation(dcForm['观测编号'].trim(), {
      字段变更: { [field]: dcForm['新值'].trim() },
      原因: dcForm['原因'],
      更正人: dcForm['更正人'] || operator.value,
    }))
  if (res?.ok) {
    dcForm['新值'] = ''
    dcForm['原因'] = ''
    await reloadAll()
  }
}

async function showSnapshot(item: Doc) {
  try {
    snapshot.value = await patrolApi.verifiedValues(selectedRef.value, String(item['地块编号']))
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '快照读取失败'
  }
}

async function applyStart(item: Doc) {
  const res = await safeCall('开工申请', `workstart-${item['地块编号']}`, () =>
    patrolApi.applyWorkStart({
      汇单编号: selectedRef.value,
      地块编号: item['地块编号'],
      申请人: operator.value,
      申请说明: `${item['地块名称']}选定申请开工`,
    }))
  if (res?.ok) {
    if (res['核对范围']) scopeModal.value = res
    await loadSheet(selectedRef.value)
    await reloadOverviewOnly()
  }
}

async function releaseOne(item: Doc) {
  const res = await safeCall('批准放行', `release-${item['地块编号']}`, () =>
    patrolApi.release({
      汇单编号: selectedRef.value,
      地块编号: item['地块编号'],
      操作人: operator.value,
      申请人: operator.value,
    }))
  if (res?.ok) {
    if (res['核对范围']) scopeModal.value = res
    await loadSheet(selectedRef.value)
    await reloadOverviewOnly()
  }
}

function openHarvest(item: Doc) {
  harvestTarget.value = item
  harvestForm['鲜重公斤'] = ''
}

async function submitHarvest() {
  const target = harvestTarget.value
  const sheetNo = sheet.value?.['汇单编号']
  if (!target || !sheet.value) return
  const res = await safeCall('登记采收', 'harvest', () =>
    patrolApi.registerHarvest({
      采收日期: harvestForm['采收日期'],
      采收部位: harvestForm['采收部位'],
      鲜重公斤: harvestForm['鲜重公斤'],
      采收方法: harvestForm['采收方法'],
      负责人: harvestForm['负责人'],
      关联地块: target['地块编号'],
      关联巡田验收汇单: sheetNo,
    }))
  if (res?.ok) {
    harvestTarget.value = null
    notice.value = res.message || '采收记录已登记并关联巡田验收汇单'
    await loadSheet(selectedRef.value)
  }
}

async function reloadOverviewOnly() {
  overview.value = await patrolApi.overview().catch(() => overview.value)
  const dcPage = await patrolApi.dataCorrections().catch(() => ({ items: [] }))
  dataCorrections.value = dcPage.items || []
}

onMounted(reloadAll)
</script>

<style scoped>
.patrol-page { gap: 14px; }
.operator-box { display: flex; align-items: center; gap: 6px; font-size: 13px; color: #4b5563; }
.operator-box input { width: 150px; padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 6px; }
.panel { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 16px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }
.panel-title { font-weight: 700; font-size: 15px; margin-bottom: 10px; color: #1f2937; }
.sheet-tabs { display: flex; flex-wrap: wrap; gap: 10px; }
.sheet-tab { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 8px 12px; border: 1px solid #d1d5db; border-radius: 8px; background: #f9fafb; cursor: pointer; text-align: left; min-width: 210px; }
.sheet-tab.active { border-color: #2563eb; background: #eff6ff; box-shadow: 0 0 0 1px #2563eb inset; }
.sheet-tab span { font-size: 12px; color: #6b7280; }
.sheet-tab em { font-style: normal; font-size: 12px; padding: 1px 8px; border-radius: 999px; }
.meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px 18px; }
.meta-grid div { display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
.meta-grid span { color: #6b7280; font-size: 12px; }
.batch-bar { display: flex; gap: 10px; align-items: center; margin-top: 14px; flex-wrap: wrap; }
.batch-key-input { flex: 1; min-width: 260px; padding: 8px 10px; border: 1px solid #d1d5db; border-radius: 6px; }
.batch-result { margin-top: 12px; }
.result-head { display: flex; justify-content: space-between; gap: 12px; padding: 8px 10px; border-radius: 6px; margin-bottom: 8px; font-size: 13px; }
.ok-line { background: #ecfdf5; color: #065f46; }
.warn-line { background: #fffbeb; color: #92400e; }
.batch-meta { white-space: nowrap; font-weight: 600; }
.patrol-items td { vertical-align: top; font-size: 12.5px; }
.patrol-actions { flex-wrap: wrap; gap: 4px 10px; max-width: 230px; }
.obs-line, .sample-line, .dispute-line, .change-line { display: block; margin: 2px 0; line-height: 1.5; }
.snapshot-mini { margin-top: 4px; color: #047857; font-size: 12px; }
.muted { color: #6b7280; font-size: 12px; }
.error-mini { color: #b91c1c; font-size: 12px; margin-top: 2px; }
.dispute-line { font-size: 12px; color: #92400e; }
.dispute-line.blocking { color: #b91c1c; font-weight: 600; }
.dispute-text { color: #b45309; font-size: 12px; }
.tag { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; line-height: 1.6; white-space: nowrap; }
.tag-ok { background: #dcfce7; color: #166534; }
.tag-err { background: #fee2e2; color: #991b1b; }
.tag-warn { background: #fef3c7; color: #92400e; }
.tag-info { background: #dbeafe; color: #1e40af; }
.notice-text { background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; padding: 8px 12px; border-radius: 8px; font-size: 13px; }
.workflow-panels { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; }
.inline-form { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.inline-form input { flex: 1 1 140px; padding: 7px 9px; border: 1px solid #d1d5db; border-radius: 6px; font-size: 13px; }
.modal-wide { max-width: 960px; width: min(960px, 94vw); max-height: 88vh; overflow: auto; }
.correction-trace { margin-top: 10px; padding: 10px; background: #f9fafb; border-radius: 8px; font-size: 13px; }
h4 { margin: 14px 0 6px; font-size: 14px; }
</style>
