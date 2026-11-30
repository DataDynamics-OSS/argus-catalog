"use client"

import { usePathname, useRouter } from "next/navigation"
import { Compass } from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { Tip } from "@/components/tip"
import { toast } from "@/lib/notify"
import { runTour } from "./run-tour"
import { markTourSeen, setPendingTour } from "./seen"
import { tourMenu, type TourMenuEntry } from "./tours"
import { useTourAccess } from "./use-tour-access"

/** 헤더의 Tour 아이콘(`?` 왼쪽) — 지금 화면 · 다른 화면의 기능별 투어를 고른다 (TODO-UI-001). */
export function TourButton() {
  const pathname = usePathname() ?? ""
  const router = useRouter()
  const { access, ready, username } = useTourAccess()
  const entries = ready ? tourMenu(pathname, access) : []

  const start = async (entry: TourMenuEntry) => {
    const { tour } = entry
    if (entry.here) {
      const started = await runTour(tour, access, { onFinish: () => username && markTourSeen(username, tour.id) })
      if (!started) toast.info("이 화면에서 안내할 항목이 없습니다.")
      return
    }
    if (tour.href) {
      setPendingTour(tour.id)
      router.push(tour.href)
    }
  }

  const here = entries.filter((e) => e.here)
  const others = entries.filter((e) => !e.here)

  return (
    <DropdownMenu>
      <Tip label="화면 둘러보기(투어)">
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" className="h-9 w-9" aria-label="화면 둘러보기(투어)" data-tour="tour">
            <Compass className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
      </Tip>
      <DropdownMenuContent align="end" className="w-72">
        {!ready ? (
          <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">불러오는 중…</DropdownMenuLabel>
        ) : (
          <>
            {here.length > 0 && (
              <>
                <DropdownMenuLabel className="text-xs text-muted-foreground">이 화면</DropdownMenuLabel>
                {here.map((e) => <TourItem key={e.tour.id} entry={e} onSelect={start} />)}
              </>
            )}
            {others.length > 0 && (
              <>
                {here.length > 0 && <DropdownMenuSeparator />}
                <DropdownMenuLabel className="text-xs text-muted-foreground">다른 화면</DropdownMenuLabel>
                {others.map((e) => <TourItem key={e.tour.id} entry={e} onSelect={start} />)}
              </>
            )}
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function TourItem({ entry, onSelect }: { entry: TourMenuEntry; onSelect: (e: TourMenuEntry) => void }) {
  const disabled = !entry.here && !entry.canNavigate
  return (
    <DropdownMenuItem
      disabled={disabled}
      onSelect={() => { if (!disabled) void onSelect(entry) }}
      className="flex-col items-start gap-0.5"
    >
      <span className="text-sm">{entry.tour.title}</span>
      <span className="text-xs text-muted-foreground">
        {disabled && entry.tour.startHint ? entry.tour.startHint : entry.tour.summary}
      </span>
    </DropdownMenuItem>
  )
}
