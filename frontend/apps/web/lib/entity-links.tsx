"use client"

import { createContext, useContext, type ReactNode } from "react"

/**
 * 다른 엔티티 상세로 가는 주소 — 관리 콘솔 부품을 사용자 포털(/portal)에서 다시 쓸 때 포털 주소로 바꿔 끼운다(TODO-UI-003).
 * 기본값은 관리 콘솔 주소.
 */
export type EntityLinks = {
  dataset: (id: number) => string
  mlflowModel: (name: string) => string
  ociModel: (name: string) => string
}

export const CONSOLE_LINKS: EntityLinks = {
  dataset: (id) => `/console/datasets/${id}`,
  mlflowModel: (name) => `/console/models/${encodeURIComponent(name)}`,
  ociModel: (name) => `/console/oci-hub/${encodeURIComponent(name)}`,
}

const EntityLinksContext = createContext<EntityLinks>(CONSOLE_LINKS)

export function EntityLinksProvider({ links, children }: { links: EntityLinks; children: ReactNode }) {
  return <EntityLinksContext.Provider value={links}>{children}</EntityLinksContext.Provider>
}

export function useEntityLinks(): EntityLinks {
  return useContext(EntityLinksContext)
}
