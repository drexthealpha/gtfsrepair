"""invalid_currency_amount: writes the amount with the decimals ISO 4217 gives the currency."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from gtfsrepair.repairs.base import Cell, Outcome, RepairContext

CODE = "invalid_currency_amount"
NO_DECIMALS = frozenset(
    [
        "BIF",
        "CLP",
        "DJF",
        "GNF",
        "ISK",
        "JPY",
        "KMF",
        "KRW",
        "PYG",
        "RWF",
        "UGX",
        "UYI",
        "VND",
        "VUV",
        "XAF",
        "XOF",
        "XPF",
    ]
)
THREE_DECIMALS = frozenset(["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"])
FIELDS = (("fare_products.txt", "fare_product_id", "amount", "currency"),)


def decimals_of(currency: str) -> int:
    """Return the ISO 4217 number of decimals."""
    if currency in NO_DECIMALS:
        return 0
    return 3 if currency in THREE_DECIMALS else 2


def repair(context: RepairContext) -> Outcome:
    """Rewrite amounts that keep their exact value; list the others."""
    outcome = Outcome()
    for file, key_name, amount_name, currency_name in FIELDS:
        rows = context.table(file, key_name, amount_name, currency_name)
        for row, (key, amount, currency) in rows:
            _repair_amount(outcome, Cell(file, row, {key_name: key}, amount_name), amount, currency)
    return outcome


def _repair_amount(outcome: Outcome, cell: Cell, amount: str, currency: str) -> None:
    places = decimals_of(currency)
    if not amount or len(amount.partition(".")[2]) == places:
        return
    try:
        value = Decimal(amount)
    except InvalidOperation:
        outcome.ask_agency(cell, amount, CODE, "The amount is not a number.")
        return
    exact = value.quantize(Decimal(1).scaleb(-places))
    if exact != value:
        reason = f"{amount} {currency} has more decimals than the currency allows."
        outcome.ask_agency(cell, amount, CODE, reason, [str(exact)])
        return
    evidence = f"same value; ISO 4217 gives {currency} {places} decimals"
    outcome.set_cell(cell, (amount, f"{exact:f}"), CODE, evidence)
