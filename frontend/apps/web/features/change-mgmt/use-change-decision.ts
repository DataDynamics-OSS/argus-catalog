"use client"

/**
 * 변경 요청 결재(승인 · 반려) — 관리 콘솔 내 결재함(`/console/my-approvals`)과 사용자 포털 마이페이지
 * "변경 요청 결재"(`/portal/my/data?tab=changes`)가 함께 쓴다(TODO-UI-027). 결재는 지금 보고 있는 화면 안에서 끝난다.
 *
 * 반려는 사유를 물어보고(선택), 결재 처리는 Temporal 시그널이라 DB 단계 반영에 지연이 있어
 * 잠시 기다린 뒤 목록을 다시 불러온다. 권한은 기능 `changes.approve`(서버도 같은 키로 403).
 */

import { useState } from "react"

import { usePrompt } from "@/components/confirm-provider"
import { type ChangeRequest, submitDecision } from "@/features/change-mgmt/api"
import { usePermissions } from "@/features/permissions/use-permissions"
import { notifyError } from "@/lib/notify"

export type ChangeDecision = "APPROVED" | "REJECTED"

export function useChangeDecision(reload: () => Promise<void> | void) {
  const askInput = usePrompt()
  const canApprove = usePermissions().canUseFeature("changes.approve")
  const [busyId, setBusyId] = useState<number | null>(null)

  const decide = async (cr: ChangeRequest, decision: ChangeDecision) => {
    let comment: string | undefined
    if (decision === "REJECTED") {
      const reason = await askInput({
        title: "반려",
        label: "반려 사유 (선택)",
        placeholder: "요청자에게 전달할 반려 사유를 입력하세요.",
        multiline: true,
        confirmText: "반려",
        destructive: true,
        maxLength: 1000,
      })
      if (reason === null) return // 취소
      comment = reason.trim() || undefined
    }
    setBusyId(cr.id)
    try {
      await submitDecision(cr.id, { decision, comment })
      // 워크플로 시그널 반영에 약간의 지연 — 잠시 후 목록 갱신
      await new Promise((r) => setTimeout(r, 600))
      await reload()
    } catch (e) {
      notifyError(e, "결재를 처리하지 못했습니다.")
    } finally {
      setBusyId(null)
    }
  }

  return { canApprove, busyId, decide }
}

/** 내 현재 결재 단계(가장 낮은 PENDING 이고 결재자=나)의 due_at. */
export function myDueAt(cr: ChangeRequest, me: string | undefined): string | null {
  if (!me) return null
  const mine = cr.approval_steps
    .filter((s) => s.decision === "PENDING" && s.approver === me)
    .sort((a, b) => a.step_order - b.step_order)[0]
  return mine?.due_at ?? null
}

/** due_at 이 지났는지 — 결재함에서 지연(SLA 초과) 강조용. */
export function isOverdue(due?: string | null, now: number = Date.now()): boolean {
  if (!due) return false
  const d = new Date(due)
  return !Number.isNaN(d.getTime()) && d.getTime() < now
}
