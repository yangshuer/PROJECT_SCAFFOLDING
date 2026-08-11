# -*- coding: utf-8 -*-
# @文件说明: demo_app Todo schemas

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from backend.apps.common.schemas.base import BeijingTimeModel


class TodoCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class TodoUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    done: Optional[bool] = None


class TodoResponse(BeijingTimeModel):
    id: str
    user_id: str
    title: str
    done: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def model_validate_todo(cls, todo) -> "TodoResponse":
        return cls(
            id=str(todo.id),
            user_id=str(todo.user_id),
            title=todo.title,
            done=todo.done,
            created_at=todo.created_at,
            updated_at=todo.updated_at,
        )
