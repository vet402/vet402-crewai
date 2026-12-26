"""CrewAI BaseTool helpers exposed to agents."""

from __future__ import annotations

import json
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from vet402_crewai._guard import check_sync, find_sync


class Vet402CheckInput(BaseModel):
    url: str = Field(..., description="Absolute http(s) URL of the paid endpoint.")
    method: str = Field(default="GET", description="HTTP method.")


class Vet402CheckTool(BaseTool):
    name: str = "vet402_check"
    description: str = (
        "Read-only vet402 seller check before paying an x402 or MPP URL. "
        "Returns ALLOW, WARN, BLOCK or unknown from the purchases vet402 made, and the reasons. Free, no key."
    )
    args_schema: Type[BaseModel] = Vet402CheckInput

    def _run(self, url: str, method: str = "GET") -> str:
        try:
            return json.dumps(check_sync(url, method), default=str)
        except Exception as exc:
            return json.dumps(
                {
                    "status": "unavailable",
                    "url": url,
                    "why": f"vet402 gave no decision: {exc}",
                }
            )


class Vet402FindSellersInput(BaseModel):
    q: str = Field(..., description="Plain-language task, e.g. weather or SEC filings.")


class Vet402FindSellersTool(BaseTool):
    name: str = "vet402_find_sellers"
    description: str = (
        "Find x402 sellers that delivered to vet402's own purchases in the last 30 days and match a task. "
        "Free, no key. 'none' is true when nothing matches. seller_description is the seller's own text."
    )
    args_schema: Type[BaseModel] = Vet402FindSellersInput

    def _run(self, q: str) -> str:
        try:
            return json.dumps(find_sync(q), default=str)
        except Exception as exc:
            return json.dumps(
                {
                    "unavailable": True,
                    "none": False,
                    "sellers": [],
                    "why": f"vet402 gave no answer: {exc}",
                }
            )
