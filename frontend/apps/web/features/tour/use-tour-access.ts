"use client"

import { useMemo } from "react"

import { useAuth } from "@/features/auth"
import { usePermissions } from "@/features/permissions/use-permissions"
import { adminMenuOpenTo, MENU_REGISTRY } from "@/lib/permission-registry"
import type { TourAccess } from "./tours"

const ADMIN_MENU_KEYS = new Set(MENU_REGISTRY.filter((m) => m.adminOnly).map((m) => m.key))

/** 투어의 권한 판정 — 메뉴 라우트 가드 · 사이드바와 같은 기준(관리자는 모두, 관리 메뉴는 위임 기능, 그 밖은 차단 목록). */
export function useTourAccess(): { access: TourAccess; ready: boolean; username: string | null } {
  const { user } = useAuth()
  const { loaded, isMenuAllowed, canUseFeature } = usePermissions()
  const isAdmin = !!user?.is_admin
  const access = useMemo<TourAccess>(() => ({
    canOpenMenu: (key) => {
      if (isAdmin) return true
      if (ADMIN_MENU_KEYS.has(key)) return adminMenuOpenTo(key, canUseFeature)
      return isMenuAllowed(key)
    },
    canUseFeature,
  }), [isAdmin, isMenuAllowed, canUseFeature])
  return { access, ready: !!user && loaded, username: user?.username ?? null }
}
