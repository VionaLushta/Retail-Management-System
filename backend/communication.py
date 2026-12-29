"""Member-scoped staff conversations, customer support, and in-app alerts."""
import os
from base64 import b64decode
from binascii import Error as Base64Error
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import auth
from .account_database import account_connection
from .email_service import send_email

router = APIRouter(prefix='/api/communication', tags=['communication'],
                   dependencies=[Depends(auth.check_same_origin)])
member = Depends(auth.require_roles('super_admin', 'logistics_manager', 'customer', 'courier'))
write = [Depends(auth.same_origin)]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
MEMBERSHIP = """
    (t.creator_id=%s OR t.recipient_id=%s)
    AND ((t.kind='internal' AND %s IN ('super_admin','logistics_manager','courier'))
      OR (t.kind='support' AND %s IN ('customer','super_admin')))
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


class ConversationPreference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    archived: bool | None = None
    starred: bool | None = None


def scope(user):
    uid, role = user['user_id'], user['role']
    return (uid, uid, role, role)


def require_thread(db, thread_id, user, *, lock=False):
    thread = db.execute('SELECT t.* FROM public.communication_threads t WHERE t.id=%s AND ' +
                        MEMBERSHIP + (' FOR UPDATE' if lock else ''), (thread_id, *scope(user))).fetchone()
    if not thread:
        raise HTTPException(404, 'Conversation not found.')
    return thread


def preference_category(category):
    return {'support':'message','payment':'order'}.get(category,category)


def email_allowed(account, category):
    prefs=(account or {}).get('notification_preferences') or {}
    return prefs.get('email', True) and prefs.get(preference_category(category), category!='promotion')


def notify(db, recipient, key, category, title, *, thread=None, order=None):
    db.execute("""INSERT INTO public.communication_notifications
        (recipient_id,event_key,recipient_role,category,title,thread_id,order_id)
        SELECT user_id,%s,role,%s,%s,%s,%s FROM public.users WHERE user_id=%s AND is_active
        AND coalesce((to_jsonb(users)->'notification_preferences'->>'in_app')::boolean,true)
        AND coalesce((to_jsonb(users)->'notification_preferences'->>%s)::boolean,%s)
        ON CONFLICT (recipient_id,event_key) DO NOTHING""",
        (key, category, title, thread, order, recipient, preference_category(category), category!='promotion'))


def store_message(db, thread, payload, user):
    uid = user['user_id']
    peer = thread['recipient_id'] if uid == thread['creator_id'] else thread['creator_id']
    peer_account = db.execute("""SELECT role,is_active,to_jsonb(users)->>'email' AS email,
        to_jsonb(users)->'notification_preferences' AS notification_preferences
        FROM public.users WHERE user_id=%s""", (peer,)).fetchone()
    allowed_pairs = ({('super_admin','logistics_manager'), ('super_admin','courier'), ('super_admin','super_admin')}
                     if thread['kind'] == 'internal' else {('super_admin','customer')})
    pair = (user['role'], peer_account['role']) if peer_account else ()
    if not peer_account or not peer_account['is_active'] or not (pair in allowed_pairs or pair[::-1] in allowed_pairs):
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
        if peer_account['email'] and email_allowed(peer_account, category):
            return peer_account['email']
    else:
        old = db.execute('SELECT thread_id,sender_id,body,reply_to,attachment_type,attachment_data FROM public.communication_messages WHERE id=%s',
                         (payload.id,)).fetchone()
        if old != dict(thread_id=thread['id'], sender_id=uid, body=payload.body, reply_to=payload.reply_to,
                       attachment_type=attachment_type, attachment_data=attachment_data):
            raise HTTPException(409, 'Message identifier already used.')


@router.get('/staff')
def staff(search: str = Query('', max_length=100), user=member):
    if user['role'] == 'customer':
        raise HTTPException(403, 'Staff directory unavailable.')
    roles = ['super_admin', 'logistics_manager', 'customer', 'courier'] if user['role'] == 'super_admin' else ['super_admin']
    email_column = "to_jsonb(users)->>'email' AS email" if user['role'] == 'super_admin' else 'NULL::text AS email'
    with account_connection() as db:
        return db.execute(f"""SELECT user_id::text,first_name,last_name,role,{email_column} FROM public.users
            WHERE is_active AND user_id<>%s AND role=ANY(%s)
            AND strpos(lower(concat_ws(' ',first_name,last_name)),lower(%s))>0
            ORDER BY first_name,last_name,user_id LIMIT 200""",
            (user['user_id'], roles, search.strip())).fetchall()


@router.get('/threads')
def threads(archived: bool = False, page: int = Query(1, ge=1, le=10000),
            search: str = Query("", max_length=100),
            mailbox: Literal["all", "inbox", "sent", "unread", "starred"] = "all", user=member):
    uid = user['user_id']
    with account_connection() as db:
        return db.execute("""SELECT t.id,t.kind,t.subject,t.order_id::text,
            concat_ws(' ',p.first_name,p.last_name) AS peer_name,
            CASE WHEN p.role='customer' THEN 'customer' ELSE p.role END AS peer_role,
            unread.total AS unread,
            CASE WHEN t.creator_id=%s THEN t.creator_starred ELSE t.recipient_starred END AS starred,
            latest.preview,coalesce(latest.created_at,t.created_at) AS latest_at
            FROM public.communication_threads t
            JOIN public.users p
            ON p.user_id=CASE WHEN t.creator_id=%s THEN t.recipient_id ELSE t.creator_id END
            LEFT JOIN LATERAL (
                SELECT left(m.body,160) AS preview,m.created_at
                FROM public.communication_messages m WHERE m.thread_id=t.id
                ORDER BY m.created_at DESC,m.id DESC LIMIT 1
            ) latest ON true
            LEFT JOIN LATERAL (
                SELECT count(*) AS total FROM public.communication_messages m
                WHERE m.thread_id=t.id AND m.sender_id<>%s AND m.read_at IS NULL
            ) unread ON true
            WHERE """ + MEMBERSHIP + """ AND
            CASE WHEN t.creator_id=%s THEN t.creator_archived ELSE t.recipient_archived END=%s
            AND strpos(lower(t.subject || ' ' || concat_ws(' ',p.first_name,p.last_name)),lower(%s))>0
            AND CASE %s
              WHEN 'inbox' THEN EXISTS (SELECT 1 FROM public.communication_messages m WHERE m.thread_id=t.id AND m.sender_id<>%s)
              WHEN 'sent' THEN EXISTS (SELECT 1 FROM public.communication_messages m WHERE m.thread_id=t.id AND m.sender_id=%s)
              WHEN 'unread' THEN unread.total>0
              WHEN 'starred' THEN CASE WHEN t.creator_id=%s THEN t.creator_starred ELSE t.recipient_starred END
              ELSE true END
            ORDER BY latest_at DESC,t.id DESC LIMIT 26 OFFSET %s""",
            (uid, uid, uid, *scope(user), uid, archived, search.strip(), mailbox,
             uid, uid, uid, (page-1)*25)).fetchall()


@router.post('/threads', status_code=201, dependencies=write)
def create_thread(payload: NewThread, tasks: BackgroundTasks, user=member):
    uid, role = user['user_id'], user['role']
    with account_connection() as db:
        if role == 'customer':
            if payload.recipient_id is not None:
                raise HTTPException(422, 'Support recipients are assigned by the service.')
            peer = db.execute("""SELECT user_id FROM public.users WHERE role='super_admin' AND is_active
                ORDER BY user_id LIMIT 1""").fetchone()
            kind = 'support'
        else:
            peer = db.execute('SELECT user_id,role FROM public.users WHERE user_id=%s AND is_active',
                              (payload.recipient_id,)).fetchone() if payload.recipient_id else None
            kind = 'support' if role == 'super_admin' and peer and peer['role'] == 'customer' else 'internal'
        if not peer or peer['user_id'] == uid:
            raise HTTPException(422, 'Select an available recipient.')
        if payload.order_id:
            if role == 'super_admin' and peer.get('role') == 'customer':
                order_owner = peer['user_id']
            else:
                order_owner = uid if role == 'customer' else None
            courier_id = uid if role == 'courier' else peer['user_id'] if role == 'super_admin' and peer.get('role') == 'courier' else None
            condition = {
                'customer': ' AND user_id=%s',
                'logistics_manager': " AND (status IN ('confirmed','processing') OR EXISTS (SELECT 1 FROM public.logistics_shipments s WHERE s.order_id=o.order_id))",
            }.get(role, '')
            args = (payload.order_id,)
            if order_owner is not None:
                condition = ' AND user_id=%s'
                args += (order_owner,)
            if courier_id is not None:
                condition = ''' AND EXISTS (SELECT 1 FROM public.logistics_shipments s
                    JOIN public.logistics_courier_staff cs ON cs.user_id=s.assigned_user_id AND cs.courier_id=s.courier_id
                    JOIN public.users cu ON cu.user_id=cs.user_id AND cu.role='courier' AND cu.is_active
                    WHERE s.order_id=o.order_id AND s.assigned_user_id=%s)'''
                args += (courier_id,)
            if not db.execute('SELECT 1 FROM public.customer_orders o WHERE order_id=%s' + condition, args).fetchone():
                raise HTTPException(404, 'Order not found.')
        db.execute("""INSERT INTO public.communication_threads (id,creator_id,recipient_id,kind,subject,order_id)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING""",
            (payload.thread_id, uid, peer['user_id'], kind, payload.subject, payload.order_id))
        thread = require_thread(db, payload.thread_id, user, lock=True)
        if (thread['creator_id'], thread['recipient_id'], thread['kind'], thread['subject'], thread['order_id']) != (
                uid, peer['user_id'], kind, payload.subject, payload.order_id):
            raise HTTPException(409, 'Conversation identifier already used.')
        email = store_message(db, thread, payload, user)
    if email:
        tasks.add_task(send_email,email,'New Retail Studio message','Sign in to Retail Studio to read your message.')
    return {'id': payload.thread_id}


@router.get('/threads/{thread_id}')
def conversation(thread_id: UUID, user=member):
    with account_connection() as db:
        row = require_thread(db, thread_id, user)
        creator = row['creator_id'] == user['user_id']
        return {'subject': row['subject'], 'order_id': str(row['order_id']) if row['order_id'] else None,
                'archived': row['creator_archived'] if creator else row['recipient_archived'],
                'starred': row['creator_starred'] if creator else row['recipient_starred']}


@router.get('/threads/{thread_id}/messages')
def messages(thread_id: UUID, page: int = Query(1, ge=1, le=10000), user=member):
    with account_connection() as db:
        require_thread(db, thread_id, user)
        return db.execute("""SELECT m.id,m.body,m.reply_to,m.created_at,m.read_at,m.attachment_type,
            m.sender_id::text,concat_ws(' ',u.first_name,u.last_name) AS sender_name,u.role AS sender_role,
            left(quoted.body,160) AS reply_preview, octet_length(m.attachment_data) AS attachment_size
            FROM public.communication_messages m JOIN public.users u ON u.user_id=m.sender_id
            LEFT JOIN public.communication_messages quoted ON quoted.thread_id=m.thread_id AND quoted.id=m.reply_to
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
def reply(thread_id: UUID, payload: NewMessage, tasks: BackgroundTasks, user=member):
    with account_connection() as db:
        email=store_message(db, require_thread(db, thread_id, user, lock=True), payload, user)
    if email:
        tasks.add_task(send_email,email,'New Retail Studio message','Sign in to Retail Studio to read your message.')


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
def update_preferences(thread_id: UUID, payload: ConversationPreference, user=member):
    if payload.archived is None and payload.starred is None:
        raise HTTPException(422, 'Specify an archive or star preference.')
    with account_connection() as db:
        thread = require_thread(db, thread_id, user, lock=True)
        member_side = 'creator' if thread['creator_id'] == user['user_id'] else 'recipient'
        db.execute(f"""UPDATE public.communication_threads SET
            {member_side}_archived=coalesce(%s,{member_side}_archived),
            {member_side}_starred=coalesce(%s,{member_side}_starred) WHERE id=%s""",
            (payload.archived, payload.starred, thread_id))


@router.get('/notifications')
def notifications(unread: bool = False, page: int = Query(1, ge=1, le=10000), user=member):
    uid = user['user_id']
    with account_connection() as db:
        row = db.execute("""WITH prefs AS (
                SELECT coalesce(to_jsonb(u)->'notification_preferences','{}'::jsonb) AS value
                FROM public.users u WHERE u.user_id=%s
            ), notification_counts AS (
                SELECT count(*) AS total,count(*) FILTER (WHERE thread_id IS NOT NULL) AS conversations
                FROM public.communication_notifications
                WHERE recipient_id=%s AND recipient_role=%s AND read_at IS NULL
            ), message_count AS (
                SELECT count(*) AS total FROM public.communication_threads t
                JOIN public.communication_messages m ON m.thread_id=t.id
                WHERE """ + MEMBERSHIP + """ AND m.sender_id<>%s AND m.read_at IS NULL
            ), listed AS (
                SELECT coalesce(jsonb_agg(to_jsonb(page_rows) ORDER BY page_rows.created_at DESC,page_rows.event_key DESC),'[]'::jsonb) AS items
                FROM (SELECT event_key,category,title,thread_id,order_id::text AS order_id,created_at,read_at
                    FROM public.communication_notifications
                    WHERE recipient_id=%s AND recipient_role=%s AND (NOT %s OR read_at IS NULL)
                    ORDER BY created_at DESC,event_key DESC LIMIT 26 OFFSET %s) page_rows
            )
            SELECT CASE WHEN coalesce((prefs.value->>'in_app')::boolean,true) THEN notification_counts.total ELSE 0 END AS unread,
                CASE WHEN coalesce((prefs.value->>'in_app')::boolean,true) THEN notification_counts.conversations ELSE 0 END AS message_notifications,
                CASE WHEN coalesce((prefs.value->>'in_app')::boolean,true) AND coalesce((prefs.value->>'message')::boolean,true)
                    THEN message_count.total ELSE 0 END AS unread_messages,
                CASE WHEN coalesce((prefs.value->>'in_app')::boolean,true) THEN listed.items ELSE '[]'::jsonb END AS items
            FROM prefs CROSS JOIN notification_counts CROSS JOIN message_count CROSS JOIN listed""",
            (uid, uid, user['role'], *scope(user), uid, uid, user['role'], unread, (page-1)*25)).fetchone()
        return row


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
    'registered': ('delivery', 'Shipment registered', {}),
    'ready': ('delivery', 'Shipment awaiting pickup', {}),
    'assigned': ('delivery', 'Delivery assigned to a courier', {}),
    'accepted': ('delivery', 'Courier accepted the delivery', {}),
    'rescheduled': ('delivery', 'Delivery rescheduled', {}),
    'picked_up': ('delivery', 'Shipment picked up', {}),
    'in_transit': ('delivery', 'Shipment in transit', {}),
    'out_for_delivery': ('delivery', 'Shipment out for delivery', {}),
    'delivered': ('delivery', 'Order delivered', {'super_admin': 'Shipment delivered'}),
    'failed': ('delivery', 'Delivery attempt failed', {'super_admin': 'Failed delivery needs review'}),
    'cancelled': ('order', 'Order cancelled', {}),
    'returned': ('delivery', 'Shipment returned', {'super_admin': 'Shipment returned'}),
    'return_recorded': ('order', 'An order return was recorded', {}),
    'refund_recorded': ('payment', 'An order refund was recorded', {}),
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
            AND coalesce((to_jsonb(users)->'notification_preferences'->>'in_app')::boolean,true)
            AND coalesce((to_jsonb(users)->'notification_preferences'->>%s)::boolean,true)
            ON CONFLICT (recipient_id,event_key) DO NOTHING""",
            (key, category, staff_title, order_id, role, preference_category(category)))
