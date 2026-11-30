"use client"

import type { ReactNode } from "react"

import { EntityLinksProvider, type EntityLinks } from "@/lib/entity-links"

import { hubDatasetHref, hubModelHref, hubOciModelHref } from "./format"

const HUB_LINKS: EntityLinks = { dataset: hubDatasetHref, mlflowModel: hubModelHref, ociModel: hubOciModelHref }

/** 포털 안에서 다시 쓰는 관리 콘솔 부품의 링크를 포털 주소로(TODO-UI-003). */
export function HubLinksProvider({ children }: { children: ReactNode }) {
  return <EntityLinksProvider links={HUB_LINKS}>{children}</EntityLinksProvider>
}
