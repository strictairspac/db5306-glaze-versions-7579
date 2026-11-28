from typing import Any

from pydantic import BaseModel, Field


class LoginForm(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=128)


class CaseForm(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    payload: dict[str, Any]


class ReviewForm(BaseModel):
    note: str = Field(min_length=1, max_length=500)


class SealForm(BaseModel):
    formula_id: str = Field(min_length=1, max_length=64)
    commit_seq: int = Field(ge=0, le=2**53 - 1)
    reason: str = Field(min_length=1, max_length=500)


class DigestForm(BaseModel):
    digest: str = Field(min_length=1, max_length=64)
