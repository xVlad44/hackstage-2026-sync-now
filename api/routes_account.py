"""Demo accounts and rehearsed scenes over HTTP (docs/api-notes/accounts-scenes.md). No sign-in, no session: the
phone keeps the chosen account_id itself."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api import accounts

router = APIRouter()


@router.get("/api/accounts")
def list_accounts() -> dict:
    loaded = accounts.load_accounts()
    return {"accounts": loaded["accounts"], "default_account_id": loaded["default_account_id"],
            "note": accounts.ACCOUNTS_NOTE, "source": loaded["source"], "problems": loaded["problems"]}


@router.get("/api/account")
def get_account(account_id: str | None = None) -> dict:
    found = accounts.find_account(account_id)
    if found is None:
        raise HTTPException(404, f"Contul demonstrativ „{accounts._short(account_id)}” nu există.")
    return found


@router.get("/api/scenes")
def list_scenes() -> dict:
    return accounts.load_scenes()
