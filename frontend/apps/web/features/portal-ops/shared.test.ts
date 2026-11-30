import { describe, expect, it } from "vitest"

import { bulkMessage, moveItem } from "./shared"

describe("포털 운영 공용 부품(TODO-UI-024)", () => {
  const list = [1, 2, 3, 4].map((id) => ({ id, sort_order: id * 10 }))

  it("moveItem — 옮기고 순서 값을 1부터 다시 매긴다", () => {
    expect(moveItem(list, 0, 2).map((x) => [x.id, x.sort_order])).toEqual([[2, 1], [3, 2], [1, 3], [4, 4]])
    expect(moveItem(list, 3, 2).map((x) => x.id)).toEqual([1, 2, 4, 3])
  })

  it("moveItem — 범위 밖이거나 제자리면 그대로", () => {
    expect(moveItem(list, 0, -1)).toBe(list)
    expect(moveItem(list, 3, 4)).toBe(list)
    expect(moveItem(list, 1, 1)).toBe(list)
  })

  it("bulkMessage — 건너뛴 건 · 알림 보낸 중요 공지를 함께 알린다", () => {
    expect(bulkMessage("게시", 3, [])).toBe("3건을 게시 처리했습니다.")
    expect(bulkMessage("게시", 2, [9], 1)).toBe("2건을 게시 처리했습니다. 이미 없는 1건은 건너뛰었습니다. 중요 공지 1건은 모든 사용자에게 알림을 보냈습니다.")
  })
})
