"""Approved capabilities. Grants do not enable database writes or new routes."""
from types import MappingProxyType

BUSINESS = ('products', 'customers', 'invoices', 'payments')
READ_BUSINESS = frozenset(f'{resource}:read' for resource in BUSINESS) | {'reports:read', 'catalog:read'}
PERMISSIONS = MappingProxyType({
    'super_admin': READ_BUSINESS | {'users:read', 'expenses:read', 'expenses:write', 'expenses:review', 'expenses:pay'} | frozenset(
        f'{resource}:{action}' for resource in (*BUSINESS, 'users')
        for action in ('create', 'update', 'delete')),
    'supervisor': READ_BUSINESS,
    'logistics_manager': frozenset(),
    'expense_manager': frozenset({'expenses:read', 'expenses:manage', 'expenses:pay'}),
    'payment_admin': frozenset({'invoices:read', 'payments:read', 'payments:create',
                                'payments:update', 'payments:delete'}),
    'courier': frozenset({'deliveries:assigned'}),
    'customer': frozenset({'invoices:read_own', 'catalog:read'}),
})


def has_permission(role, permission):
    return permission in PERMISSIONS.get(role, frozenset())
