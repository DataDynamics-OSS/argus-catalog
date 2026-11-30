"use client"

import { useCallback, useEffect, useState } from "react"
import { Loader2, Save, ShieldCheck } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"

import { TagInput } from "@/components/tag-input"
import {
  changedSettings, fetchQualitySettings, formError, MAX_RETENTION_DAYS, saveQualitySettings, toForm,
  type QualitySettings, type QualitySettingsForm,
} from "@/features/settings/quality-settings-form"
import { errorMessage, notifyError, notifySuccess } from "@/lib/notify"

// 설정 › 데이터 품질 — 원천 데이터 시간대, 규칙이 비워 둔 기준값에 쓰는 기관 공통 값, 작업 이력 보존 기간(관리자).
export function QualitySettingsPanel() {
  const [saved, setSaved] = useState<QualitySettings | null>(null)
  const [form, setForm] = useState<QualitySettingsForm | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    try {
      const s = await fetchQualitySettings()
      setSaved(s)
      setForm(toForm(s))
      setLoadError(null)
    } catch (e) {
      setLoadError(errorMessage(e) ?? String(e))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  if (!form || !saved) {
    return loadError ? (
      <p className="flex items-center gap-2 text-sm text-destructive">
        데이터 품질 설정을 불러오지 못했습니다: {loadError}
        <Button variant="outline" size="sm" onClick={() => void load()}>다시 시도</Button>
      </p>
    ) : <p className="text-sm text-muted-foreground">불러오는 중…</p>
  }

  const problem = formError(form)
  const changes = changedSettings(saved, form)
  const dirty = Object.keys(changes).length > 0
  const set = (patch: Partial<QualitySettingsForm>) => setForm({ ...form, ...patch })

  const save = async () => {
    setSaving(true)
    try {
      const s = await saveQualitySettings(changes)
      setSaved(s)
      setForm(toForm(s))
      notifySuccess("데이터 품질 설정을 저장했습니다.", { description: "다음에 요청하는 진단부터 반영됩니다." })
    } catch (e) {
      notifyError(e, "데이터 품질 설정을 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5" />
            데이터 품질
          </CardTitle>
          <CardDescription>
            품질 규칙이 기준값을 비워 두었을 때 쓰는 기관 공통 값과 진단 이력 보존 기간입니다.
            정밀 진단을 요청할 때의 값이 그 실행에 남으므로, 바꾸면 다음에 요청하는 진단부터 반영됩니다.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid gap-1.5">
            <Label htmlFor="quality-tz">원천 데이터 시간대</Label>
            <Input id="quality-tz" className="h-9 max-w-xs font-mono" value={form.timezone}
              onChange={(e) => set({ timezone: e.target.value })} placeholder="Asia/Seoul" />
            <p className="text-xs">
              시간대 없는 시각 값(MySQL DATETIME 등)을 이 시간대로 해석합니다 — 최신성 규칙의 경과 시간과 날짜 범위 규칙의
              TODAY(진단하는 날)가 이 시간대를 따릅니다. IANA 이름(Asia/Seoul · UTC) 또는 +09:00 형식으로 적습니다.
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label>여부(YN) 값</Label>
            <div className="max-w-md">
              <TagInput mono value={form.ynValues} onChange={(v) => set({ ynValues: v })} placeholder="예: Y 입력 후 Enter" />
            </div>
            <p className="text-xs">
              여부 도메인의 허용 값 규칙이 값을 비워 두면 이 값만 허용합니다(기본 Y · N). 컬럼 이름이 _yn · _flag 로 끝나는
              컬럼의 규칙 추천도 지금 값이 이 안에 있을 때 여부 규칙을 권합니다.
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="quality-date-format">기관 표준 날짜 형식</Label>
            <Input id="quality-date-format" className="h-9 max-w-xs font-mono" value={form.dateFormat}
              onChange={(e) => set({ dateFormat: e.target.value })} placeholder="YYYYMMDD" />
            <p className="text-xs">
              날짜 형식 규칙이 형식을 비워 두거나, 날짜 범위 규칙이 형식을 붙이지 않으면 이 형식으로 봅니다(기본 YYYYMMDD).
              낱말은 날짜 형식 규칙과 같습니다 — <span className="font-mono">YYYY YY MM MON MONTH DD HH24 MI SS</span> 와
              구분자.
            </p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="quality-retention">작업 이력 보존 기간 (일)</Label>
            <Input id="quality-retention" className="h-9 w-32" inputMode="numeric" value={form.retentionDays}
              onChange={(e) => set({ retentionDays: e.target.value })} />
            <p className="text-xs">
              끝난 품질 진단 작업 실행이 이 기간보다 오래되면 한 시간마다 지웁니다(0 = 지우지 않음, 최대 {MAX_RETENTION_DAYS}일,
              기본 365일). 데이터셋별 진단 실행과 규칙 결과는 남고 작업 실행과의 연결만 끊깁니다 — 그 작업 실행의 리포트는
              더는 열 수 없습니다.
            </p>
          </div>
          <div className="flex items-center justify-end gap-3">
            {problem && <span className="text-xs text-destructive">{problem}</span>}
            <Button onClick={() => void save()} disabled={!dirty || problem != null || saving}>
              {saving ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Save className="mr-1 h-4 w-4" />}
              저장
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
