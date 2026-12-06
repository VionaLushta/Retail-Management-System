"""Member-scoped staff conversations, customer support, and in-app alerts."""
import os
from base64 import b64decode
from binascii import Error as Base64Error
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import auth
from .account_database import account_connection

router = APIRouter(prefix='/api/communication', tags=['communication'],
                   dependencies=[Depends(auth.check_same_origin)])
member = Depends(auth.require_roles('super_admin', 'logistics_manager', 'customer'))
write = [Depends(auth.same_origin)]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
MEMBERSHIP = """
    (t.creator_id=%s OR t.recipient_id=%s)
    AND ((t.kind='internal' AND %s IN ('super_admin','logistics_manager'))
      OR (t.kind='support' AND ((t.creator_id=%s AND %s='customer') OR (t.recipient_id=%s AND %s='super_admin'))))
"""


ATTACHMENT_FORMATS = {
    'image/png': (b'\x89PNG\r\n\x1a\n', 'png'),
    'image/jpeg': (b'\xff\xd8\xff', 'jpg'),
    'application/pdf': (b'%PDF-', 'pdf'),
}


class Attachment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    media_type: Literal['image/png','image/jpeg','application/pdf']
    base64: Annotated[str, Field(min_length=1, max_length=1398104)]

    def validated_bytes(self):
        try:
            raw = b64decode(self.base64, validate=True)
        except (Base64Error, ValueError) as exc:
            raise HTTPException(422, 'Invalid attachment encoding.') from exc
        if len(raw) > 1048576 or not raw.startswith(ATTACHMENT_FORMATS[self.media_type][0]):
            raise HTTPException(422, 'Attachment type or size was not accepted.')
        return raw


class NewMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    body: Message
    reply_to: UUID | None = None
    attachment: Attachment | None = None


class NewThread(NewMessage):
    thread_id: UUID
    subject: Subject
    recipient_id: Annotated[int, Field(gt=0, le=9223372036854775807)] | None = None
    order_id: Annotated[int, Field(gt=0, le=9223372036854775807)] | None = None


class Archive(BaseModel):
    model_config = ConfigDict(extra='forbid')
    archived: bool


def scope(user):
    uid, role = user['user_id'], user['role']
    return (uid, uid, role, uid, role, uid, role)


def require_thread(db, thread_id, user, *, lock=False):
    thread = db.execute('SELECT t.* FROM public.communication_threads t WHERE t.id=%s AND ' +
                        MEMBERSHIP + (' FOR UPDATE' if lock else ''), (thread_id, *scope(user))).fetchone()
    if not thread:
        raise HTTPException(404, 'Conversation not found.')
    return thread


def notify(db, recipient, key, category, title, *, thread=None, order=None):
    db.execute("""INSERT INTO public.communication_notifications
        (recipient_id,event_key,recipient_role,category,title,thread_id,order_id)
        SELECT user_id,%s,role,%s,%s,%s,%s FROM public.users WHERE user_id=%s AND is_active ON CONFLICT (recipient_id,event_key) DO NOTHING""",
        (key, category, title, thread, order, recipient))


def store_message(db, thread, payload, user):
    uid = user['user_id']
    peer = thread['recipient_id'] if uid == thread['creator_id'] else thread['creator_id']
    peer_account = db.execute('SELECT role,is_active FROM public.users WHERE user_id=%s', (peer,)).fetchone()
    roles = ('super_admin','logistics_manager') if thread['kind'] == 'internal' else ('super_admin','customer')
    if not peer_account or not peer_account['is_active'] or (user['role'], peer_account['role']) not in (
            roles, roles[::-1], ('super_admin','super_admin')):
        raise HTTPException(409, 'The recipient is unavailable.')
    if payload.reply_to and not db.execute('SELECT 1 FROM public.communication_messages WHERE thread_id=%s AND id=%s',
                                           (thread['id'], payload.reply_to)).fetchone():
        raise HTTPException(422, 'Reply target is unavailable.')
    attachment_data = payload.attachment.validated_bytes() if payload.attachment else None
    attachment_type = payload.attachment.media_type if payload.attachment else None
    created = db.execute("""INSERT INTO public.communication_messages (id,thread_id,sender_id,body,reply_to,attachment_type,attachment_data)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
        (payload.id, thread['id'], uid, payload.body, payload.reply_to, attachment_type, attachment_data)).fetchone()
    if created:
        category = 'support' if thread['kind'] == 'support' else 'message'
        notify(db, peer, 'message:' + str(payload.id), category,
               'New support message' if category == 'support' else 'New staff message', thread=thread['id'])
    else:
        old = db.execute('SELECT thread_id,sender_id,body,reply_to,attachment_type,attachment_data FROM public.communication_messages WHERE id=%s',
                         (payload.id,)).fetchone()
        if old != dict(thread_id=thread['id'], sender_id=uid, body=payload.body, reply_to=payload.reply_to,
                       attachment_type=attachment_type, attachment_data=attachment_data):
            raise HTTPException(409, 'Message identifier already used.')


@router.get('/staff', dependencies=write)
def staff(user=member):
    if user['role'] == 'customer':
        raise HTTPException(403, 'Staff directory unavailable.')
    roles = ['super_admin', 'logistics_manager'] if user['role'] == 'super_admin' else ['super_admin']
    with account_connection() as db:
        return db.execute("""SELECT user_id::text,first_name,last_name,role FROM public.users
            WHERE is_active AND user_id<>%s AND role=ANY(%s) ORDER BY first_name,last_name,user_id LIMIT 200""",
            (user['user_id'], roles)).fetchall()


@router.get('/threads')
def threads(archived: bool = False, page: int = Query(1, ge=1, le=10000),
            search: str = Query("", max_length=100), user=member):
    uid = user['user_id']
    with account_connection() as db:
        return db.execute("""SELECT t.id,t.kind,t.subject,t.order_id::text,
            concat_ws(' ',p.first_name,p.last_name) AS peer_name,
            CASE WHEN p.role='customer' THEN 'customer' ELSE p.role END AS peer_role,
            count(m.id) FILTER (WHERE m.sender_id<>%s AND m.read_at IS NULL) AS unread,
            coalesce(max(m.created_at),t.created_at) AS latest_at
            FROM public.communication_threads t JOIN public.users p
            ON p.user_id=CASE WHEN t.creator_id=%s THEN t.recipient_id ELSE t.creator_id END
            LEFT JOIN public.communication_messages m ON m.thread_id=t.id
            WHERE """ + MEMBERSHIP + """ AND
            CASE WHEN t.creator_id=%s THEN t.creator_archived ELSE t.recipient_archived END=%s
            AND strpos(lower(t.subject || ' ' || concat_ws(' ',p.first_name,p.last_name)),lower(%s))>0
            GROUP BY t.id,p.user_id ORDER BY latest_at DESC,t.id DESC LIMIT 26 OFFSET %s""",
            (uid, uid, *scope(user), uid, archived, search.strip(), (page-1)*25)).fetchall()


@router.post('/threads', status_code=201, dependencies=write)
def create_thread(payload: NewThread, user=member):
    uid, role = user['user_id'], user['role']
    with account_connection() as db:
        if role == 'customer':
            if payload.recipient_id is not None:
                raise HTTPException(422, 'Support recipients are assigned by the service.')
            peer = db.execute("""SELECT user_id FROM public.users WHERE role='super_admin' AND is_active
                ORDER BY user_id LIMIT 1""").fetchone()
            kind = 'support'
        else:
            peer = {'user_id': payload.recipient_id} if payload.recipient_id else None
            kind = 'internal'
        if not peer or peer['user_id'] == uid:
            raise HTTPException(422, 'Select an available recipient.')
        if payload.order_id:
            condition = {
                'customer': ' AND user_id=%s',
                'logistics_manager': " AND (status IN ('confirmed','processing') OR EXISTS (SELECT 1 FROM public.logistics_shipments s WHERE s.order_id=o.order_id))",
            }.get(role, '')
            args = (payload.order_id, uid) if role == 'customer' else (payload.order_id,)
            if not db.execute('SELECT 1 FROM public.customer_orders o WHERE order_id=%s' + condition, args).fetchone():
                raise HTTPException(404, 'Order not found.')
        db.execute("""INSERT INTO public.communication_threads (id,creator_id,recipient_id,kind,subject,order_id)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING""",
            (payload.thread_id, uid, peer['user_id'], kind, payload.subject, payload.order_id))
        thread = require_thread(db, payload.thread_id, user, lock=True)
        if (thread['creator_id'], thread['recipient_id'], thread['kind'], thread['subject'], thread['order_id']) != (
                uid, peer['user_id'], kind, payload.subject, payload.order_id):
            raise HTTPException(409, 'Conversation identifier already used.')
        store_message(db, thread, payload, user)
        return {'id': payload.thread_id}


@router.get('/threads/{thread_id}/messages')
def messages(thread_id: UUID, page: int = Query(1, ge=1, le=10000), user=member):
    with account_connection() as db:
        require_thread(db, thread_id, user)
        return db.execute("""SELECT m.id,m.body,m.reply_to,m.created_at,m.read_at,m.attachment_type,
            m.sender_id::text,concat_ws(' ',u.first_name,u.last_name) AS sender_name,u.role AS sender_role
            FROM public.communication_messages m JOIN public.users u ON u.user_id=m.sender_id
            WHERE m.thread_id=%s ORDER BY m.created_at DESC,m.id DESC LIMIT 51 OFFSET %s""",
            (thread_id, (page-1)*50)).fetchall()


@router.get('/threads/{thread_id}/attachments/{message_id}', dependencies=write)
def download_attachment(thread_id: UUID, message_id: UUID, user=member):
    with account_connection() as db:
        require_thread(db, thread_id, user)
        row = db.execute("""SELECT attachment_type,attachment_data FROM public.communication_messages
            WHERE thread_id=%s AND id=%s AND attachment_data IS NOT NULL""", (thread_id, message_id)).fetchone()
    if not row:
        raise HTTPException(404, 'Attachment not found.')
    extension = ATTACHMENT_FORMATS[row['attachment_type']][1]
    return Response(row['attachment_data'], media_type='application/octet-stream', headers={
        'Content-Disposition': f'attachment; filename="attachment.{extension}"',
        'Content-Security-Policy': "default-src 'none'; sandbox",
        'X-Content-Type-Options': 'nosniff',
        'Cache-Control': 'no-store',
    })


@router.post('/threads/{thread_id}/messages', status_code=204, dependencies=write)
def reply(thread_id: UUID, payload: NewMessage, user=member):
    with account_connection() as db:
        store_message(db, require_thread(db, thread_id, user, lock=True), payload, user)


@router.post('/threads/{thread_id}/read', status_code=204, dependencies=write)
def mark_read(thread_id: UUID, user=member):
    uid = user['user_id']
    with account_connection() as db:
        require_thread(db, thread_id, user, lock=True)
        db.execute("""UPDATE public.communication_messages SET read_at=now()
            WHERE thread_id=%s AND sender_id<>%s AND read_at IS NULL""", (thread_id, uid))
        db.execute("""UPDATE public.communication_notifications SET read_at=now()
            WHERE thread_id=%s AND recipient_id=%s AND recipient_role=%s AND read_at IS NULL""", (thread_id, uid, user['role']))


@router.patch('/threads/{thread_id}', status_code=204, dependencies=write)
def archive(thread_id: UUID, payload: Archive, user=member):
    with account_connection() as db:
        thread = require_thread(db, thread_id, user, lock=True)
        column = 'creator_archived' if thread['creator_id'] == user['user_id'] else 'recipient_archived'
        db.execute(f'UPDATE public.communication_threads SET {column}=%s WHERE id=%s', (payload.archived, thread_id))


@router.get('/notifications')
def notifications(unread: bool = False, page: int = Query(1, ge=1, le=10000), user=member):
    uid = user['user_id']
    with account_connection() as db:
        count = db.execute("""SELECT count(*) AS total, count(*) FILTER (WHERE thread_id IS NOT NULL) AS conversations
            FROM public.communication_notifications WHERE recipient_id=%s AND recipient_role=%s AND read_at IS NULL""", (uid, user['role'])).fetchone()
        unread_messages = db.execute("""SELECT count(*) AS total
            FROM public.communication_threads t JOIN public.communication_messages m ON m.thread_id=t.id
            WHERE """ + MEMBERSHIP + """ AND m.sender_id<>%s AND m.read_at IS NULL""",
            (*scope(user), uid)).fetchone()['total']
        rows = db.execute("""SELECT event_key,category,title,thread_id,order_id::text,created_at,read_at
            FROM public.communication_notifications WHERE recipient_id=%s AND recipient_role=%s AND (NOT %s OR read_at IS NULL)
            ORDER BY created_at DESC,event_key DESC LIMIT 26 OFFSET %s""", (uid, user['role'], unread, (page-1)*25)).fetchall()
        return {'unread': count['total'], 'message_notifications': count['conversations'],
                'unread_messages': unread_messages, 'items': rows}


class ReadNotifications(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_key: Annotated[str, Field(min_length=1, max_length=180)] | None = None


@router.post('/notifications/read', status_code=204, dependencies=write)
def read_notifications(payload: ReadNotifications, user=member):
    with account_connection() as db:
        db.execute("""UPDATE public.communication_notifications SET read_at=now()
            WHERE recipient_id=%s AND recipient_role=%s AND read_at IS NULL AND (%s::text IS NULL OR event_key=%s)""",
            (user['user_id'], user['role'], payload.event_key, payload.event_key))


ORDER_EVENTS = {
    'placed': ('order', 'Order received', {'super_admin': 'New storefront order'}),
    'confirmed': ('order', 'Order confirmed', {'logistics_manager': 'Order ready for courier assignment'}),
    'processing': ('order', 'Order is being prepared', {}),
    'shipped': ('delivery', 'Order dispatched', {}),
    'registered': ('delivery', 'Courier assigned', {}),
    'ready': ('delivery', 'Shipment awaiting pickup', {}),
    'picked_up': ('delivery', 'Shipment picked up', {}),
    'in_transit': ('delivery', 'Shipment in transit', {}),
    'out_for_delivery': ('delivery', 'Shipment out for delivery', {}),
    'delivered': ('delivery', 'Order delivered', {'super_admin': 'Shipment delivered'}),
    'failed': ('delivery', 'Delivery attempt failed', {'super_admin': 'Failed delivery needs review'}),
    'cancelled': ('order', 'Order cancelled', {}),
    'returned': ('delivery', 'Shipment returned', {'super_admin': 'Shipment returned'}),
    'cash_collected': ('payment', 'Cash payment recorded', {'super_admin': 'Cash collection recorded'}),
}


def publish_order_event(db, order_id, event, *, sequence=None):
    if os.getenv('RETAIL_COMMUNICATION_ORDER_ALERTS', '').strip().lower() != 'true':
        return
    category, title, staff_titles = ORDER_EVENTS[event]
    key = f'order:{order_id}:{event}' + (f':{sequence}' if sequence is not None else '')
    order = db.execute('SELECT user_id FROM public.customer_orders WHERE order_id=%s', (order_id,)).fetchone()
    notify(db, order['user_id'], key, category, title, order=order_id)
    for role, staff_title in staff_titles.items():
        db.execute("""INSERT INTO public.communication_notifications
            (recipient_id,event_key,recipient_role,category,title,order_id)
            SELECT user_id,%s,role,%s,%s,%s FROM public.users WHERE is_active AND role=%s
            ON CONFLICT (recipient_id,event_key) DO NOTHING""",
            (key, category, staff_title, order_id, role))
