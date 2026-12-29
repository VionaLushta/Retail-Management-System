"""Versioned public wire contract. No free text from customers or staff."""
from datetime import timezone
from typing import Literal
from uuid import UUID
from decimal import Decimal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt, model_validator

KINDS = {
    'orders': ('order', 'created confirmed cancelled status_changed returned'),
    'inventory': ('product', 'changed low out restocked'),
    'payments': ('order', 'invoice_issued received refunded status_changed'),
    'deliveries': ('order', 'created assigned unassigned changed completed'),
    'products': ('product', 'created updated price_changed'),
    'notifications': ('notification', 'created'),
}
ROUTES = {name+'.'+action: ('retail.'+name, entity)
          for name,(entity,actions) in KINDS.items() for action in actions.split()}
TOPICS = ['retail.'+name for name in (*KINDS,'analytics','dead-letter')]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Line(Strict):
    product_id: PositiveInt
    quantity: PositiveInt


class Payload(Strict):
    currency: Literal['EUR','GBP'] | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    status: Literal['pending','confirmed','cancelled','processing','shipped','delivered',
                    'registered','ready','accepted','rescheduled','picked_up','in_transit','out_for_delivery',
                    'failed','returned','collected','partial','paid','refunded'] | None = None
    stock: int | None = Field(default=None, ge=0)
    threshold: int | None = Field(default=None, ge=0)
    delta: int | None = None
    items: list[Line] | None = None


class Event(Strict):
    event_id: UUID
    event_type: str
    event_version: Literal[1]
    timestamp: AwareDatetime
    entity_id: str = Field(pattern=r'^[1-9][0-9]{0,18}$|^[0-9a-f-]{36}$')
    entity_type: Literal['product','order','notification']
    correlation_id: UUID
    source: Literal['retail-studio']
    payload: Payload

    @model_validator(mode='after')
    def validate_contract(self):
        if self.event_type not in ROUTES or ROUTES[self.event_type][1] != self.entity_type:
            raise ValueError('unknown route')
        if self.entity_type == 'notification':
            UUID(self.entity_id)
        elif not self.entity_id.isdigit() or len(self.entity_id)>19:
            raise ValueError('invalid key')
        self.timestamp = self.timestamp.astimezone(timezone.utc)
        kind = self.event_type.split('.')[0]
        expected = {'orders':{'status','currency','amount','items'}, 'products':set(),
                    'notifications':set(), 'payments':{'currency','amount'},
                    'deliveries':{'status'}, 'inventory':{'stock','threshold','delta'}}[kind]
        if self.event_type == 'payments.status_changed':
            expected = {'status'}
        if set(self.payload.model_dump(exclude_none=True)) != expected:
            raise ValueError('invalid payload')
        return self

    @property
    def topic(self):
        return ROUTES[self.event_type][0]

    @property
    def key(self):
        return self.entity_type+':'+self.entity_id
