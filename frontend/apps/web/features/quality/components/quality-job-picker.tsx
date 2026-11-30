"use client"

import { useState } from "react"
import { Check, ChevronsUpDown } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@workspace/ui/components/command"
import { Popover, PopoverContent, PopoverTrigger } from "@workspace/ui/components/popover"
import { cn } from "@workspace/ui/lib/utils"
import type { QualityJob } from "@/features/quality/api"

/**
 * 품질 진단 작업 고르기 — 이름으로 찾을 수 있는 선택 상자(TODO-094). 작업 이력 · 리포트가 쓴다.
 * ``allLabel`` 을 주면 맨 위에 "전체" 항목(값 null)을 둔다.
 */
export function QualityJobPicker({ jobs, value, onChange, allLabel, placeholder = "품질 진단 작업 선택", className }: {
  jobs: QualityJob[]
  value: number | null
  onChange: (jobId: number | null) => void
  allLabel?: string
  placeholder?: string
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = jobs.find((j) => j.id === value)
  const label = selected?.name ?? (value == null && allLabel ? allLabel : placeholder)
  const pick = (id: number | null) => {
    setOpen(false)
    onChange(id)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" role="combobox" aria-expanded={open} aria-label="품질 진단 작업"
          className={cn("h-8 w-64 justify-between font-normal", className)}>
          <span className={cn("truncate", !selected && !(value == null && allLabel) && "text-muted-foreground")}>{label}</span>
          <ChevronsUpDown className="ml-1 size-4 shrink-0 opacity-50" aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-72 p-0" align="start">
        <Command>
          <CommandInput placeholder="작업 이름 검색…" />
          <CommandList>
            <CommandEmpty>맞는 작업이 없습니다.</CommandEmpty>
            <CommandGroup>
              {allLabel && (
                <CommandItem value={`__all__ ${allLabel}`} onSelect={() => pick(null)}>
                  <Check className={cn("mr-1 size-4", value == null ? "opacity-100" : "opacity-0")} aria-hidden />
                  {allLabel}
                </CommandItem>
              )}
              {jobs.map((j) => (
                <CommandItem key={j.id} value={`${j.name} #${j.id}`} onSelect={() => pick(j.id)}>
                  <Check className={cn("mr-1 size-4", value === j.id ? "opacity-100" : "opacity-0")} aria-hidden />
                  <span className="truncate">{j.name}</span>
                  {!j.enabled && <span className="ml-auto text-[11px] text-muted-foreground">사용 안 함</span>}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
