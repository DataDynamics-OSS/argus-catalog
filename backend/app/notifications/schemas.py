# SPDX-License-Identifier: Apache-2.0
"""내 알림 API 스키마."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserNotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    link: str | None = None
    actor: str | None = None
    created_at: datetime | None = None
    read_at: datetime | None = None


class UserNotificationPage(BaseModel):
    items: list[UserNotificationResponse]
    unread: int


class MarkedRead(BaseModel):
    updated: int
    unread: int
