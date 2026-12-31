"""Stateless, public synthetic NEWS2 sandbox. It never reads or writes patient records."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ambulance_rules import preview

router = APIRouter(tags=["ambulance demo"])


class DemoVitals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hr: int = Field(78, ge=30, le=220)
    spo2: int = Field(98, ge=50, le=100)
    sbp: int = Field(120, ge=40, le=260)
    dbp: int = Field(75, ge=20, le=180)
    rr: int = Field(16, ge=4, le=60)
    temp_c: float = Field(37, ge=30, le=43)
    consciousness: Literal["A", "C", "V", "P", "U"] = "A"
    on_oxygen: bool = False


@router.post("/ambulance/demo/evaluate")
def evaluate_demo(body: DemoVitals):
    return preview(body.model_dump())
