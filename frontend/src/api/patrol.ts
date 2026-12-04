/** 巡田验收汇单专用接口封装：批量确认、回执幂等、凭据锁、样片争议、批准范围、开工放行、快照追溯。 */
import { fetchJson, postJson } from './client'

export type PatrolDoc = Record<string, any>
export type PatrolResult = {
  ok: boolean
  code?: string
  message?: string
  [key: string]: any
}
export type PageLike = { ok?: boolean; items: PatrolDoc[]; total: number }

function qs(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') search.set(key, value)
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export const patrolApi = {
  overview(): Promise<PatrolDoc> {
    return fetchJson('/api/patrol/overview')
  },
  sheets(): Promise<PageLike> {
    return fetchJson('/api/patrol/sheets')
  },
  sheet(ref: string | number): Promise<{ ok: boolean; entry: PatrolDoc }> {
    return fetchJson(`/api/patrol/sheets/${encodeURIComponent(String(ref))}`)
  },
  observations(params: { plot?: string; date?: string; roundNo?: string } = {}): Promise<PageLike> {
    return fetchJson(`/api/patrol/observations${qs({
      plot: params.plot,
      date: params.date,
      轮次编号: params.roundNo,
    })}`)
  },
  corrections(): Promise<PageLike> {
    return fetchJson('/api/patrol/corrections')
  },
  resolveCorrection(no: string, body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson(`/api/patrol/corrections/${encodeURIComponent(no)}/resolve`, body)
  },
  createCorrection(body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson('/api/patrol/corrections', body)
  },
  samples(): Promise<PageLike> {
    return fetchJson('/api/patrol/samples')
  },
  approvals(): Promise<PageLike> {
    return fetchJson('/api/patrol/approvals')
  },
  claimCredential(key: string, holder: string): Promise<PatrolResult> {
    return postJson(`/api/patrol/credentials/${encodeURIComponent(key)}/claim`, { 持有人: holder })
  },
  confirmItem(sheetRef: string, plotRef: string, body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson(
      `/api/patrol/sheets/${encodeURIComponent(sheetRef)}/items/${encodeURIComponent(plotRef)}/confirm`,
      body,
    )
  },
  batchConfirm(sheetRef: string, body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson(`/api/patrol/sheets/${encodeURIComponent(sheetRef)}/batch-confirm`, body)
  },
  workStarts(): Promise<PageLike> {
    return fetchJson('/api/patrol/work-starts')
  },
  applyWorkStart(body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson('/api/patrol/work-starts', body)
  },
  release(body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson('/api/patrol/release', body)
  },
  dataCorrections(): Promise<PageLike> {
    return fetchJson('/api/patrol/data-corrections')
  },
  correctObservation(obsNo: string, body: Record<string, unknown>): Promise<PatrolResult> {
    return postJson(`/api/patrol/observations/${encodeURIComponent(obsNo)}/corrections`, body)
  },
  verifiedValues(sheet: string, plot: string): Promise<PatrolDoc> {
    return fetchJson(`/api/patrol/verified-values${qs({ sheet, plot })}`)
  },
  events(sheet?: string): Promise<PageLike> {
    return fetchJson(`/api/patrol/events${qs({ sheet })}`)
  },
  registerHarvest(values: Record<string, unknown>): Promise<PatrolResult> {
    return postJson('/api/harvest', { values })
  },
}
