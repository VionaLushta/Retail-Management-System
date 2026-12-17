"""Demand projection and shortage timing against available stock."""
from datetime import timedelta
from decimal import Decimal


def project_demand(units_by_day, horizon):
    observed = [Decimal(units) for units in units_by_day]
    if len(observed) >= 28:
        recent = observed[-28:]
        return [sum(recent[index % 7::7])/4 for index in range(horizon)], 'Four-week weekday demand'
    rate = sum(observed)/len(observed) if observed else Decimal(0)
    return [rate]*horizon, 'Average daily demand'


def shortage(demand, stock, snapshot, incoming=None, expected=None):
    if stock is None:
        return {'shortage_units': None, 'shortage_date': None, 'action': 'Verify available inventory.'}
    balance = Decimal(stock)
    deficit = Decimal(0)
    first = None
    for offset, units in enumerate(demand,1):
        day = snapshot+timedelta(days=offset-1)
        if expected == day and incoming:
            balance += incoming
        balance -= units
        if balance < 0:
            first = first or day
            deficit = max(deficit,-balance)
    return {'shortage_units': round(deficit,2), 'shortage_date': first,
            'action': ('Review stock and replenishment before the projected shortage.' if first
                       else 'Available stock covers projected demand within the horizon.')}
