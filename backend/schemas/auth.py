"""Authentication, profile, and automated evaluation token schemas."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from backend.models.entities import DietType


def normalize_allergens(values: Optional[List[str]]) -> List[str]:
    if not values:
        return []
    cleaned: List[str] = []
    for item in values:
        token = str(item).strip().lower().replace("-", "_").replace(" ", "_")
        # Normalize plural peanut/egg/nut aliases cleanly
        if token == "peanuts":
            token = "peanut"
        elif token in {"tree_nuts", "treenut", "treenuts", "nuts"}:
            token = "tree_nut"
        elif token == "eggs":
            token = "egg"
        if token and token not in cleaned:
            cleaned.append(token)
    return cleaned


class ProfileFields(BaseModel):
    @field_validator("name", "city", "address", mode="before", check_fields=False)
    @classmethod
    def strip_fields(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("city", check_fields=False)
    @classmethod
    def supported_city(cls, value):
        from backend.models.entities import SUPPORTED_CITIES
        if value is not None and value not in SUPPORTED_CITIES:
            raise ValueError("Choose a supported delivery city.")
        return value


class UserRegisterRequest(ProfileFields):
    @field_validator("password")
    @classmethod
    def password_bytes(cls, value):
        if len(value.encode()) > 72:
            raise ValueError("Password exceeds 72 bytes.")
        return value

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    address: str = Field(default="Central City Road", min_length=3, max_length=240)
    city: str = Field(default="Bengaluru", min_length=2, max_length=60)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    diet: DietType = DietType.VEG
    allergens: List[str] = Field(default_factory=list, max_length=20)
    default_budget: Optional[float] = Field(default=600.0, gt=0, le=100000)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Optional[List[str]]) -> List[str]:
        return normalize_allergens(v)


class UserLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class UserProfileUpdateRequest(ProfileFields):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    address: Optional[str] = Field(default=None, min_length=3, max_length=240)
    city: Optional[str] = Field(default=None, min_length=2, max_length=60)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    diet: Optional[DietType] = None
    allergens: Optional[List[str]] = Field(default=None, max_length=20)
    default_budget: Optional[float] = Field(default=None, gt=0, le=100000)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        return normalize_allergens(v)


class UserProfileResponse(BaseModel):
    id: str
    name: str
    email: str
    address: str
    city: str
    lat: float
    lng: float
    diet: DietType
    allergens: List[str]
    default_budget: Optional[float]
    is_eval_user: bool = False


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfileResponse


class EvalTokenRequest(BaseModel):
    """Mandatory automated evaluation token request contract."""

    model_config = ConfigDict(extra="forbid")

    diet: DietType = DietType.VEG
    allergens: List[str] = Field(default_factory=list, max_length=20)
    city: str = Field(default="Hyderabad", min_length=2, max_length=60)
    budget: Optional[float] = Field(default=500.0, gt=0, le=100000)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v: Optional[List[str]]) -> List[str]:
        return normalize_allergens(v)


class EvalTokenResponse(BaseModel):
    """Exact required response shape for POST /api/eval/token."""

    token: str
