"""Optional: send the top matches to Telegram so they reach your phone."""
from __future__ import annotations

import os

import httpx

from .models import Job


def telegram(jobs: list[Job], digest_url: str = "") -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    lines = ["New job matches:"]
    for j in jobs[:5]:
        lines.append(f"{j.score} · {j.title} at {j.company}\n{j.url}")
    if digest_url:
        lines.append(f"Full digest: {digest_url}")
    resp = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": "\n\n".join(lines), "disable_web_page_preview": True},
        timeout=20,
    )
    resp.raise_for_status()
    return True
