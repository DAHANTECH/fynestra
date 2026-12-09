from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from app.core.config import settings

MAX_RECEIPT_UPLOAD_BYTES = 20 * 1024 * 1024
SAFE_FILENAME = re.compile(r'[^A-Za-z0-9._-]')
ALLOWED_RECEIPT_TYPES = {
    'application/pdf': '.pdf',
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/webp': '.webp',
}


def receipt_inbox_dir() -> Path:
    path = settings.db_path.parent / 'receipt-inbox'
    path.mkdir(parents=True, exist_ok=True)
    return path


def clean_filename(filename: str) -> str:
    name = Path(filename or 'beleg').name.strip() or 'beleg'
    return SAFE_FILENAME.sub('_', name)[:120]


def detect_receipt_type(body: bytes, content_type: str) -> tuple[str, str]:
    ctype = content_type.split(';', 1)[0].strip().lower()
    detected: tuple[str, str] | None = None
    if body.startswith(b'%PDF-'):
        detected = ('application/pdf', '.pdf')
    elif body.startswith(b'\x89PNG\r\n\x1a\n'):
        detected = ('image/png', '.png')
    elif body.startswith(b'\xff\xd8\xff'):
        detected = ('image/jpeg', '.jpg')
    elif body.startswith(b'RIFF') and body[8:12] == b'WEBP':
        detected = ('image/webp', '.webp')
    if detected and (not ctype or ctype == 'application/octet-stream' or ctype == detected[0]):
        return detected
    if detected and ctype in ALLOWED_RECEIPT_TYPES:
        raise ValueError('Dateityp passt nicht zum Inhalt')
    raise ValueError('Nur PDF, PNG, JPG oder WebP werden akzeptiert')


def receipt_content_sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def stored_receipt_filename(original_path: str, original_filename: str, ext: str) -> str:
    path_hint = original_path.strip() or original_filename.strip() or 'beleg'
    stem = SAFE_FILENAME.sub('_', Path(path_hint).stem)[:64].strip('._') or 'beleg'
    return f'{uuid.uuid4().hex[:10]}_{stem}{ext}'
