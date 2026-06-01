from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    email: str
    password: str


class UserLogin(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ExtractRequest(BaseModel):
    folder_path: str
    password: Optional[str] = None
    account_hint: Optional[str] = None


class ExtractSummary(BaseModel):
    processed: int = 0
    skipped: int = 0
    statements: List[str] = []
    alerts: int = 0
    errors: List[dict] = []


class MonthlyPoint(BaseModel):
    month: str = Field(..., description="YYYY-MM")
    debit: float
    credit: float
    net: float


class MonthlyAnalytics(BaseModel):
    account_id: str
    points: List[MonthlyPoint]
    missing_months: List[str]
    earliest_date: Optional[str] = None
    latest_date: Optional[str] = None


class LabelRuleCreate(BaseModel):
    pattern: str
    category: str


class TxnLabelCreate(BaseModel):
    txn_key: str
    category: str
    note: Optional[str] = None


class LocalSettingsUpdate(BaseModel):
    folder_path: Optional[str] = None
    account_number: Optional[str] = None
    customer_id: Optional[str] = None
    account_hint: Optional[str] = None
    extra_passwords: Optional[List[str]] = None


class CounterpartyAliasCreate(BaseModel):
    pattern: str
    canonical: str
    bucket_id: Optional[str] = None
    kind: Optional[str] = None


class CounterpartyAliasBulkCreate(BaseModel):
    canonical: str
    patterns: List[str]
    bucket_id: Optional[str] = None
    kind: Optional[str] = None


class BucketCreate(BaseModel):
    bucket_key: str
    label: Optional[str] = None


class EntityCreate(BaseModel):
    canonical_name: str
    bucket_id: Optional[str] = None
    kind: str = "unknown"


class TransactionGroupCreate(BaseModel):
    name: str


class TransactionGroupMembersCreate(BaseModel):
    txn_keys: List[str]
