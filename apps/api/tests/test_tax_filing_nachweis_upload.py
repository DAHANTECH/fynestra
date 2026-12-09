import pytest
from fastapi import HTTPException

from app.api.routes.tax_filing import _detect_type


def test_nachweis_detect_type_rejects_allowed_header_with_invalid_magic():
    with pytest.raises(HTTPException) as exc:
        _detect_type(b'not a png', 'image/png')

    assert exc.value.status_code == 415


def test_nachweis_detect_type_accepts_matching_magic_and_header():
    assert _detect_type(b'\x89PNG\r\n\x1a\nrest', 'image/png') == ('image/png', '.png')
    assert _detect_type(b'%PDF-1.7 rest', 'application/pdf') == ('application/pdf', '.pdf')


def test_nachweis_detect_type_accepts_generic_octet_stream_with_valid_magic():
    assert _detect_type(b'%PDF-1.7 rest', 'application/octet-stream') == ('application/pdf', '.pdf')
