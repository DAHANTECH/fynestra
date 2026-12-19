import asyncio
import importlib
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.services.datensicherung.app_ablauf import vorgemerkte_ausfuehren
from app.api.routes.datensicherung import router as datensicherung_router
from app.core.config import settings
from app.core.database import init_db
from app.api.routes.erste_schritte import router as erste_schritte_router
from app.api.routes.health import router as health_router
from app.api.routes.overview import router as overview_router
from app.api.routes.vendors import router as vendors_router
from app.api.routes.bookings import router as bookings_router
from app.api.routes.categories import router as categories_router
from app.api.routes.receipts import router as receipts_router
from app.api.routes.expenses import router as expenses_router
from app.api.routes.customers import router as customers_router
from app.api.routes.tax_report import router as tax_report_router
from app.api.routes.company_profile import router as company_profile_router
from app.api.routes.integrations import router as integrations_router
from app.api.routes.settings_custom import router as settings_custom_router
from app.api.routes.classification import router as classification_router
from app.api.routes.documents import router as documents_router
from app.api.routes.tax_filing import router as tax_filing_router
from app.api.routes.tax_package import router as tax_package_router
from app.api.routes.ustva_protokoll import router as ustva_protokoll_router
from app.api.routes.tax_package_klaerung import router as tax_package_klaerung_router
from app.api.routes.ustva_paritaet import router as ustva_paritaet_router
from app.api.routes.steuerpaket_generator import router as steuerpaket_generator_router
from app.api.routes.steuerpaket import router as steuerpaket_router
from app.api.routes.budget import router as budget_router
from app.api.routes.breakeven import router as breakeven_router
from app.api.routes.invoices import router as invoices_router
from app.api.routes.finance_cockpit import router as finance_cockpit_router
from app.api.routes.jahresendrechner import router as jahresendrechner_router
from app.api.routes.modules import router as modules_router
from app.api.routes.kundenansicht import router as kundenansicht_router
from app.api.routes.eigene_rechnungen import router as eigene_rechnungen_router
from app.core.modules import inaktive_praefixe, melde_stoerung

# Router, die zu EINEM Modul gehören und gekapselt geladen werden (Task #31,
# offene Hälfte von Gate 4). Die 21 Router darüber gehören zum gewachsenen Kern:
# fällt einer aus, ist die Anwendung ohnehin unbrauchbar, und ein stiller
# Weiterstart mit halber Anwendung wäre schlimmer als ein klarer Abbruch.
#
# Für Modul-Router gilt das Gegenteil. Würde ihr Import auf Modulebene stehen,
# nähme ein einziger Fehler darin den gesamten Prozess mit - samt /api/modules,
# also samt der Schaltfläche, mit der man das defekte Modul abschalten könnte.
# Genau diese Sackgasse soll Gate 4 ausschliessen.
_MODUL_ROUTER: tuple[tuple[str, str], ...] = (
    ('belegpruefung', 'app.api.routes.belegpruefung'),
    ('fahrten', 'app.api.routes.fahrten'),
    ('einnahmen-klaerung', 'app.api.routes.einnahmen_klaerung'),
    ('tax-calendar', 'app.api.routes.fristen_quelle'),
)


def _lade_modul_router() -> list[tuple[str, object]]:
    """Modul-Router einzeln laden. Ein Fehler kostet nur dieses eine Modul."""
    geladen: list[tuple[str, object]] = []
    for modul_id, pfad in _MODUL_ROUTER:
        try:
            geladen.append((modul_id, importlib.import_module(pfad).router))
        except Exception as fehler:  # noqa: BLE001 - hier ist Breite der Zweck
            # Kein raise: die Anwendung startet ohne dieses Modul weiter.
            logging.getLogger(__name__).exception(
                'Modul-Router %s konnte nicht geladen werden - Modul bleibt ohne '
                'Schnittstelle, die Anwendung startet weiter', modul_id,
            )
            melde_stoerung(modul_id, f'{type(fehler).__name__}: {fehler}')
    return geladen

_LOCAL_ORIGINS = [
    'http://localhost:5174',
    'http://127.0.0.1:5174',
    'http://localhost:5173',   # altes Frontend noch aktiv
    'http://127.0.0.1:5173',
]


async def _eigene_rechnungen_übergeben() -> None:
    """Übergabedatei der eigenen Rechnungen an den Generator beim Start neu schreiben (holt eine
    nach einem Fehler ausgefallene Übergabe nach). Nur im Echtbetrieb mit Generator."""
    from app.services.eigene_rechnung_export import export_aktiv, schreibe_export_sicher
    if not export_aktiv():
        return
    import aiosqlite
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        await schreibe_export_sicher(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(vorgemerkte_ausfuehren, settings.data_dir)
    await init_db()
    await _eigene_rechnungen_übergeben()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title='Fynestra API v2',
        version='0.1.0',
        lifespan=lifespan,
        # Unter /api, damit der Webserver im Docker-Betrieb sie mit durchreicht
        # (http://127.0.0.1:8080/api/docs). Siehe docs/API.md.
        docs_url='/api/docs' if settings.app_env != 'live' else None,
        openapi_url='/api/openapi.json' if settings.app_env != 'live' else None,
        redoc_url=None,
    )

    # Sperre für abgeschaltete Module. Bewusst VOR der CORS-Middleware
    # registriert: Starlette stellt die zuletzt hinzugefügte Middleware nach
    # außen, also umschließt CORS diese hier und auch die 404-Antwort trägt
    # die CORS-Header. Andersherum liefe der Browser bei jedem gesperrten Modul
    # in einen CORS-Fehler statt in ein sauberes 404.
    @app.middleware('http')
    async def _modul_sperre(request: Request, call_next):
        pfad = request.url.path
        if pfad.startswith('/api/'):
            rest = pfad[len('/api'):]
            for praefix in inaktive_praefixe():
                # Auf Segmentgrenze prüfen, sonst würde '/tax-package' auch
                # '/tax-package-runs' sperren (anderes, eventuell aktives Modul).
                if rest == praefix or rest.startswith(praefix + '/'):
                    return JSONResponse(
                        status_code=404,
                        content={'detail': 'Modul ist in dieser Instanz abgeschaltet'},
                    )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_LOCAL_ORIGINS,
        allow_credentials=False,
        allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
        allow_headers=['Content-Type'],
    )

    app.include_router(erste_schritte_router, prefix='/api')
    app.state.local_origins = tuple(_LOCAL_ORIGINS)
    app.include_router(datensicherung_router, prefix='/api')
    app.include_router(health_router)
    app.include_router(overview_router, prefix='/api')
    app.include_router(vendors_router, prefix='/api')
    app.include_router(bookings_router, prefix='/api')
    app.include_router(categories_router, prefix='/api')
    app.include_router(receipts_router, prefix='/api')
    app.include_router(expenses_router, prefix='/api')
    app.include_router(customers_router, prefix='/api')
    app.include_router(tax_report_router, prefix='/api')
    app.include_router(company_profile_router, prefix='/api')
    app.include_router(integrations_router, prefix='/api')
    app.include_router(settings_custom_router, prefix='/api')
    app.include_router(classification_router, prefix='/api')
    app.include_router(documents_router, prefix='/api')
    app.include_router(tax_filing_router, prefix='/api')
    app.include_router(tax_package_router, prefix='/api')
    app.include_router(ustva_protokoll_router, prefix='/api')
    app.include_router(tax_package_klaerung_router, prefix='/api')
    app.include_router(steuerpaket_router, prefix='/api')
    app.include_router(ustva_paritaet_router, prefix='/api')
    app.include_router(steuerpaket_generator_router, prefix='/api')
    app.include_router(budget_router, prefix='/api')
    app.include_router(breakeven_router, prefix='/api')
    app.include_router(invoices_router, prefix='/api')
    app.include_router(finance_cockpit_router, prefix='/api')
    app.include_router(jahresendrechner_router, prefix='/api')
    app.include_router(modules_router, prefix='/api')
    app.include_router(kundenansicht_router, prefix='/api')
    app.include_router(eigene_rechnungen_router, prefix='/api')

    # Modul-Router zuletzt und einzeln - auch das Registrieren kann werfen.
    for modul_id, modul_router in _lade_modul_router():
        try:
            app.include_router(modul_router, prefix='/api')
        except Exception as fehler:  # noqa: BLE001 - siehe _lade_modul_router
            logging.getLogger(__name__).exception(
                'Modul-Router %s konnte nicht registriert werden', modul_id,
            )
            melde_stoerung(modul_id, f'{type(fehler).__name__}: {fehler}')

    # Validierungsfehler sanitisieren: NIE den Eingabewert zurueckspiegeln. Sonst
    # koennte z.B. ein an /integrations falsch benannter api_key (Secret) im 422-JSON
    # landen und ins Frontend/Log gelangen. Wir behalten nur loc/msg/type.
    @app.exception_handler(RequestValidationError)
    async def _sanitized_validation_handler(_request: Request, exc: RequestValidationError):
        safe = [
            {'loc': e.get('loc'), 'msg': e.get('msg'), 'type': e.get('type')}
            for e in exc.errors()
        ]
        return JSONResponse(status_code=422, content={'detail': safe})

    return app


app = create_app()
