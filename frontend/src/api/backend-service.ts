import { fetchJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ======== L5 缺素待复查单 / 施肥领料场景接口 ========

export type ActionWithEntry = ActionResult & { entry?: EntryRow | null }

export type AllocationLine = {
  id: number
  领料编号: string
  单据类型: string
  叶样编号: string
  申请组: string
  申请人: string
  申请量KG: number
  预留量KG: number
  已发量KG: number
  余量KG: number
  合格依据: string
  依据合格: boolean
  实际可领人: string
  可领KG: number
  分配结论: string
  可领状态: string
  后续路由: string
  is_primary: boolean
}

export type AllocationReport = {
  批次编号: string | null
  样品: string
  备料总量KG: number
  已发总量KG: number
  未发余量KG: number
  分配规则: string
  eligible: AllocationLine | null
  lines: AllocationLine[]
}

export type ScenarioTrace = {
  found: boolean
  sample_code: string
  order: EntryRow
  leaf_analysis: EntryRow | null
  pickup: EntryRow | null
  allocation: AllocationReport
  fertilizer_records: EntryRow[]
  used_trace: {
    '确实用掉的量KG': number
    发放明细: Record<string, string | number | boolean>[]
    原依据: string
    剩余株数: number
    接续定额: string
  }
  continuation: {
    剩余株数: number
    库房余量KG: number
    承接领料单: string
    实际可领人: string
    下一步: string
  }
  invariants: Record<string, boolean>
}

export async function supplementRecheck(
  orderId: number,
  payload: { indicator?: string; value: string | number; conclusion?: string; operator?: string; date?: string },
): Promise<ActionWithEntry> {
  const response = await request(`/api/deficiency_recheck/${orderId}/supplement`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function checkRecheckPickup(orderId: number): Promise<ActionWithEntry> {
  const response = await request(`/api/deficiency_recheck/${orderId}/check-pickup`, { method: 'POST' })
  return await response.json()
}

export async function getScenarioTrace(sampleCode: string): Promise<ScenarioTrace> {
  return await fetchJson<ScenarioTrace>(`/api/deficiency_recheck/scenario/${encodeURIComponent(sampleCode)}`)
}

export async function verifyPickupAllocation(sampleCode: string): Promise<AllocationReport> {
  return await fetchJson<AllocationReport>(
    `/api/fertilizer_pickup/allocation?sample=${encodeURIComponent(sampleCode)}&persist=true`,
  )
}

export async function issuePickup(
  pickupId: number,
  payload: { quantity_kg: number; composition: string; operator?: string; usage?: string; plant_scope?: string },
): Promise<ActionWithEntry> {
  const response = await request(`/api/fertilizer_pickup/${pickupId}/issue`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}
