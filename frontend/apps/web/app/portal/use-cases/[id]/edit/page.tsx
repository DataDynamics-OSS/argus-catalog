"use client"

import { useParams } from "next/navigation"

import { UseCaseForm } from "@/features/hub/use-case-form"

export default function HubUseCaseEditPage() {
  const { id } = useParams<{ id: string }>()
  return <UseCaseForm id={Number(id)} />
}
