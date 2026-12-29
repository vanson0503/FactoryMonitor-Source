import re
from uuid import UUID
from pydantic import BaseModel, Field, field_validator
from client.version import VERSION

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}")


def normalize_name(value: str) -> str:
    value = value.strip()
    if not NAME_PATTERN.fullmatch(value):
        raise ValueError("Tên phải gồm 1–63 chữ ASCII, số, dấu - hoặc _, bắt đầu bằng chữ hoặc số")
    return value


class Registration(BaseModel):
    device_uuid: UUID
    device_name: str
    credential: str = Field(min_length=32, max_length=256)

    @field_validator("device_name")
    @classmethod
    def valid_name(cls, value):
        return normalize_name(value)


class Heartbeat(BaseModel):
    hostname: str = Field(max_length=255)
    reported_ip: str = Field(default="", max_length=64)
    os: str = Field(max_length=128)
    python_version: str = Field(max_length=64)
    agent_version: str = Field(max_length=64)
    agent_platform: str = Field(default="", max_length=80)
    cpu: float = Field(ge=0, le=100)
    ram: float = Field(ge=0, le=100)
    disk: float = Field(ge=0, le=100)
