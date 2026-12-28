"""Role-scoped 360 profile projections over existing and append-only records."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import auth
from .account_database import account_connection
from .permissions import has_permission

router = APIRouter(prefix='/api/profiles', tags=['entity profiles'],
                   dependencies=[Depends(auth.check_same_origin)])
EntityType = Literal['customer', 'customer_account', 'product', 'order']
PAGE_SIZE = Annotated[int, Query(ge=1, le=100)]
PAGE = Annotated[int, Query(ge=1, le=100000)]
BODY = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
ACTIVITY_CATEGORIES = frozenset({
    'profile', 'order', 'delivery', 'return', 'payment', 'communication',
    'notification', 'security', 'pricing', 'inventory', 'invoice',
})


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    body: BODY


class NoteUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_version: int = Field(ge=1, le=2147483646)
    body: BODY


def _exists(db, entity_type, entity_id):
    tables = {
        'customer': ('customers', 'customer_id'),
        'customer_account': ('users', 'user_id'),
        'product': ('products', 'product_id'),
        'order': ('customer_orders', 'order_id'),
    }
    table, key = tables[entity_type]
    row = db.execute(f'SELECT {key} FROM public.{table} WHERE {key}=%s', (entity_id,)).fetchone()
    if not row:
        return None
    if entity_type == 'customer_account':
        return db.execute("""SELECT user_id,first_name,last_name,email,role,is_active,created_at
            FROM public.users WHERE user_id=%s AND role='customer'""",
                          (entity_id,)).fetchone()
    if entity_type == 'customer':
        return db.execute('SELECT customer_id,user_id FROM public.customers WHERE customer_id=%s',
                          (entity_id,)).fetchone()
    if entity_type == 'order':
        return db.execute('SELECT order_id,user_id FROM public.customer_orders WHERE order_id=%s',
                          (entity_id,)).fetchone()
    return row


def require_entity_access(db, entity_type, entity_id, actor):
    record = _exists(db, entity_type, entity_id)
    if not record:
        raise HTTPException(404, 'Profile not found.')
    role, user_id = actor['role'], actor['user_id']
    if role == 'super_admin':
        return record
    if role == 'supervisor' and entity_type in ('customer', 'customer_account', 'product'):
        capability = 'products:read' if entity_type == 'product' else 'customers:read'
        if has_permission(role, capability):
            return record
    if role == 'customer':
        if entity_type == 'customer_account' and entity_id == user_id:
            return record
        if entity_type == 'customer' and record.get('user_id') == user_id:
            return record
        if entity_type == 'order' and record.get('user_id') == user_id:
            return record
    if role == 'courier' and entity_type == 'order':
        assigned = db.execute('''SELECT 1 FROM public.logistics_shipments s
            JOIN public.logistics_courier_staff cs ON cs.user_id=s.assigned_user_id AND cs.courier_id=s.courier_id
            JOIN public.users cu ON cu.user_id=cs.user_id AND cu.role='courier' AND cu.is_active
            WHERE s.order_id=%s AND s.assigned_user_id=%s''', (entity_id, user_id)).fetchone()
        if assigned:
            return record
    raise HTTPException(403, 'This profile is not available to your account.')


def _event(event_id, event_type, description, created_at, *, category, actor_id=None,
           actor_role=None, previous=None, current=None, reason=None, related_type=None,
           related_id=None, metadata=None):
    return {
        'event_id': str(event_id), 'event_type': event_type, 'category': category,
        'description': description, 'created_at': created_at,
        'actor_id': str(actor_id) if actor_id is not None else None,
        'actor_role': actor_role, 'previous_values': previous or {},
        'new_values': current or {}, 'reason': reason,
        'related_entity_type': related_type,
        'related_entity_id': str(related_id) if related_id is not None else None,
        'metadata': metadata or {},
    }


def _event_records(db, entity_type, entity_id, record, actor):
    rows = []
    if entity_type in ('customer', 'customer_account'):
        pairs = [(entity_type, entity_id)]
        linked_user = record.get('user_id') if entity_type == 'customer' else entity_id
        linked_customer = entity_id if entity_type == 'customer' else None
        if entity_type == 'customer_account':
            linked = db.execute('SELECT customer_id FROM public.customers WHERE user_id=%s ORDER BY customer_id',
                                (entity_id,)).fetchall()
            pairs.extend(('customer', item['customer_id']) for item in linked)
            linked_customer = linked[0]['customer_id'] if linked else None
        for kind, ident in pairs:
            for row in db.execute('''SELECT activity_id,event_type,description,actor_id,actor_role,
                previous_values,new_values,reason,created_at,metadata
                FROM public.entity_activity_events WHERE entity_type=%s AND entity_id=%s
                ORDER BY created_at DESC,activity_id DESC''', (kind, ident)).fetchall():
                rows.append(_event('activity:'+str(row['activity_id']),row['event_type'],row['description'],
                    row['created_at'],category='profile',actor_id=row['actor_id'],actor_role=row['actor_role'],
                    previous=row['previous_values'],current=row['new_values'],reason=row['reason'],metadata=row['metadata']))

        if linked_user is not None:
            for order in db.execute('''SELECT order_id,created_at,status,currency,total
                FROM public.customer_orders WHERE user_id=%s ORDER BY created_at DESC,order_id DESC''',
                (linked_user,)).fetchall():
                rows.extend(_order_status_events(db, order['order_id']))
                rows.extend(_shipment_events(db, order['order_id']))
                rows.extend(_return_events(db, order['order_id']))
                rows.extend(_payment_events(db, order['order_id']))
                invoice = db.execute('''SELECT invoice_no,issued_at,currency,total
                    FROM public.operational_invoices WHERE order_id=%s''',(order['order_id'],)).fetchone()
                if invoice:
                    rows.append(_event('operational-invoice:'+str(order['order_id']),'invoice_issued',
                        'Operational invoice issued',invoice['issued_at'],category='invoice',
                        current={'invoice_number':invoice['invoice_no'],'currency':invoice['currency'],
                                 'recorded_total':str(invoice['total'])},
                        related_type='order',related_id=order['order_id']))
            if linked_customer is not None:
                for invoice in db.execute('''SELECT invoice_id,invoice_no,invoice_date,country
                    FROM public.invoices WHERE customer_id=%s ORDER BY invoice_date DESC,invoice_id DESC''',
                    (linked_customer,)).fetchall():
                    rows.append(_event('invoice:'+str(invoice['invoice_id']),'invoice_recorded',
                        'Historical GBP invoice recorded',invoice['invoice_date'],category='invoice',
                        current={'invoice_number':invoice['invoice_no'],'currency':'GBP'},
                        related_type='customer',related_id=linked_customer,
                        metadata={'invoice_id':str(invoice['invoice_id'])}))
                for payment in db.execute('''SELECT p.payment_id,p.invoice_id,p.amount,p.currency,
                    p.payment_method,p.payment_status,coalesce(p.paid_at,p.created_at) AS happened_at,
                    i.invoice_no FROM public.payments p JOIN public.invoices i USING(invoice_id)
                    WHERE i.customer_id=%s ORDER BY coalesce(p.paid_at,p.created_at) DESC,p.payment_id DESC''',
                    (linked_customer,)).fetchall():
                    rows.append(_event('historical-payment:'+str(payment['payment_id']),'payment_recorded',
                        'Historical payment record',payment['happened_at'],category='payment',
                        current={'amount':str(payment['amount']),'currency':payment['currency'],
                                 'method':payment['payment_method'],'status':payment['payment_status']},
                        related_type='customer',related_id=linked_customer,
                        metadata={'invoice_number':payment['invoice_no']}))

            # Communication history obeys the same participant and role rules as
            # Communication Center. The profile does not widen private-thread access.
            uid, user_role = actor['user_id'], actor['role']
            thread_scope = ('TRUE' if user_role == 'super_admin' else
                            "(t.creator_id=%s OR t.recipient_id=%s)")
            thread_params = (linked_user, linked_user, user_role, user_role)
            if user_role != 'super_admin':
                thread_params += (uid, uid)
            for message in db.execute('''SELECT m.id,m.sender_id,m.created_at,m.read_at,m.attachment_type,
                t.id AS thread_id,t.subject,t.order_id,s.first_name,s.last_name,s.role AS sender_role
                FROM public.communication_messages m
                JOIN public.communication_threads t ON t.id=m.thread_id
                JOIN public.users s ON s.user_id=m.sender_id
                WHERE (t.creator_id=%s OR t.recipient_id=%s)
                  AND ((t.kind='internal' AND %s IN ('super_admin','logistics_manager','courier'))
                    OR (t.kind='support' AND %s IN ('customer','super_admin')))
                  AND ''' + thread_scope + '''
                ORDER BY m.created_at DESC,m.id DESC''',
                thread_params).fetchall():
                rows.append(_event('message:'+str(message['id']),'message',
                    'Communication message in “'+message['subject']+'”',message['created_at'],
                    category='communication',actor_id=message['sender_id'],actor_role=message['sender_role'],
                    related_type='order' if message['order_id'] is not None else None,
                    related_id=message['order_id'],metadata={'thread_id':str(message['thread_id']),
                        'sender_name':' '.join(part for part in (message['first_name'],message['last_name']) if part),
                        'direction':'received' if message['sender_id']==linked_user else 'sent',
                        'has_attachment':message['attachment_type'] is not None,
                        'read':message['read_at'] is not None}))
            for notice in db.execute('''SELECT event_key,category,title,thread_id,order_id,created_at,read_at
                FROM public.communication_notifications WHERE recipient_id=%s
                ORDER BY created_at DESC,event_key DESC''', (linked_user,)).fetchall():
                rows.append(_event('notification:'+notice['event_key'],'notification',notice['title'],
                    notice['created_at'],category='notification',related_type='order' if notice['order_id'] else None,
                    related_id=notice['order_id'],metadata={'notification_category':notice['category'],
                        'thread_id':str(notice['thread_id']) if notice['thread_id'] else None,
                        'read':notice['read_at'] is not None}))
            for audit in db.execute('''SELECT actor_id,action,entity_id,previous_role,new_role,occurred_at
                FROM public.security_audit WHERE entity_id=%s ORDER BY occurred_at DESC''',
                (linked_user,)).fetchall():
                rows.append(_event('security:'+str(audit['actor_id'])+':'+str(audit['occurred_at'])+':'+audit['action'],
                    'account_'+audit['action'],'Account '+audit['action'].replace('_',' '),audit['occurred_at'],
                    category='security',actor_id=audit['actor_id'],
                    previous={'role':audit['previous_role']} if audit['previous_role'] else {},
                    current={'role':audit['new_role']} if audit['new_role'] else {},
                    related_type='customer_account',related_id=linked_user))
    elif entity_type == 'product':
        for row in db.execute('''SELECT id,actor_id,reason,previous,current,changed_at
            FROM public.product_pricing_audit WHERE product_id=%s
            ORDER BY changed_at DESC,id DESC''', (entity_id,)).fetchall():
            old={key:row['previous'].get(key) for key in
                 ('unit_price','unit_price_eur','promotion_kind','promotion_value','promotion_starts_at',
                  'promotion_ends_at','stock_code','description','is_active','catalog_metadata') if key in row['previous']}
            new={key:row['current'].get(key) for key in
                 ('unit_price','unit_price_eur','promotion_kind','promotion_value','promotion_starts_at',
                  'promotion_ends_at','stock_code','description','is_active','catalog_metadata') if key in row['current']}
            # Stock-only product audit rows are already represented by the
            # authoritative inventory adjustment ledger; do not render them twice.
            if not old and not new:
                continue
            category='pricing' if any(old.get(k)!=new.get(k) for k in
                ('unit_price','unit_price_eur','promotion_kind','promotion_value','promotion_starts_at','promotion_ends_at')) else 'profile'
            rows.append(_event('product-audit:'+str(row['id']),'product_change',row['reason'],row['changed_at'],
                category=category,actor_id=row['actor_id'],previous=old,current=new,
                related_type='product',related_id=entity_id))
        for row in db.execute('''SELECT adjustment_id,administrator_id,description,previous_quantity,
            new_quantity,changed_at,operation,reason,previous_operational_status,new_operational_status
            FROM public.inventory_adjustments WHERE product_id=%s
            ORDER BY changed_at DESC,adjustment_id DESC''', (entity_id,)).fetchall():
            rows.append(_event('inventory:'+str(row['adjustment_id']),'inventory_'+row['operation'],
                row['reason'] or row['description'],row['changed_at'],category='inventory',
                actor_id=row['administrator_id'],previous={'quantity':row['previous_quantity'],
                    'status':row['previous_operational_status']},current={'quantity':row['new_quantity'],
                    'status':row['new_operational_status']},related_type='product',related_id=entity_id,
                metadata={'adjustment_id':str(row['adjustment_id'])}))
        for row in db.execute('''SELECT o.order_id,o.user_id,o.created_at,o.status,o.currency,o.total,
                (item->>'quantity')::integer AS quantity,(item->>'unit_price')::numeric AS unit_price
            FROM public.customer_orders o CROSS JOIN LATERAL jsonb_array_elements(o.items) item
            WHERE (item->>'product_id')::bigint=%s ORDER BY o.created_at DESC,o.order_id DESC''',
            (entity_id,)).fetchall():
            rows.append(_event('product-order:'+str(row['order_id']),'product_order_recorded',
                'Product included in order #'+str(row['order_id']),row['created_at'],category='order',
                actor_id=row['user_id'],current={'quantity':row['quantity'],'unit_price':str(row['unit_price']),
                    'order_status':row['status'],'currency':row['currency'],'recorded_order_total':str(row['total'])},
                related_type='order',related_id=row['order_id'],
                metadata={'customer_account_id':str(row['user_id'])}))
        for row in db.execute('''SELECT i.invoice_id,i.invoice_no,i.invoice_date,i.customer_id,l.quantity,l.unit_price
            FROM public.invoice_items l JOIN public.invoices i USING(invoice_id)
            WHERE l.product_id=%s ORDER BY i.invoice_date DESC,i.invoice_id DESC''',
            (entity_id,)).fetchall():
            rows.append(_event('historical-product-sale:'+str(row['invoice_id']),'historical_product_sale',
                'Historical Online Retail invoice line',row['invoice_date'],category='invoice',
                current={'quantity':row['quantity'],'unit_price':str(row['unit_price']),'currency':'GBP'},
                related_type='customer',related_id=row['customer_id'],
                metadata={'invoice_number':row['invoice_no'],'invoice_id':str(row['invoice_id'])}))
    elif entity_type == 'order':
        rows.extend(_order_status_events(db, entity_id))
        rows.extend(_shipment_events(db, entity_id))
        rows.extend(_return_events(db, entity_id))
        rows.extend(_payment_events(db, entity_id))
        order = db.execute('SELECT user_id FROM public.customer_orders WHERE order_id=%s', (entity_id,)).fetchone()
        invoice = db.execute('''SELECT invoice_no,issued_at,currency,total,delivery_fee
            FROM public.operational_invoices WHERE order_id=%s''', (entity_id,)).fetchone()
        if invoice:
            rows.append(_event('operational-invoice:'+str(entity_id),'invoice_issued',
                'Operational invoice issued',invoice['issued_at'],category='invoice',
                current={'invoice_number':invoice['invoice_no'],'currency':invoice['currency'],
                         'recorded_total':str(invoice['total']),'delivery_fee':str(invoice['delivery_fee'])},
                related_type='order',related_id=entity_id))
        thread_scope = 'TRUE' if actor['role'] == 'super_admin' else '(creator_id=%s OR recipient_id=%s)'
        thread_params = (entity_id,) if actor['role'] == 'super_admin' else (entity_id,actor['user_id'],actor['user_id'])
        for thread in db.execute('''SELECT id,subject,order_id FROM public.communication_threads
            WHERE order_id=%s AND ''' + thread_scope, thread_params).fetchall():
            for message in db.execute('''SELECT m.id,m.sender_id,m.created_at,m.attachment_type,m.read_at,
                    s.first_name,s.last_name,s.role AS sender_role
                FROM public.communication_messages m JOIN public.users s ON s.user_id=m.sender_id
                WHERE m.thread_id=%s ORDER BY m.created_at DESC,m.id DESC''',
                (thread['id'],)).fetchall():
                rows.append(_event('message:'+str(message['id']),'message',
                    'Communication message in “'+thread['subject']+'”',message['created_at'],
                    category='communication',actor_id=message['sender_id'],actor_role=message['sender_role'],
                    related_type='order',related_id=entity_id,
                    metadata={'thread_id':str(thread['id']),
                              'sender_name':' '.join(part for part in (message['first_name'],message['last_name']) if part),
                              'direction':'received' if message['sender_id']==order['user_id'] else 'sent',
                              'has_attachment':message['attachment_type'] is not None,
                              'read':message['read_at'] is not None}))
        notice_scope = 'TRUE' if actor['role'] == 'super_admin' else 'recipient_id=%s'
        notice_params = (entity_id,) if actor['role'] == 'super_admin' else (entity_id,actor['user_id'])
        for notice in db.execute('''SELECT event_key,category,title,thread_id,created_at,read_at
            FROM public.communication_notifications WHERE order_id=%s AND ''' + notice_scope +
            ' ORDER BY created_at DESC,event_key DESC', notice_params).fetchall():
            rows.append(_event('notification:'+notice['event_key'],'notification',notice['title'],
                notice['created_at'],category='notification',related_type='order',related_id=entity_id,
                metadata={'notification_category':notice['category'],'read':notice['read_at'] is not None,
                          'thread_id':str(notice['thread_id']) if notice['thread_id'] else None}))
    return rows


def _order_status_events(db, order_id):
    events=[]
    row=db.execute('SELECT created_at,status,status_history FROM public.customer_orders WHERE order_id=%s',
                   (order_id,)).fetchone()
    if not row:
        return events
    events.append(_event('order:'+str(order_id)+':placed','order_placed','Order placed',row['created_at'],
        category='order',current={'status':row['status']},related_type='order',related_id=order_id))
    for index,item in enumerate(row['status_history'] or []):
        when=item.get('at')
        if when is None: continue
        events.append(_event(f'order:{order_id}:stage:{index}','order_status_changed',
            'Order status changed to '+str(item.get('status','unknown')),when,category='order',
            actor_id=item.get('actor_id'),previous={'status':item.get('previous_status')},
            current={'status':item.get('status')},reason=item.get('reason'),
            related_type='order',related_id=order_id))
    return events


def _shipment_events(db, order_id):
    events=[]
    row=db.execute('SELECT history FROM public.logistics_shipments WHERE order_id=%s',(order_id,)).fetchone()
    for index,item in enumerate((row or {}).get('history') or []):
        when=item.get('at')
        if when is None: continue
        kind=item.get('event') or item.get('status') or 'shipment_update'
        label='Courier assignment' if kind=='courier_assignment' else 'Delivery '+str(item.get('status',kind)).replace('_',' ')
        events.append(_event(f'shipment:{order_id}:{index}',kind,label,when,category='delivery',
            actor_id=item.get('actor_id'),previous={'status':item.get('previous_status')},
            current={'status':item.get('status'),'assigned_user_id':item.get('assigned_user_id')},
            reason=item.get('reason') or item.get('notes'),related_type='order',related_id=order_id))
    return events


def _return_events(db, order_id):
    return [_event('return:'+str(row['request_id']),'return_received',
        'Return received for product #'+str(row['product_id']),row['received_at'],category='return',
        actor_id=row['actor_id'],current={'product_id':str(row['product_id']),'quantity':row['quantity'],
            'restocked':row['restock']},related_type='order',related_id=order_id)
        for row in db.execute('''SELECT request_id,product_id,quantity,restock,received_at,actor_id
            FROM public.order_returns WHERE order_id=%s ORDER BY received_at,request_id''',(order_id,)).fetchall()]


def _payment_events(db, order_id):
    return [_event('payment:'+str(row['request_id']),'payment_'+row['kind'],
        'Payment recorded' if row['kind']=='payment' else 'Refund recorded',row['recorded_at'],
        category='payment',actor_id=row['actor_id'],
        current={'amount':str(row['amount']),'currency':row['currency'],
                 'method':row['method'],'kind':row['kind']},
        related_type='order',related_id=order_id,
        metadata={'reference':row['reference']})
        for row in db.execute('''SELECT e.request_id,e.kind,e.amount,i.currency,e.method,e.reference,e.actor_id,e.recorded_at
            FROM public.operational_payment_events e JOIN public.operational_invoices i USING(order_id)
            WHERE e.order_id=%s ORDER BY e.recorded_at,e.request_id''',
            (order_id,)).fetchall()]


def _filtered(events, *, search, start, end, category, sort, page, page_size, private,
              transaction_view=False, courier_view=False):
    if start and end and start>end:
        raise HTTPException(422,'End date must be on or after start date.')
    selected=[]
    term=search.strip().casefold()
    for event in events:
        if courier_view and event['category'] in ('payment','invoice'):
            continue
        timestamp=event['created_at']
        event_day = timestamp.date() if hasattr(timestamp, 'date') else timestamp
        if start and event_day<start: continue
        if end and event_day>end: continue
        if category and event['category']!=category: continue
        if term and term not in (' '.join(str(event.get(key) or '') for key in
            ('event_type','description','actor_id','related_entity_id','reason'))).casefold(): continue
        if not private:
            visible_transaction = transaction_view and event['category'] in ('payment','invoice')
            metadata = dict(event.get('metadata') or {})
            metadata.pop('reference',None)
            event={**event,'previous_values':{},
                   'new_values':event['new_values'] if visible_transaction else {},
                   'reason':None,'metadata':metadata}
        selected.append(event)
    selected.sort(key=lambda item:(item['created_at'],item['event_id']),reverse=(sort=='newest'))
    total=len(selected)
    offset=(page-1)*page_size
    return {'items':selected[offset:offset+page_size],'total':total,'page':page,'page_size':page_size}


@router.get('/{entity_type}/{entity_id}/activity')
def activity(entity_type: EntityType, entity_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
             search: Annotated[str,Query(max_length=120)]='',
             start: date | None=None,end: date | None=None,
             category: Annotated[str | None,Query(max_length=40)]=None,
             sort: Literal['newest','oldest']='newest',page: PAGE=1,page_size: PAGE_SIZE=20,
             actor=Depends(auth.get_current_user)):
    if category and category not in ACTIVITY_CATEGORIES:
        raise HTTPException(422,'Unknown activity category.')
    with account_connection() as db:
        record=require_entity_access(db,entity_type,entity_id,actor)
        events=_event_records(db,entity_type,entity_id,record,actor)
    private=actor['role'] == 'super_admin'
    return _filtered(events,search=search,start=start,end=end,category=category,sort=sort,
                     page=page,page_size=page_size,private=private,
                     transaction_view=actor['role']=='customer',courier_view=actor['role']=='courier')


@router.get('/{entity_type}/{entity_id}/notes')
def notes(entity_type: EntityType, entity_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
          page: PAGE=1,page_size: PAGE_SIZE=20,actor=Depends(auth.require_roles('super_admin'))):
    with account_connection() as db:
        require_entity_access(db,entity_type,entity_id,actor)
        total=db.execute('''SELECT count(*) AS n FROM public.internal_admin_notes
            WHERE entity_type=%s AND entity_id=%s''',(entity_type,entity_id)).fetchone()['n']
        rows=db.execute('''SELECT n.note_id,n.entity_type,n.entity_id,n.body,n.created_by,n.created_at,
            n.updated_by,n.updated_at,n.version,
            concat_ws(' ',c.first_name,c.last_name) AS created_by_name,
            concat_ws(' ',u.first_name,u.last_name) AS updated_by_name
            FROM public.internal_admin_notes n JOIN public.users c ON c.user_id=n.created_by
            JOIN public.users u ON u.user_id=n.updated_by
            WHERE n.entity_type=%s AND n.entity_id=%s
            ORDER BY n.updated_at DESC,n.note_id DESC LIMIT %s OFFSET %s''',
            (entity_type,entity_id,page_size,(page-1)*page_size)).fetchall()
    return {'items':rows,'total':total,'page':page,'page_size':page_size}


@router.post('/{entity_type}/{entity_id}/notes',status_code=201)
def create_note(entity_type: EntityType,entity_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
                payload: NoteCreate,actor=Depends(auth.require_roles('super_admin'))):
    with account_connection() as db:
        require_entity_access(db,entity_type,entity_id,actor)
        row=db.execute('''INSERT INTO public.internal_admin_notes
            (request_id,entity_type,entity_id,body,created_by,updated_by)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
            RETURNING note_id,entity_type,entity_id,body,created_by,created_at,updated_by,updated_at,version''',
            (payload.request_id,entity_type,entity_id,payload.body,actor['user_id'],actor['user_id'])).fetchone()
        if row is None:
            old=db.execute('''SELECT note_id,entity_type,entity_id,body,created_by,created_at,updated_by,updated_at,version
                FROM public.internal_admin_notes WHERE request_id=%s FOR UPDATE''', (payload.request_id,)).fetchone()
            if not old or old['entity_type']!=entity_type or old['entity_id']!=entity_id or old['body']!=payload.body or old['created_by']!=actor['user_id']:
                raise HTTPException(409,'Note request identifier already used.')
            return old
        db.execute('''INSERT INTO public.internal_admin_note_revisions(note_id,version,body,edited_by)
            VALUES (%s,1,%s,%s)''',(row['note_id'],payload.body,actor['user_id']))
    return row


@router.patch('/notes/{note_id}')
def update_note(note_id: Annotated[int,Path(gt=0,le=9223372036854775807)],payload: NoteUpdate,
                actor=Depends(auth.require_roles('super_admin'))):
    with account_connection() as db:
        note=db.execute('SELECT * FROM public.internal_admin_notes WHERE note_id=%s FOR UPDATE',(note_id,)).fetchone()
        if not note: raise HTTPException(404,'Note not found.')
        require_entity_access(db,note['entity_type'],note['entity_id'],actor)
        if note['version']!=payload.expected_version:
            raise HTTPException(409,'Note changed. Reload before saving.')
        if note['body']==payload.body: return note
        row=db.execute('''UPDATE public.internal_admin_notes SET body=%s,updated_by=%s,
            updated_at=clock_timestamp(),version=version+1 WHERE note_id=%s AND version=%s
            RETURNING note_id,entity_type,entity_id,body,created_by,created_at,updated_by,updated_at,version''',
            (payload.body,actor['user_id'],note_id,payload.expected_version)).fetchone()
        if not row: raise HTTPException(409,'Note changed. Reload before saving.')
        db.execute('''INSERT INTO public.internal_admin_note_revisions(note_id,version,body,edited_by)
            VALUES (%s,%s,%s,%s)''',(note_id,row['version'],payload.body,actor['user_id']))
    return row


@router.get('/notes/{note_id}/history')
def note_history(note_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
                 actor=Depends(auth.require_roles('super_admin'))):
    with account_connection() as db:
        note=db.execute('SELECT entity_type,entity_id FROM public.internal_admin_notes WHERE note_id=%s',
                        (note_id,)).fetchone()
        if not note: raise HTTPException(404,'Note not found.')
        require_entity_access(db,note['entity_type'],note['entity_id'],actor)
        rows=db.execute('''SELECT r.revision_id,r.version,r.body,r.edited_by,r.edited_at,
            concat_ws(' ',u.first_name,u.last_name) AS editor
            FROM public.internal_admin_note_revisions r JOIN public.users u ON u.user_id=r.edited_by
            WHERE r.note_id=%s ORDER BY r.version DESC''',(note_id,)).fetchall()
    return {'items':rows}


@router.get('/customer-accounts/{user_id}')
def customer_account_profile(user_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
                             actor=Depends(auth.get_current_user)):
    with account_connection() as db:
        record=require_entity_access(db,'customer_account',user_id,actor)
        customer=db.execute('''SELECT customer_id,phone,country,city,address FROM public.customers
            WHERE user_id=%s ORDER BY customer_id DESC LIMIT 1''',(user_id,)).fetchone()
        orders=db.execute('''SELECT currency,count(*) AS order_count,sum(total) AS recorded_order_value,
            avg(total) AS average_order_value,
            count(*) FILTER (WHERE status='pending') AS pending,
            count(*) FILTER (WHERE status='confirmed') AS confirmed,
            count(*) FILTER (WHERE status='processing') AS processing,
            count(*) FILTER (WHERE status='shipped') AS shipped,
            count(*) FILTER (WHERE status='delivered') AS delivered,
            count(*) FILTER (WHERE status='cancelled') AS cancelled,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.order_returns r WHERE r.order_id=customer_orders.order_id)) AS returned,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.logistics_shipments s WHERE s.order_id=customer_orders.order_id AND s.status='failed')) AS failed_deliveries,
            max(created_at) AS last_order_at FROM public.customer_orders WHERE user_id=%s GROUP BY currency''',
            (user_id,)).fetchall()
        last_login=db.execute("SELECT max(occurred_at) AS at FROM public.security_audit WHERE entity_id=%s AND action='login'",
                              (user_id,)).fetchone()['at']
        last_event=db.execute('''SELECT max(created_at) AS at FROM public.entity_activity_events
            WHERE (entity_type='customer_account' AND entity_id=%s)
               OR (entity_type='customer' AND entity_id IN (SELECT customer_id FROM public.customers WHERE user_id=%s))''',
            (user_id,user_id)).fetchone()['at']
    return {'user_id':str(user_id),'first_name':record['first_name'],'last_name':record['last_name'],
        'email':record['email'],'role':record['role'],'is_active':record['is_active'],
        'created_at':record.get('created_at'),'last_login_at':last_login,'last_activity_at':last_event,
        'customer_record':customer,'orders_by_currency':orders}


@router.get('/products/{product_id}/sales')
def product_sales(product_id: Annotated[int,Path(gt=0,le=9223372036854775807)],
                  actor=Depends(auth.require_permission('products:read'))):
    with account_connection() as db:
        if not db.execute('SELECT 1 FROM public.products WHERE product_id=%s',(product_id,)).fetchone():
            raise HTTPException(404,'Product not found.')
        historical=db.execute('''SELECT count(*) AS transaction_lines,count(DISTINCT i.invoice_id) AS invoices,
            coalesce(sum(l.quantity),0) AS signed_units,
            coalesce(sum(l.quantity*l.unit_price),0)::text AS recorded_gbp_value,
            count(*) FILTER (WHERE l.quantity<0) AS negative_quantity_lines
            FROM public.invoice_items l JOIN public.invoices i USING(invoice_id) WHERE l.product_id=%s''',
            (product_id,)).fetchone()
        live=db.execute('''SELECT o.currency,count(DISTINCT o.order_id) AS orders,
            coalesce(sum((item->>'quantity')::integer),0) AS recorded_units,
            coalesce(sum((item->>'quantity')::numeric*(item->>'unit_price')::numeric),0)::text AS recorded_order_value,
            count(DISTINCT o.order_id) FILTER (WHERE o.status='delivered') AS delivered_orders,
            count(DISTINCT o.order_id) FILTER (WHERE o.status='cancelled') AS cancelled_orders,
            coalesce(sum((item->>'quantity')::integer) FILTER (WHERE o.status='delivered'),0) AS delivered_units,
            coalesce(sum((item->>'quantity')::integer) FILTER (WHERE o.status='cancelled'),0) AS cancelled_units
            FROM public.customer_orders o CROSS JOIN LATERAL jsonb_array_elements(o.items) item
            WHERE (item->>'product_id')::bigint=%s GROUP BY o.currency ORDER BY o.currency''',
            (product_id,)).fetchall()
        returned=db.execute('''SELECT coalesce(sum(quantity),0) AS units,
            coalesce(sum(quantity) FILTER (WHERE restock),0) AS restock_units,
            coalesce(sum(quantity) FILTER (WHERE NOT restock),0) AS non_restock_units
            FROM public.order_returns WHERE product_id=%s''',(product_id,)).fetchone()
    return {'historical_source':{'currency':'GBP','label':'Online Retail historical invoice records',**historical},
            'live_orders_by_currency':live,'recorded_returns':returned,
            'explanation':'Historical GBP source transactions, live order value and returns are separate. Recorded order value is not collected revenue.'}
