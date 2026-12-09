from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from datetime import date
from typing import Optional, Literal
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.company_profile_repo import fetch_company_profile, update_company_profile

router = APIRouter(tags=['company-profile'])


class UstJahresregel(BaseModel):
    jahr: int = Field(ge=1900, le=9998)
    ab_monat: Literal[1, 4, 7, 10] = 1
    ust_rhythm: Literal['m', 'q', 'n']
    dauerfristverlaengerung_aktiv: Literal[0, 1]


class UstEinzelfrist(BaseModel):
    periode: str = Field(pattern=r'^\d{4}-(Q[1-4]|0[1-9]|1[0-2])$')
    datum: date


class UstFristen(BaseModel):
    jahre: list[UstJahresregel] = Field(default_factory=list)
    fristen: list[UstEinzelfrist] = Field(default_factory=list)

    @model_validator(mode='after')
    def eindeutige_regeln(self):
        keys = [(r.jahr, r.ab_monat) for r in self.jahre]
        if len(keys) != len(set(keys)):
            raise ValueError('Je Jahr und Startmonat ist nur eine UVA-Regel erlaubt.')
        periods = [r.periode for r in self.fristen]
        if len(periods) != len(set(periods)):
            raise ValueError('Je Periode ist nur eine Fristverlängerung erlaubt.')
        return self


class CompanyProfileUpdate(BaseModel):
    # Alle optional: partielles Update von Stammdaten und UVA-Fristen.
    ust_rhythm: Optional[Literal['m', 'q', 'n', 'kleinunternehmer']] = None
    dauerfristverlaengerung_aktiv: Optional[Literal[0, 1]] = None
    ust_fristen: Optional[UstFristen] = None
    company_name: Optional[str] = None
    inhaber: Optional[str] = None
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    land: Optional[str] = None
    email: Optional[str] = None
    telefon: Optional[str] = None
    website: Optional[str] = None
    iban: Optional[str] = None
    bic: Optional[str] = None
    bank_name: Optional[str] = None
    logo_path: Optional[str] = None
    paypal_me_handle: Optional[str] = None
    invoice_mail_subject_template: Optional[str] = None
    invoice_mail_body_template: Optional[str] = None
    invoice_mail_signature: Optional[str] = None
    datev_email_eingangsrechnung: Optional[str] = None
    datev_email_ausgangsrechnung: Optional[str] = None
    datev_email_sonstige: Optional[str] = None
    legal_form: Optional[str] = None
    st_nr_de: Optional[str] = None
    ust_idnr: Optional[str] = None
    st_nr_at: Optional[str] = None
    finanzamt_nr: Optional[str] = None
    bundesland: Optional[str] = None
    ust_idnr_at: Optional[str] = None
    finanzamt_name: Optional[str] = None
    oss_kassenzeichen: Optional[str] = None
    steuerberater_de_name: Optional[str] = None
    steuerberater_de_email: Optional[str] = None
    steuerberater_de_anrede: Optional[str] = None
    steuerberater_at_name: Optional[str] = None
    steuerberater_at_email: Optional[str] = None
    steuerberater_at_cc: Optional[str] = None
    steuerberater_at_anrede: Optional[str] = None

    @model_validator(mode='after')
    def pflichtfelder_nicht_leeren(self):
        for key in ('ust_rhythm', 'dauerfristverlaengerung_aktiv'):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f'{key} darf nicht leer sein.')
        return self

    # Gewerbesteuer-Hebesatz der Betriebsstaette in Prozent (REAL, z.B. 410.0 = Berlin). Bewusst der
    # einzige editierbare GewSt-Wert (C1: Hebesatz-Dropdown im
    # Break-Even-Modul) - gewst_active und die uebrige Steuerlogik bleiben gesperrt (Repo-Whitelist).
    # Sanity-Grenzen 0..1000 % als Garbage-Schutz (gesetzliches Minimum 200 %, real bis ~600 %).
    gewst_hebesatz: Optional[float] = Field(default=None, ge=0, le=1000)


@router.get('/company-profile')
async def get_company_profile(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    profile = await fetch_company_profile(v2_db)
    return {'profile': profile}


@router.put('/company-profile')
async def put_company_profile(
    body: CompanyProfileUpdate,
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    # exclude_unset: nur tatsaechlich gesendete Felder anfassen (echtes Partial-Update).
    fields = body.model_dump(exclude_unset=True, mode='json')
    profile = await update_company_profile(v2_db, fields)
    return {'profile': profile}
