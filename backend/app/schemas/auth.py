import re
import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, field_validator, model_validator


class RegisterRequest(BaseModel):
    email: EmailStr | None = None
    phone: str | None = None
    password: str
    consent: bool

    @field_validator("consent")
    @classmethod
    def consent_required(cls, v: bool) -> bool:
        if not v:
            raise ValueError("consent is required")
        return v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("password must be at least 8 characters")
        return v

    @field_validator("phone")
    @classmethod
    def phone_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        normalized = re.sub(r"\s+", "", v)
        if not re.fullmatch(r"\+?[0-9]{8,15}", normalized):
            raise ValueError("phone must be 8-15 digits, optional leading +")
        return normalized

    @model_validator(mode="after")
    def one_identifier_required(self) -> "RegisterRequest":
        if bool(self.email) == bool(self.phone):
            raise ValueError("provide exactly one identifier: email or phone")
        return self


class LoginRequest(BaseModel):
    email: EmailStr | None = None
    phone: str | None = None
    password: str

    @field_validator("phone")
    @classmethod
    def phone_format(cls, v: str | None) -> str | None:
        if v is None:
            return None
        normalized = re.sub(r"\s+", "", v)
        if not re.fullmatch(r"\+?[0-9]{8,15}", normalized):
            raise ValueError("phone must be 8-15 digits, optional leading +")
        return normalized

    @model_validator(mode="after")
    def one_identifier_required(self) -> "LoginRequest":
        if bool(self.email) == bool(self.phone):
            raise ValueError("provide exactly one identifier: email or phone")
        return self


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AuthEmailConfirmationCapabilities(BaseModel):
    enabled: bool
    required_before_login: bool
    delivery: Literal["supabase_link", "local_otp", "none"]
    resend_endpoint: str | None = None
    verify_endpoint: str | None = None


class AuthPasswordResetCapabilities(BaseModel):
    enabled: bool
    delivery: Literal["supabase_link", "local_otp", "none"]
    request_endpoint: str | None = None
    complete_endpoint: str | None = None


class AuthTokenCapabilities(BaseModel):
    token_type: str = "bearer"
    access_expires_in: int
    refresh_expires_in_days: int


class AuthCapabilitiesResponse(BaseModel):
    provider: Literal["local", "supabase"]
    local_auth_enabled: bool
    identifiers: list[Literal["email", "phone"]]
    password_login_enabled: bool
    registration_enabled: bool
    email_confirmation: AuthEmailConfirmationCapabilities
    password_reset: AuthPasswordResetCapabilities
    token: AuthTokenCapabilities


class RefreshRequest(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str | None
    phone: str | None
    role: str
    trust_score: float
    email_verified: bool = False
    phone_verified: bool = False

    model_config = {"from_attributes": True}

    @classmethod
    def model_validate(cls, obj, **kwargs):
        data = super().model_validate(obj, **kwargs)
        data.email_verified = getattr(obj, "email_verified_at", None) is not None
        data.phone_verified = getattr(obj, "phone_verified_at", None) is not None
        return data


class SendOtpRequest(BaseModel):
    """Demande d'envoi d'un code OTP."""
    email: EmailStr | None = None
    phone: str | None = None
    otp_type: Literal["email_verify", "phone_verify", "password_reset"] = "email_verify"

    @model_validator(mode="after")
    def one_identifier_required(self) -> "SendOtpRequest":
        if not self.email and not self.phone:
            raise ValueError("email ou phone requis")
        return self


class VerifyOtpRequest(BaseModel):
    """Soumission d'un code OTP reçu."""
    email: EmailStr | None = None
    phone: str | None = None
    code: str
    otp_type: Literal["email_verify", "phone_verify", "password_reset"] = "email_verify"

    @model_validator(mode="after")
    def one_identifier_required(self) -> "VerifyOtpRequest":
        if not self.email and not self.phone:
            raise ValueError("email ou phone requis")
        return self


class ResetPasswordRequest(BaseModel):
    """Changement de mot de passe après vérification OTP."""
    email: EmailStr | None = None
    phone: str | None = None
    code: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Le mot de passe doit contenir au moins 8 caractères")
        return v

    @model_validator(mode="after")
    def one_identifier_required(self) -> "ResetPasswordRequest":
        if not self.email and not self.phone:
            raise ValueError("email ou phone requis")
        return self
