// Added for SSO AUTH - login page with username/password form.
"use client"

import { useEffect, useState, type FormEvent } from "react"
import { useRouter } from "next/navigation"
import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import { useAuth } from "@/features/auth"
import { useBranding } from "@/features/branding/use-branding"
import { DEFAULT_BRANDING, fetchPublicBranding } from "@/features/settings/api"
import { afterLoginPath } from "@/lib/navigation"
import { errorMessage } from "@/lib/notify"

export default function LoginPage() {
  const router = useRouter()
  const { login, isAuthenticated, user } = useAuth()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(false)
  // 제목은 설정 > 브랜드 · 화면 표시의 제품명(TODO-146) — 로그인 전이라 공개 조회
  const brand = useBranding(fetchPublicBranding)

  // If already authenticated, redirect (강제 변경 대상은 변경 화면으로)
  // 돌아갈 주소(?next=)가 내부 경로면 그곳으로, 아니면 역할별 첫 화면으로(DEF-063, TODO-UI-025)
  useEffect(() => {
    if (isAuthenticated && user) {
      router.replace(
        user.must_change_password
          ? "/change-password-required"
          : afterLoginPath(window.location.search, user.is_admin)
      )
    }
  }, [isAuthenticated, user, router])

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError("")
    setLoading(true)
    try {
      const userInfo = await login(username, password)
      // 강제 비밀번호 변경 대상이면 변경 화면으로, 아니면 원래 화면(?next=) 또는 역할별 첫 화면으로
      router.replace(
        userInfo.must_change_password
          ? "/change-password-required"
          : afterLoginPath(window.location.search, userInfo.is_admin)
      )
    } catch (err) {
      setError(errorMessage(err) ?? "로그인하지 못했습니다.")
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/40">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <CardTitle className="text-2xl font-bold">{brand.title || DEFAULT_BRANDING.title}</CardTitle>
          <CardDescription>계정으로 로그인하세요</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="username">사용자명</Label>
              <Input
                id="username"
                type="text"
                placeholder="사용자명을 입력하세요"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                autoFocus
                autoComplete="username"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="password">비밀번호</Label>
              <Input
                id="password"
                type="password"
                placeholder="비밀번호를 입력하세요"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                autoComplete="current-password"
              />
            </div>
            {error && (
              <p className="text-sm text-destructive">{error}</p>
            )}
            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? "로그인 중…" : "로그인"}
            </Button>
          </form>
        </CardContent>
        {/* Copyright — 오픈소스(Apache 2.0) 관행에 맞춰 "All rights reserved" 는 쓰지 않는다
            (라이선스가 부여하는 광범위한 권리와 상충하는 인상을 주므로). */}
        {/* -mb-6: Card 자체의 하단 패딩(py-6)을 상쇄해 푸터가 카드 바닥에 붙도록 */}
        <div className="border-t border-border px-6 py-3 -mb-6">
          <p className="text-center text-xs">
            Copyright © {new Date().getFullYear()} Data Dynamics Inc.
          </p>
        </div>
      </Card>
    </div>
  )
}
