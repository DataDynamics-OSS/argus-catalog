"use client"

import Link from "next/link"
import { useState, type FormEvent } from "react"

import { MyTitle } from "@/features/access/my-title"
import { useAuth } from "@/features/auth"
import { FormRow, INPUT, PRIMARY_BTN } from "@/features/hub/board-ui"
import { HUB_DEV_GUIDE_PATH } from "@/features/hub/menu"
import { updateMyProfile } from "@/features/hub/mine-api"
import { passwordProblem } from "@/features/hub/mine-format"
import { changeMyPassword } from "@/features/users/api"
import { notifyError, notifySuccess } from "@/lib/notify"

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid border-b border-[#e6e8ea] md:grid-cols-[160px_1fr]">
      <dt className="bg-[#f4f5f6] px-4 py-3 text-sm font-bold">{label}</dt>
      <dd className="px-4 py-3 text-[15px]">{children}</dd>
    </div>
  )
}

/**
 * 마이페이지 · 회원 정보 — 계정 정보 보기, 이름 · 연락처 수정과 비밀번호 변경(로컬 인증만).
 * 사내 계정(Keycloak)이면 계정 정보는 사내 계정 화면에서 바꾼다.
 */
export default function MyProfilePage() {
  const { user, authType, applyTokens } = useAuth()
  const local = authType === "local"

  return (
    <>
      <MyTitle trail={["회원 정보"]} title="회원 정보" />
      {!user ? null : (
        <>
          <dl className="mb-10 border-t-2 border-[#1e2124]">
            <Row label="아이디">{user.username}</Row>
            <Row label="이름">{`${user.last_name ?? ""}${user.first_name ?? ""}`.trim() || "–"}</Row>
            <Row label="이메일">{user.email || "–"}</Row>
            <Row label="소속 · 부서">{[user.organization, user.department].filter(Boolean).join(" · ") || "–"}</Row>
            <Row label="연락처">{user.phone_number || "–"}</Row>
            <Row label="역할">{user.is_admin ? "관리자" : user.is_superuser ? "파워 유저" : "일반 사용자"}</Row>
          </dl>

          {local ? (
            <>
              <ProfileForm key={`${user.last_name}|${user.first_name}|${user.phone_number}`} initial={{
                last_name: user.last_name ?? "", first_name: user.first_name ?? "", phone_number: user.phone_number ?? "",
              }} />
              <PasswordForm onChanged={applyTokens} />
            </>
          ) : authType ? (
            <p className="mb-10 rounded-lg bg-[#f4f5f6] px-5 py-4 text-[15px]">
              사내 계정(SSO)으로 로그인했습니다. 이름 · 이메일 · 비밀번호는 사내 계정 화면에서 바꾸고, 소속 · 부서는 인사 정보를 따릅니다.
            </p>
          ) : null}

          <section className="rounded-xl border border-[#cdd1d5] px-6 py-5">
            <h2 className="mb-2 text-lg font-extrabold">프로그램 접속 — API 키</h2>
            <p className="text-[15px] leading-relaxed text-[#33363d]">
              프로그램 · 배치에서 카탈로그를 부를 때는 개인 계정 대신 API 키를 씁니다. API 키는 시스템 단위로 관리자가 발급합니다 —
              필요한 시스템 이름과 용도를 적어 관리자에게 요청해 주세요. 인증 방법과 호출 예는
              <Link href={HUB_DEV_GUIDE_PATH} className="mx-1 font-bold text-[#063a74] underline">개발자 가이드</Link>에 있습니다.
            </p>
          </section>
        </>
      )}
    </>
  )
}

function ProfileForm({ initial }: { initial: { last_name: string; first_name: string; phone_number: string } }) {
  const [form, setForm] = useState(initial)
  const [saving, setSaving] = useState(false)
  const changed = form.last_name !== initial.last_name || form.first_name !== initial.first_name || form.phone_number !== initial.phone_number

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setSaving(true)
    try {
      await updateMyProfile({ last_name: form.last_name.trim(), first_name: form.first_name.trim(), phone_number: form.phone_number.trim() })
      notifySuccess("회원 정보를 저장했습니다. 화면 위쪽 이름은 잠시 뒤 바뀝니다.")
    } catch (err) {
      notifyError(err, "회원 정보를 저장하지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="mb-10">
      <h2 className="mb-3 text-xl font-extrabold">이름 · 연락처 수정</h2>
      <div className="border-t-2 border-[#1e2124]">
        <FormRow label="성" htmlFor="pf-last">
          <input id="pf-last" value={form.last_name} maxLength={100} onChange={(e) => setForm({ ...form, last_name: e.target.value })} className={`${INPUT} max-w-[240px]`} />
        </FormRow>
        <FormRow label="이름" htmlFor="pf-first">
          <input id="pf-first" value={form.first_name} maxLength={100} onChange={(e) => setForm({ ...form, first_name: e.target.value })} className={`${INPUT} max-w-[240px]`} />
        </FormRow>
        <FormRow label="연락처" htmlFor="pf-phone" help="데이터 요청 · 이용 신청 담당자가 연락할 때 씁니다.">
          <input id="pf-phone" value={form.phone_number} maxLength={50} inputMode="tel" onChange={(e) => setForm({ ...form, phone_number: e.target.value })} className={`${INPUT} max-w-[240px]`} />
        </FormRow>
      </div>
      <div className="mt-4 flex justify-end">
        <button type="submit" disabled={saving || !changed} className={PRIMARY_BTN}>저장</button>
      </div>
    </form>
  )
}

function PasswordForm({ onChanged }: { onChanged: (t: Awaited<ReturnType<typeof changeMyPassword>>) => Promise<unknown> }) {
  const [current, setCurrent] = useState("")
  const [next, setNext] = useState("")
  const [confirm, setConfirm] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const p = !current ? "현재 비밀번호를 입력해 주세요." : passwordProblem(next, confirm)
    setProblem(p)
    if (p) return
    setSaving(true)
    try {
      await onChanged(await changeMyPassword(current, next))
      setCurrent("")
      setNext("")
      setConfirm("")
      notifySuccess("비밀번호를 바꿨습니다.")
    } catch (err) {
      notifyError(err, "비밀번호를 바꾸지 못했습니다.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="mb-10">
      <h2 className="mb-3 text-xl font-extrabold">비밀번호 변경</h2>
      <div className="border-t-2 border-[#1e2124]">
        <FormRow label="현재 비밀번호" htmlFor="pw-cur">
          <input id="pw-cur" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} className={`${INPUT} max-w-[320px]`} />
        </FormRow>
        <FormRow label="새 비밀번호" htmlFor="pw-new" help="8자 이상, 소문자와 숫자를 1자 이상 넣어 주세요.">
          <input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} className={`${INPUT} max-w-[320px]`} />
        </FormRow>
        <FormRow label="새 비밀번호 확인" htmlFor="pw-confirm">
          <input id="pw-confirm" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)}
            aria-invalid={!!problem || undefined} className={`${INPUT} max-w-[320px]`} />
          {problem && <p className="mt-1 text-sm text-[#b3261e]">{problem}</p>}
        </FormRow>
      </div>
      <div className="mt-4 flex justify-end">
        <button type="submit" disabled={saving} className={PRIMARY_BTN}>비밀번호 변경</button>
      </div>
    </form>
  )
}
