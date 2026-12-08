<template>
  <section class="scenario-panel" data-testid="scenario-panel">
    <!-- ============ 缺素待复查单：L5 续办作业台 ============ -->
    <template v-if="moduleKey === 'deficiency_recheck'">
      <div class="panel-head">
        <h3>L5 缺素复查作业台</h3>
        <span class="panel-hint">沿 QFC-L5-001 原待办续办：正式录入钾低回执 → 核对原领用真实成分 → 刷新 4kg 余量可领人 → 回叶片分析核实接续</span>
      </div>

      <div class="panel-actions">
        <form class="inline-form" @submit.prevent="submitSupplement">
          <label>钾回执值
            <input v-model="kValue" data-testid="k-value" placeholder="如 0.43%" />
          </label>
          <label>判定
            <select v-model="kConclusion" data-testid="k-conclusion">
              <option>钾低</option>
              <option>钾正常</option>
            </select>
          </label>
          <label>录入人
            <input v-model="operator" data-testid="k-operator" />
          </label>
          <button class="btn primary" data-testid="supplement-k" type="submit" :disabled="busy">
            {{ busy ? '处理中…' : '正式录入钾低结果' }}
          </button>
        </form>
        <button class="btn" data-testid="check-pickup" type="button" :disabled="busy" @click="runCheckPickup">
          核对原领用与成分
        </button>
        <button class="btn ghost" data-testid="refresh-trace" type="button" :disabled="busy" @click="loadTrace">
          刷新追溯链路
        </button>
      </div>

      <p v-if="message" class="panel-message" :class="{ 'error-text': !ok }" data-testid="panel-message">{{ message }}</p>

      <div v-if="trace" class="trace-grid">
        <article class="trace-card">
          <h4>待补指标与实际复核范围</h4>
          <ul class="ledger">
            <li v-for="item in ledgerRows" :key="item.指标">
              <span class="dot" :class="item.状态 === '已回执' ? 'dot-ok' : 'dot-pending'"></span>
              <span>
                {{ item.指标 }}：
                <template v-if="item.状态 === '已回执'">
                  已回执 {{ item.结果值 }}{{ item.单位 ?? '' }}（{{ item.判定 }}）
                </template>
                <template v-else>未回待补（结果为空，不得按 0 计）</template>
              </span>
            </li>
          </ul>
          <p class="muted">{{ String(trace.order['复查范围'] ?? '') }}</p>
        </article>

        <article class="trace-card">
          <h4>已用 2kg 纯氮的原依据</h4>
          <p>
            叶片分析 {{ String(trace.leaf_analysis?.['分析编号'] ?? '—') }}：
            含氮 {{ String(trace.leaf_analysis?.['叶片含氮'] ?? '—') }}
            （{{ String(trace.leaf_analysis?.['氮判定'] ?? '氮低已确认') }}）
          </p>
          <p>确实用掉：<strong class="kg">{{ trace.used_trace['确实用掉的量KG'] }} kg</strong> 纯氮</p>
          <ul class="issue-list">
            <li v-for="iss in trace.used_trace['发放明细']" :key="String(iss['发放编号'])">
              {{ String(iss['发放编号']) }}：{{ String(iss['数量KG']) }}kg {{ String(iss['成分']) }}
              （{{ String(iss['用途'] ?? '') }}，依据 {{ String(iss['使用依据'] ?? '') }}）
            </li>
          </ul>
          <p class="muted">原依据：{{ trace.used_trace['原依据'] }}</p>
        </article>

        <article class="trace-card">
          <h4>4kg 余量的实际可领人与接续</h4>
          <p>库房未发余量：<strong class="kg">{{ trace.continuation['库房余量KG'] }} kg</strong>；
            L5 剩余株数：<strong class="kg">{{ trace.continuation['剩余株数'] }} 株</strong>（定额 1kg 纯氮/株）</p>
          <p>承接领料单：{{ trace.continuation['承接领料单'] }}</p>
          <p>实际可领人：<strong class="ok-text" data-testid="eligible-person">{{ trace.continuation['实际可领人'] || '尚未核对' }}</strong></p>
          <p class="muted">{{ trace.continuation['下一步'] }}</p>
          <ul class="invariant-list">
            <li v-for="(passed, key) in trace.invariants" :key="key">
              <span :class="passed ? 'ok-text' : 'error-text'">{{ passed ? '✓' : '✗' }}</span>
              {{ invariantLabel(String(key)) }}
            </li>
          </ul>
        </article>
      </div>

      <div v-if="trace" class="table-scroll alloc-table">
        <table class="data-table">
          <thead>
            <tr>
              <th>领料编号</th><th>申请组</th><th>申请量KG</th><th>已发KG</th><th>本单余量KG</th>
              <th>合格依据</th><th>实际可领人 / 可领KG</th><th>分配结论</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in trace.allocation.lines" :key="line.领料编号" :data-testid="`alloc-${line.领料编号}`">
              <td>{{ line.领料编号 }}</td>
              <td>{{ line.申请组 }}</td>
              <td>{{ line.申请量KG }}</td>
              <td>{{ line.已发量KG }}</td>
              <td>{{ line.余量KG }}</td>
              <td class="wrap-cell">{{ line.合格依据 }}</td>
              <td>
                <span :class="line.is_primary ? 'ok-text' : 'error-text'">{{ line.实际可领人 }}</span>
                <br />可领 {{ line.可领KG }}kg
              </td>
              <td class="wrap-cell">{{ line.分配结论 }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <!-- ============ 施肥领料：分配核对 + 下一次续领 ============ -->
    <template v-else-if="moduleKey === 'fertilizer_pickup'">
      <div class="panel-head">
        <h3>施肥领料列表 · 4kg 可领人核对</h3>
        <span class="panel-hint">刷新批次 BATCH-N-PURE-06：L5 原单预留 6kg、已发 2kg、余 4kg；G2 组凭合格依据申请同批余量</span>
      </div>

      <div class="panel-actions">
        <button class="btn primary" data-testid="verify-allocation" type="button" :disabled="busy" @click="verifyAllocation">
          {{ busy ? '核对中…' : '刷新领料分配核对' }}
        </button>
      </div>

      <p v-if="message" class="panel-message" :class="{ 'error-text': !ok }" data-testid="pickup-message">{{ message }}</p>

      <div v-if="allocation" class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>领料编号</th><th>单据类型</th><th>叶样</th><th>申请组/申请人</th>
              <th>申请KG</th><th>已发KG</th><th>余量KG</th><th>依据合格</th>
              <th>实际可领人</th><th>可领KG</th><th>分配结论 / 路由</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in allocation.lines" :key="line.领料编号" :data-testid="`pickup-alloc-${line.领料编号}`">
              <td>{{ line.领料编号 }}</td>
              <td>{{ line.单据类型 }}</td>
              <td>{{ line.叶样编号 }}</td>
              <td>{{ line.申请组 }} / {{ line.申请人 }}</td>
              <td>{{ line.申请量KG }}</td>
              <td>{{ line.已发量KG }}</td>
              <td>{{ line.余量KG }}</td>
              <td>{{ line.依据合格 ? '是' : '否' }}</td>
              <td :class="line.is_primary ? 'ok-text' : 'error-text'">{{ line.实际可领人 }}</td>
              <td><strong>{{ line.可领KG }}</strong></td>
              <td class="wrap-cell">{{ line.分配结论 }}<br /><span class="muted">路由：{{ line.后续路由 }}</span></td>
            </tr>
          </tbody>
        </table>
        <p class="muted allocation-rule">{{ allocation.分配规则 }}；批次未发余量合计 {{ allocation.未发余量KG }}kg。</p>
      </div>

      <form class="inline-form issue-form" data-testid="issue-form" @submit.prevent="submitIssue">
        <h4>沿 PICK-L5-01 办理下一次领用（追加新发放明细，不重开 ISS-L5-01）</h4>
        <label>续领数量KG
          <input v-model.number="issueQty" data-testid="issue-qty" type="number" min="0" step="0.5" />
        </label>
        <label>肥料真实成分
          <input v-model="issueComp" data-testid="issue-comp" />
        </label>
        <label>经办人
          <input v-model="issueOperator" data-testid="issue-operator" />
        </label>
        <label>用途 / 株数
          <input v-model="issueUsage" data-testid="issue-usage" />
        </label>
        <button class="btn primary" data-testid="submit-issue" type="submit" :disabled="busy">登记实发（生成新明细）</button>
      </form>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  checkRecheckPickup,
  getScenarioTrace,
  issuePickup,
  supplementRecheck,
  verifyPickupAllocation,
  type AllocationReport,
  type ScenarioTrace,
} from '@/api/backend-service'

const props = defineProps<{ moduleKey: string }>()
const emit = defineEmits<{ (e: 'changed'): void }>()

// L5 场景固定主键（种子数据）
const L5_ORDER_ID = 1
const PICK_L5_ID = 1

type LedgerItem = {
  指标: string
  状态: string
  结果值: number | null
  单位?: string
  判定: string
}

const busy = ref(false)
const message = ref('')
const ok = ref(true)
const trace = ref<ScenarioTrace | null>(null)
const allocation = ref<AllocationReport | null>(null)

const kValue = ref('0.43%')
const kConclusion = ref('钾低')
const operator = ref('褚分析')

const issueQty = ref(4)
const issueComp = ref('纯氮')
const issueOperator = ref('秦施肥')
const issueUsage = ref('L5剩余4株接续施用')

const ledgerRows = computed<LedgerItem[]>(() => {
  const ledger = trace.value?.order['指标台账']
  return Array.isArray(ledger) ? (ledger as LedgerItem[]) : []
})

function showMessage(text: string, success = true) {
  message.value = text
  ok.value = success
}

function invariantLabel(key: string): string {
  const labels: Record<string, string> = {
    未回与零值分离: '未回与零值严格分离',
    已发成分真实锁定: '已发纯氮按真实成分锁定',
    无第二次重开: '已领记录未被重开成第二次',
  }
  return labels[key] ?? key
}

async function loadTrace() {
  busy.value = true
  try {
    trace.value = await getScenarioTrace('L5')
    if (!message.value) showMessage('追溯链路已刷新：叶片分析、复查单、领料台账与分配结论一致。')
  } catch (error) {
    showMessage(error instanceof Error ? error.message : '追溯读取失败', false)
  } finally {
    busy.value = false
  }
}

async function submitSupplement() {
  busy.value = true
  message.value = ''
  try {
    const result = await supplementRecheck(L5_ORDER_ID, {
      value: kValue.value,
      conclusion: kConclusion.value,
      operator: operator.value,
      date: new Date().toISOString().slice(0, 10),
    })
    showMessage(result.message, result.ok)
    if (result.ok) {
      await loadTrace()
      emit('changed')
    }
  } catch (error) {
    showMessage(error instanceof Error ? error.message : '钾结果录入失败', false)
  } finally {
    busy.value = false
  }
}

async function runCheckPickup() {
  busy.value = true
  message.value = ''
  try {
    const result = await checkRecheckPickup(L5_ORDER_ID)
    showMessage(result.message, result.ok)
    if (result.ok) {
      await loadTrace()
      emit('changed')
    }
  } catch (error) {
    showMessage(error instanceof Error ? error.message : '原领用核对失败', false)
  } finally {
    busy.value = false
  }
}

async function verifyAllocation() {
  busy.value = true
  message.value = ''
  try {
    allocation.value = await verifyPickupAllocation('L5')
    const eligible = allocation.value.eligible
    showMessage(
      `核对完成：批次未发余量 ${allocation.value.未发余量KG}kg 的实际可领人是 ${eligible?.实际可领人 ?? '—'}（可领 ${eligible?.可领KG ?? 0}kg）；另一组合格申请转待调配。`,
    )
    emit('changed')
  } catch (error) {
    showMessage(error instanceof Error ? error.message : '分配核对失败', false)
  } finally {
    busy.value = false
  }
}

async function submitIssue() {
  busy.value = true
  message.value = ''
  try {
    const result = await issuePickup(PICK_L5_ID, {
      quantity_kg: Number(issueQty.value),
      composition: issueComp.value,
      operator: issueOperator.value,
      usage: issueUsage.value,
    })
    showMessage(result.message, result.ok)
    if (result.ok) {
      allocation.value = await verifyPickupAllocation('L5')
      emit('changed')
    }
  } catch (error) {
    showMessage(error instanceof Error ? error.message : '实发登记失败', false)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (props.moduleKey === 'deficiency_recheck') {
    void loadTrace()
  } else if (props.moduleKey === 'fertilizer_pickup') {
    void verifyAllocation()
  }
})
</script>

<style scoped>
.scenario-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin: 14px 0 18px;
}
.panel-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.panel-head h3 {
  margin: 0;
  font-size: 17px;
  color: #173c32;
}
.panel-hint {
  color: var(--muted);
  font-size: 12.5px;
}
.panel-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-bottom: 10px;
}
.inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
}
.inline-form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.inline-form input,
.inline-form select {
  padding: 8px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  font: inherit;
  min-width: 130px;
}
.panel-message {
  margin: 8px 0;
  font-size: 13px;
  padding: 8px 10px;
  border-radius: 6px;
  background: #eef6ef;
  color: #2e7d32;
}
.trace-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.trace-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  background: #fafcf9;
  font-size: 13px;
  line-height: 1.7;
}
.trace-card h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #173c32;
}
.trace-card p {
  margin: 6px 0;
}
.ledger,
.issue-list,
.invariant-list {
  margin: 0;
  padding-left: 0;
  list-style: none;
}
.ledger li,
.issue-list li,
.invariant-list li {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin-bottom: 4px;
}
.dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-top: 7px;
  flex: none;
}
.dot-ok { background: #2e7d32; }
.dot-pending { background: #b45309; }
.kg { font-size: 16px; color: #175849; }
.ok-text { color: #2e7d32; font-weight: 700; }
.error-text { color: #b42318; }
.muted { color: var(--muted); font-size: 12px; }
.alloc-table {
  margin-top: 12px;
}
.wrap-cell {
  min-width: 180px;
  white-space: normal;
  line-height: 1.5;
}
.alloc-table .data-table td,
.alloc-table .data-table th {
  white-space: normal;
}
.allocation-rule {
  margin: 8px 2px 0;
}
.issue-form {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px dashed var(--border);
}
.issue-form h4 {
  flex-basis: 100%;
  margin: 0 0 4px;
  font-size: 14px;
  color: #173c32;
}
@media (max-width: 720px) {
  .inline-form input,
  .inline-form select {
    min-width: 0;
    width: 100%;
  }
  .inline-form label {
    flex: 1 1 45%;
  }
}
</style>
