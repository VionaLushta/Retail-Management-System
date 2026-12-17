"""Transactional, versioned administrator inventory operations."""
from datetime import date
from hashlib import sha256
import logging
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from psycopg.errors import InsufficientPrivilege, UndefinedColumn
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .account_database import account_connection

logger = logging.getLogger(__name__)
MAX_QUANTITY = 1_000_000_000
Operation = Literal['add', 'remove', 'set', 'reserve', 'release', 'restock', 'edit_restock',
                    'receive', 'cancel_restock', 'discontinue', 'reactivate']
OperationalStatus = Literal['pending_restock', 'reserved', 'discontinued']
QUANTITY_OPERATIONS = {'add', 'remove', 'set', 'reserve', 'release', 'restock', 'edit_restock', 'receive'}
RESTOCK_SETUP = {'restock', 'edit_restock'}
RESTOCK_FIELDS = ('inventory_expected_date', 'inventory_supplier', 'inventory_reference', 'inventory_notes')


class InventoryOperation(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    request_id: UUID
    expected_version: int = Field(strict=True, ge=0, le=9223372036854775807)
    operation: Operation
    quantity: int | None = Field(default=None, strict=True, ge=0, le=MAX_QUANTITY)
    expected_date: date | None = None
    supplier: str | None = Field(default=None, max_length=120)
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode='after')
    def validate_fields(self):
        if self.operation in QUANTITY_OPERATIONS:
            if self.quantity is None or (self.quantity == 0 and self.operation != 'set'):
                raise ValueError('Enter a valid quantity for this operation.')
        elif self.quantity is not None:
            raise ValueError('This operation does not accept a quantity.')
        if self.operation in RESTOCK_SETUP:
            if self.expected_date is None:
                raise ValueError('An expected delivery date is required.')
        elif any(value is not None for value in (self.expected_date, self.supplier, self.reference, self.notes)):
            raise ValueError('Delivery details are only accepted when scheduling or editing restocks.')
        return self


class InventoryOperationResult(BaseModel):
    stock_quantity: int
    inventory_version: int
    replayed: bool


def operational_flags(row):
    flags = []
    if row['inventory_incoming'] > 0:
        flags.append('pending_restock')
    if row['inventory_manual_reserved'] + row['inventory_order_reserved'] > 0:
        flags.append('reserved')
    if row['inventory_discontinued']:
        flags.append('discontinued')
    return flags


def calculate_operation(row, request):
    """Apply the requested transition to a locked product snapshot."""
    next_row = row.copy()
    available = row['stock_quantity']
    reserved = row['inventory_manual_reserved']
    incoming = row['inventory_incoming']
    amount = request.quantity
    operation = request.operation

    if operation == 'add':
        next_row['stock_quantity'] += amount
    elif operation == 'remove':
        next_row['stock_quantity'] -= amount
    elif operation == 'set':
        # This field represents physical quantity; existing reservations stay intact.
        next_row['stock_quantity'] = amount - reserved - row['inventory_order_reserved']
    elif operation == 'reserve':
        next_row['stock_quantity'] -= amount
        next_row['inventory_manual_reserved'] += amount
    elif operation == 'release':
        next_row['stock_quantity'] += amount
        next_row['inventory_manual_reserved'] -= amount
    elif operation in RESTOCK_SETUP:
        if (incoming > 0) != (operation == 'edit_restock'):
            raise HTTPException(409, 'The pending restock has changed.')
        next_row.update(zip(RESTOCK_FIELDS, (
            request.expected_date, request.supplier or None, request.reference or None, request.notes or None,
        )))
        next_row['inventory_incoming'] = amount
    elif operation == 'receive':
        if amount > incoming:
            raise HTTPException(409, 'The receipt exceeds the pending quantity.')
        next_row['stock_quantity'] += amount
        next_row['inventory_incoming'] -= amount
    elif operation == 'cancel_restock':
        if not incoming:
            raise HTTPException(409, 'There is no pending restock to cancel.')
        next_row['inventory_incoming'] = 0
    elif operation in {'discontinue', 'reactivate'}:
        next_row['inventory_discontinued'] = operation == 'discontinue'

    if next_row['inventory_incoming'] == 0:
        next_row.update(dict.fromkeys(RESTOCK_FIELDS))
    if next_row['stock_quantity'] < 0 or next_row['inventory_manual_reserved'] < 0:
        raise HTTPException(409, 'The adjustment exceeds the eligible quantity.')
    physical = next_row['stock_quantity'] + next_row['inventory_manual_reserved'] + row['inventory_order_reserved']
    if physical > MAX_QUANTITY and physical > available + reserved + row['inventory_order_reserved']:
        raise HTTPException(409, 'The adjustment exceeds the supported stock limit.')
    if next_row == row:
        raise HTTPException(409, 'This operation would not change inventory.')
    return next_row


def save_operation(product_id, request, admin):
    request_hash = sha256(request.model_dump_json(exclude={'request_id'}).encode('utf-8')).hexdigest()
    try:
        with account_connection() as db:
            row = db.execute('''SELECT product_id,description,stock_code,stock_quantity,inventory_manual_reserved,
                inventory_order_reserved,inventory_incoming,inventory_expected_date,inventory_supplier,
                inventory_reference,inventory_notes,inventory_discontinued,inventory_version
                FROM public.products WHERE product_id=%s FOR UPDATE''', (product_id,)).fetchone()
            if row is None:
                raise HTTPException(404, 'Product not found.')
            previous = db.execute('''SELECT request_hash,administrator_id FROM public.inventory_adjustments
                WHERE product_id=%s AND request_id=%s''', (product_id, request.request_id)).fetchone()
            if previous:
                if previous != {'request_hash': request_hash, 'administrator_id': admin['user_id']}:
                    raise HTTPException(409, 'This request has already been used.')
                return InventoryOperationResult(stock_quantity=row['stock_quantity'],
                                                inventory_version=row['inventory_version'], replayed=True)
            if row['inventory_version'] != request.expected_version:
                raise HTTPException(409, 'Inventory changed. Review the current quantities and try again.')
            updated = calculate_operation(row, request)
            result = db.execute('''UPDATE public.products SET stock_quantity=%(stock_quantity)s,
                inventory_manual_reserved=%(inventory_manual_reserved)s, inventory_incoming=%(inventory_incoming)s,
                inventory_expected_date=%(inventory_expected_date)s, inventory_supplier=%(inventory_supplier)s,
                inventory_reference=%(inventory_reference)s, inventory_notes=%(inventory_notes)s,
                inventory_discontinued=%(inventory_discontinued)s WHERE product_id=%(product_id)s
                RETURNING stock_quantity,inventory_version''', updated).fetchone()
            db.execute('''INSERT INTO public.inventory_adjustments
                (product_id,description,stock_code,previous_quantity,new_quantity,administrator_id,administrator,
                 reason,operation,previous_operational_status,new_operational_status,request_id,request_hash)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                (product_id, row['description'] or row['stock_code'], row['stock_code'], row['stock_quantity'],
                 updated['stock_quantity'], admin['user_id'], admin['email'], request.reason or None,
                 request.operation, operational_flags(row), operational_flags(updated), request.request_id, request_hash))
            return InventoryOperationResult(**result, replayed=False)
    except (UndefinedColumn, InsufficientPrivilege) as exc:
        logger.warning('inventory_operation_unavailable sqlstate=%s', exc.sqlstate)
        raise HTTPException(503, 'Inventory changes are currently unavailable.') from exc
