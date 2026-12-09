#!/usr/bin/env python3
"""Sync testimonial flags and Typeform testimonial snapshots.

The script updates customer.testimonial_status = received for email-matched
testimonial submissions and stores Typeform answer snapshots for the customer
fly-out card.

It never changes accounting tables.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import aiosqlite
import httpx

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))

from app.core.config import PROJECT_ROOT, settings  # noqa: E402
from app.core.operator_rules import rule_strings  # noqa: E402
from app.core.database import _apply_pragmas, _run_migrations  # noqa: E402
from app.repositories.credential_repo import get_credentials  # noqa: E402


BACKUP_DIR = settings.data_dir / "backups"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
TYPEFORM_TITLE_KEYWORDS = ("erfahrung", "testimonial")
SKIP_ANSWER_TITLE_WORDS = rule_strings("testimonial_skip_answer_terms") + (
    "geschenk",
    "gutschein",
    "nächste bestellung",
    "nächsten einkauf",
    "adresse sollen wir dir",
    "daten weitergeben",
)
HUBSPOT_PROPS = (
    "email",
    "erfahrungsbericht",
    "hat_erfahrungsbericht_abgegeben",
    "testimonial_status",
    "testimonial_text",
    "customer_experiences_with_our_products",
    "erfahrungen",
    "typeform___make_com___email",
)
RECEIVED_WORDS = (
    "completed",
    "received",
    "erhalten",
    "abgegeben",
    "geschrieben",
    "submitted",
    "ja",
    "yes",
)


def _backup(db_path: Path) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_DIR / f"fynestra_v2_pre-testimonials_{ts}.db"
    shutil.copy2(db_path, backup)
    return backup


def _load_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _emails_from_obj(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _emails_from_obj(item)
    elif isinstance(value, list):
        for item in value:
            found |= _emails_from_obj(item)
    elif isinstance(value, str):
        found |= {m.group(0).lower() for m in EMAIL_RE.finditer(value)}
    return found


def _answer_value(answer: dict[str, Any]) -> str | None:
    answer_type = str(answer.get("type") or "")
    if answer_type in {"text", "email", "url", "file_url", "phone_number"}:
        return str(answer.get(answer_type) or "").strip() or None
    if answer_type == "number":
        value = answer.get("number")
        return None if value is None else str(value)
    if answer_type == "boolean":
        value = answer.get("boolean")
        if value is None:
            return None
        return "Ja" if bool(value) else "Nein"
    if answer_type == "choice":
        choice = answer.get("choice") or {}
        return str(choice.get("label") or choice.get("other") or "").strip() or None
    if answer_type == "choices":
        choices = answer.get("choices") or {}
        labels = [str(x).strip() for x in choices.get("labels") or [] if str(x).strip()]
        other = str(choices.get("other") or "").strip()
        if other:
            labels.append(other)
        return ", ".join(labels) or None
    if answer_type == "date":
        return str(answer.get("date") or "").strip() or None
    if answer_type == "payment":
        payment = answer.get("payment") or {}
        return str(payment.get("amount") or "").strip() or None
    return None


def _field_maps(form: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    by_id: dict[str, str] = {}
    by_ref: dict[str, str] = {}

    def visit(fields: list[dict[str, Any]]) -> None:
        for field in fields:
            title = " ".join(str(field.get("title") or "").split())
            if title:
                if field.get("id"):
                    by_id[str(field["id"])] = title
                if field.get("ref"):
                    by_ref[str(field["ref"])] = title
            nested = field.get("properties", {}).get("fields") or field.get("fields") or []
            if isinstance(nested, list):
                visit(nested)

    visit(form.get("fields") or [])
    return by_id, by_ref


def _is_display_answer(question: str, value: str | None) -> bool:
    if not value:
        return False
    q = question.lower()
    return not any(word in q for word in SKIP_ANSWER_TITLE_WORDS)


def _typeform_snapshot(form: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    by_id, by_ref = _field_maps(form)
    answers: list[dict[str, str]] = []
    respondent_name: str | None = None
    rating: float | None = None
    summary_text: str | None = None
    source_email = sorted(_emails_from_obj(item.get("answers") or []) | _emails_from_obj(item.get("hidden") or {}))

    for answer in item.get("answers") or []:
        field = answer.get("field") or {}
        field_id = str(field.get("id") or "")
        field_ref = str(field.get("ref") or "")
        question = by_id.get(field_id) or by_ref.get(field_ref) or field_ref or field_id or "Antwort"
        value = _answer_value(answer)
        if not _is_display_answer(question, value):
            continue
        answer_type = str(answer.get("type") or "text")
        answers.append({"question": question, "answer": str(value), "type": answer_type})

        q = question.lower()
        if respondent_name is None and ("nennen" in q or "name" in q) and answer_type == "text":
            respondent_name = str(value)
        if rating is None and answer_type == "number" and ("stern" in q or "bewerte" in q or "rating" in q):
            try:
                rating = float(str(value))
            except ValueError:
                rating = None
        if summary_text is None and answer_type == "text" and len(str(value)) >= 80:
            summary_text = str(value)

    token = str(item.get("token") or item.get("landing_id") or "")
    submitted_at = str(item.get("submitted_at") or item.get("landed_at") or "")[:19] or None
    return {
        "id": f"typeform_{form.get('id')}_{token}",
        "source": "typeform",
        "external_response_id": token,
        "form_id": str(form.get("id") or ""),
        "form_title": str(form.get("title") or ""),
        "submitted_at": submitted_at,
        "email": source_email[0] if source_email else None,
        "respondent_name": respondent_name,
        "rating": rating,
        "summary_text": summary_text,
        "answers_json": json.dumps(answers, ensure_ascii=False),
    }


def _truthy_received(value: Any) -> bool:
    text = str(value or "").strip().lower()
    if not text:
        return False
    if text in ("true", "1"):
        return True
    return any(word in text for word in RECEIVED_WORDS)


def _has_testimonial(props: dict[str, Any]) -> bool:
    text_fields = (
        props.get("testimonial_text"),
        props.get("customer_experiences_with_our_products"),
        props.get("erfahrungen"),
    )
    return (
        any(str(v or "").strip() for v in text_fields)
        or _truthy_received(props.get("erfahrungsbericht"))
        or str(props.get("hat_erfahrungsbericht_abgegeben") or "").strip().lower() == "true"
        or _truthy_received(props.get("testimonial_status"))
    )


def _source_note(source: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    return f"[{today}] {source}"


async def _credentials(db: aiosqlite.Connection, env_file: Path) -> tuple[str | None, str | None]:
    env = _load_env(env_file)
    hubspot = (
        env.get("HUBSPOT_ACCESS_TOKEN")
        or env.get("HUBSPOT_API_TOKEN")
        or env.get("HUBSPOT")
    )
    typeform = (
        env.get("TYPEFORM_API_TOKEN")
        or env.get("TYPEFORM_API_KEY")
        or env.get("TYPEFORM_TOKEN")
    )
    if not hubspot:
        stored = await get_credentials(db, "hubspot")
        hubspot = (stored or {}).get("access_token")
    if not typeform:
        stored = await get_credentials(db, "typeform")
        typeform = (stored or {}).get("api_key")
    return hubspot, typeform


async def _typeform_forms(client: httpx.AsyncClient, token: str) -> list[dict[str, str]]:
    forms: list[dict[str, str]] = []
    page = 1
    headers = {"Authorization": f"Bearer {token}"}
    while True:
        res = await client.get(
            "https://api.typeform.com/forms",
            headers=headers,
            params={"page_size": 200, "page": page},
        )
        res.raise_for_status()
        data = res.json()
        forms.extend(data.get("items") or [])
        if page >= int(data.get("page_count") or 1):
            break
        page += 1
    return [
        {"id": str(f.get("id") or ""), "title": str(f.get("title") or "")}
        for f in forms
        if any(k in str(f.get("title") or "").lower() for k in TYPEFORM_TITLE_KEYWORDS)
    ]


async def _fetch_typeform_data(client: httpx.AsyncClient, token: str) -> tuple[set[str], list[dict[str, Any]], dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}"}
    forms = await _typeform_forms(client, token)
    emails: set[str] = set()
    snapshots: list[dict[str, Any]] = []
    response_count = 0
    by_form: list[dict[str, Any]] = []
    for form in forms:
        form_res = await client.get(f"https://api.typeform.com/forms/{form['id']}", headers=headers)
        form_res.raise_for_status()
        form_detail = form_res.json()
        form_detail["id"] = form["id"]
        form_detail["title"] = form["title"]
        form_count = 0
        params = {"page_size": 1000}
        while True:
            res = await client.get(
                f"https://api.typeform.com/forms/{form['id']}/responses",
                headers=headers,
                params=params,
            )
            res.raise_for_status()
            items = res.json().get("items") or []
            form_count += len(items)
            response_count += len(items)
            for item in items:
                emails |= _emails_from_obj(item.get("answers") or [])
                emails |= _emails_from_obj(item.get("hidden") or {})
                snapshot = _typeform_snapshot(form_detail, item)
                if snapshot["external_response_id"] and json.loads(snapshot["answers_json"]):
                    snapshots.append(snapshot)
            if len(items) < 1000:
                break
            token_after = items[-1].get("token")
            if not token_after:
                break
            params = {"page_size": 1000, "before": token_after}
        by_form.append({"id": form["id"], "title": form["title"], "responses": form_count})
    return emails, snapshots, {"forms": by_form, "responses": response_count}


async def _fetch_hubspot_emails(client: httpx.AsyncClient, token: str) -> tuple[set[str], dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}"}
    testimonial_emails: set[str] = set()
    contacts_seen = 0
    after: str | None = None
    while True:
        params: list[tuple[str, str]] = [("limit", "100"), ("archived", "false")]
        params.extend(("properties", prop) for prop in HUBSPOT_PROPS)
        if after:
            params.append(("after", after))
        res = await client.get(
            "https://api.hubapi.com/crm/v3/objects/contacts",
            headers=headers,
            params=params,
        )
        res.raise_for_status()
        data = res.json()
        for contact in data.get("results") or []:
            contacts_seen += 1
            props = contact.get("properties") or {}
            email = str(props.get("email") or props.get("typeform___make_com___email") or "").strip().lower()
            if not email:
                continue
            if _has_testimonial(props):
                testimonial_emails.add(email)
        after = (data.get("paging") or {}).get("next", {}).get("after")
        if not after:
            break
    return testimonial_emails, {"contacts_seen": contacts_seen}


async def sync(db_path: Path, env_file: Path, write: bool) -> dict[str, Any]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        await _apply_pragmas(db)
        await _run_migrations(db)
        hubspot_token, typeform_token = await _credentials(db, env_file)

    source_errors: dict[str, str] = {}
    typeform_emails: set[str] = set()
    typeform_snapshots: list[dict[str, Any]] = []
    hubspot_testimonial_emails: set[str] = set()
    source_meta: dict[str, Any] = {}

    async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
        if typeform_token:
            try:
                typeform_emails, typeform_snapshots, source_meta["typeform"] = await _fetch_typeform_data(
                    client,
                    typeform_token,
                )
            except httpx.HTTPStatusError as exc:
                source_errors["typeform"] = f"HTTP {exc.response.status_code}"
        else:
            source_errors["typeform"] = "missing_token"

        if hubspot_token:
            try:
                hubspot_testimonial_emails, source_meta["hubspot"] = await _fetch_hubspot_emails(
                    client,
                    hubspot_token,
                )
            except httpx.HTTPStatusError as exc:
                source_errors["hubspot"] = f"HTTP {exc.response.status_code}"
        else:
            source_errors["hubspot"] = "missing_token"

    testimonial_emails = typeform_emails | hubspot_testimonial_emails
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        customer_rows = await (await db.execute(
            """
            SELECT id, lower(trim(email)) AS email, testimonial_status
              FROM customer
             WHERE email IS NOT NULL AND trim(email) != ''
            """
        )).fetchall()
        customer_by_email = {str(r["email"]): r for r in customer_rows}
        testimonial_matches = {
            customer_by_email[email]["id"]: email
            for email in testimonial_emails
            if email in customer_by_email
        }
        testimonial_to_update = {
            cid: email
            for cid, email in testimonial_matches.items()
            if customer_by_email[email]["testimonial_status"] != "received"
        }
        testimonial_snapshots: list[dict[str, Any]] = []
        for snapshot in typeform_snapshots:
            matched_emails = [
                email for email in _emails_from_obj(snapshot)
                if email in customer_by_email
            ]
            for email in matched_emails:
                testimonial_snapshots.append({
                    **snapshot,
                    "customer_id": customer_by_email[email]["id"],
                    "email": email,
                    "id": f"{snapshot['id']}_{customer_by_email[email]['id']}",
                })

    backup = None
    if write:
        backup = _backup(db_path)
        async with aiosqlite.connect(db_path) as db:
            db.row_factory = aiosqlite.Row
            await _apply_pragmas(db)
            await db.execute("BEGIN IMMEDIATE")
            try:
                testimonial_note = _source_note("Erfahrungsbericht via Typeform/HubSpot bestaetigt.")
                for customer_id in testimonial_to_update:
                    await db.execute(
                        """
                        UPDATE customer
                           SET testimonial_status = 'received',
                               notes = CASE
                                 WHEN notes IS NULL OR trim(notes) = '' THEN :note
                                 WHEN instr(notes, :note_body) = 0 THEN notes || char(10) || :note
                                 ELSE notes
                               END,
                               updated_at = datetime('now')
                         WHERE id = :id
                        """,
                        {
                            "id": customer_id,
                            "note": testimonial_note,
                            "note_body": "Erfahrungsbericht via Typeform/HubSpot bestaetigt.",
                        },
                    )
                await db.executemany(
                    """
                    INSERT INTO customer_testimonial_snapshot (
                        id, customer_id, source, external_response_id, form_id, form_title,
                        submitted_at, email, respondent_name, rating, summary_text, answers_json
                    ) VALUES (
                        :id, :customer_id, :source, :external_response_id, :form_id, :form_title,
                        :submitted_at, :email, :respondent_name, :rating, :summary_text, :answers_json
                    )
                    ON CONFLICT(source, external_response_id, customer_id) DO UPDATE SET
                        form_id = excluded.form_id,
                        form_title = excluded.form_title,
                        submitted_at = excluded.submitted_at,
                        email = excluded.email,
                        respondent_name = excluded.respondent_name,
                        rating = excluded.rating,
                        summary_text = excluded.summary_text,
                        answers_json = excluded.answers_json,
                        updated_at = datetime('now')
                    """,
                    testimonial_snapshots,
                )
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    return {
        "write": write,
        "backup": str(backup) if backup else None,
        "source_errors": source_errors,
        "typeform_emails": len(typeform_emails),
        "typeform_snapshots": len(typeform_snapshots),
        "hubspot_testimonial_emails": len(hubspot_testimonial_emails),
        "combined_testimonial_emails": len(testimonial_emails),
        "matched_testimonial_customers": len(testimonial_matches),
        "matched_typeform_snapshots": len(testimonial_snapshots),
        "testimonial_updates": len(testimonial_to_update),
        "sources": source_meta,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=settings.db_path)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(sync(args.db, args.env_file, args.write))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
