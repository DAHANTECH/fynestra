import pytest
from pydantic import ValidationError

from app.api.routes.budget import BudgetItemBody


def test_budget_item_rejects_derived_kv_pv_labels():
    for label in ['KV/PV (Musterkrankenkasse)', 'Krankenversicherung', 'Pflegeversicherung']:
        with pytest.raises(ValidationError):
            BudgetItemBody(label=label, amount=1214)


def test_budget_item_accepts_editable_private_costs():
    body = BudgetItemBody(label='Miete / Wohnen', amount=1100)

    assert body.label == 'Miete / Wohnen'
    assert body.amount == 1100
