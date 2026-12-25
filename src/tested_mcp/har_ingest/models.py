"""The saved description of an app's API. Holds shapes and names, never captured values."""
from typing import Any, Literal

from pydantic import BaseModel, Field

JsonSchema = dict[str, Any]


class AuthConfig(BaseModel):
    """Names of the credentials to supply at runtime."""

    header_names: list[str] = Field(default_factory=list)
    cookie_names: list[str] = Field(default_factory=list)


class EndpointSpec(BaseModel):
    name: str
    method: str
    path: str
    kind: Literal["read", "write"]
    kind_source: Literal["inferred", "override"] = "inferred"
    path_params: list[str] = Field(default_factory=list)
    query_schema: JsonSchema | None = None
    request_content_type: str | None = None
    request_schema: JsonSchema | None = None
    response_schema: JsonSchema | None = None
    status_codes: list[int] = Field(default_factory=list)
    sample_count: int


class AppSpec(BaseModel):
    spec_version: int = 1
    name: str
    base_url: str
    auth: AuthConfig = Field(default_factory=AuthConfig)
    static_headers: dict[str, str] = Field(default_factory=dict)
    endpoints: list[EndpointSpec]
