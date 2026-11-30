"""Monetary impact for a single reconciliation exception.

Formulas use the line inputs that already caused the exception. They do not
read other invoices, and they do not invent a currency.

Price mismatch
    ``abs(billed unit price - PO unit price) * invoiced quantity``
    Inputs: PO line unit price, invoice line unit price, invoice line quantity.
    Currency: the purchase-order currency when it is a 3-letter code and equal
    to the invoice currency.

Quantity mismatch
    ``abs(disputed quantity difference) * PO unit price``
    Inputs: the two quantities compared by that rule, and the PO line unit price.
    The three quantity rules each keep their own difference. They are not netted.
    Currency: same shared-currency rule as price.

Tax mismatch
    ``abs(invoice tax rate - PO tax rate) * (invoiced quantity * PO unit price)``
    Stored tax rates are fractions (``0.18`` means 18 percent). The difference
    is not divided by 100 again. The base is this invoice line's quantity times
    the PO unit price, so a separate price mismatch is not folded into the tax
    amount.
    Currency: same shared-currency rule as price.

Impact stays null when a required price, quantity, or rate is missing, when a
quantity or price is negative, when the currencies differ or are blank, or when
the exception type has no defensible monetary formula. A calculated zero is
stored as zero. Unknown impact is never replaced with zero.

Currency equality is exact after surrounding whitespace is removed. Codes are
not case-folded and are not rewritten. ``usd`` matches ``usd`` and does not
match ``USD``. Manual purchase-order and invoice requests accept any
3-character string. Promotion uppercases a candidate before insert. Historical
invoice and impact rows are left as stored, so a later case fold cannot change
an amount that was previously null.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_MONEY = Decimal("0.0001")


def _money(value: Decimal) -> Decimal:
    return value.quantize(_MONEY, rounding=ROUND_HALF_UP)


def shared_currency(
    purchase_order_currency: str | None,
    invoice_currency: str | None,
) -> str | None:
    """Return the currency only when both documents already agree on it."""
    if purchase_order_currency is None or invoice_currency is None:
        return None
    left = purchase_order_currency.strip()
    right = invoice_currency.strip()
    if len(left) != 3 or len(right) != 3:
        return None
    if not left.isalpha() or not right.isalpha():
        return None
    if left != right:
        return None
    return left


def _non_negative(value: Decimal | None) -> Decimal | None:
    if value is None or value < 0:
        return None
    return value


def price_impact(
    *,
    expected_unit_price: Decimal | None,
    billed_unit_price: Decimal | None,
    invoiced_quantity: Decimal | None,
    purchase_order_currency: str | None,
    invoice_currency: str | None,
) -> tuple[Decimal | None, str | None]:
    currency = shared_currency(purchase_order_currency, invoice_currency)
    expected = _non_negative(expected_unit_price)
    billed = _non_negative(billed_unit_price)
    quantity = _non_negative(invoiced_quantity)
    if currency is None or expected is None or billed is None or quantity is None:
        return None, None
    return _money(abs(billed - expected) * quantity), currency


def quantity_impact(
    *,
    left_quantity: Decimal | None,
    right_quantity: Decimal | None,
    po_unit_price: Decimal | None,
    purchase_order_currency: str | None,
    invoice_currency: str | None,
) -> tuple[Decimal | None, str | None]:
    currency = shared_currency(purchase_order_currency, invoice_currency)
    left = _non_negative(left_quantity)
    right = _non_negative(right_quantity)
    price = _non_negative(po_unit_price)
    if currency is None or left is None or right is None or price is None:
        return None, None
    return _money(abs(left - right) * price), currency


def tax_impact(
    *,
    expected_rate: Decimal | None,
    actual_rate: Decimal | None,
    invoiced_quantity: Decimal | None,
    po_unit_price: Decimal | None,
    purchase_order_currency: str | None,
    invoice_currency: str | None,
) -> tuple[Decimal | None, str | None]:
    currency = shared_currency(purchase_order_currency, invoice_currency)
    expected = _non_negative(expected_rate)
    actual = _non_negative(actual_rate)
    quantity = _non_negative(invoiced_quantity)
    price = _non_negative(po_unit_price)
    if (
        currency is None
        or expected is None
        or actual is None
        or quantity is None
        or price is None
    ):
        return None, None
    base = quantity * price
    return _money(abs(actual - expected) * base), currency
