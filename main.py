#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
💌 SMS Onay Botu — tek dosya, aiogram 3

Özellikler
----------
• Katalog: servis → ülke → numara, stok yönetimi
• Otomatik ödeme: Telegram Stars (anlık) + Papara / IBAN / TRC20 (dekont onaylı)
• Otomatik teslim: ödeme onaylanınca numara atanır, kod otomatik/manüel iletilir
• Profesyonel admin paneli: istatistik, kullanıcı, stok, sipariş, ödeme, metin, buton,
  promosyon, bakiye, ban, duyuru, ayarlar
• Her mesaj ve buton için premium emoji (custom_emoji) desteği — panelden ayarlanır
• 10 dakikada bir backup grubuna otomatik yedek + yedek listesinden geri yükleme
• Tüm ayarlar/ metinler / emojiler yedeğe dahildir

Gerekli: pip install aiogram aiosqlite
Env: BOT_TOKEN, ADMIN_IDS, BACKUP_CHAT_ID (ops.), DB_PATH, BACKUP_INTERVAL, KEEP_BACKUPS
"""

import asyncio
import contextlib
import io
import logging
import os
import random
import re
import sqlite3
import tempfile
import time

import aiosqlite
from bisect import bisect_left

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ContentType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    MessageEntity,
    PreCheckoutQuery,
)

# ─────────────────────────── yapılandırma ───────────────────────────

BOT_TOKEN = os.getenv("BOT_TOKEN", "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8").strip()
ADMIN_IDS = {int(x) for x in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", "9195108334")) if x.strip().isdigit()}
DB_PATH = os.getenv("DB_PATH", "data/smsbot.db")
BACKUP_CHAT_ID = int(os.getenv("BACKUP_CHAT_ID", "0") or 0)
BACKUP_INTERVAL = int(os.getenv("BACKUP_INTERVAL", "600"))
KEEP_BACKUPS = int(os.getenv("KEEP_BACKUPS", "30"))

os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("smsbot")

bot: Bot = None  # type: ignore
router = Router()

# ─────────────────────────── metin motoru ───────────────────────────

VAR_RE = re.compile(r"\{([a-z0-9_]+)\}")
TAG_RE = re.compile(r"<(/?)(b|strong|i|em|u|ins|s|strike|del|code|pre|a|tg-emoji)([^>]*)>")

TAG_TYPE = {
    "b": "bold", "strong": "bold",
    "i": "italic", "em": "italic",
    "u": "underline", "ins": "underline",
    "s": "strikethrough", "strike": "strikethrough", "del": "strikethrough",
    "code": "code", "pre": "pre",
    "a": "text_link",
    "tg-emoji": "custom_emoji",
}


def html_to_entities(src: str):
    """Basit HTML → (text, entities). Premium emoji için <tg-emoji emoji-id="...">.</summary>"""
    parts, ents, stack = [], [], []
    pos, cur = 0, 0
    for m in TAG_RE.finditer(src):
        chunk = src[pos:m.start()]
        parts.append(chunk)
        cur += len(chunk)
        closing, tag, attrs = m.group(1), m.group(2).lower(), m.group(3) or ""
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == tag:
                    start, extra = stack.pop(i)
                    if cur - start > 0:
                        ents.append({**extra, "offset": start, "length": cur - start})
                    break
        else:
            extra = {}
            if tag == "a":
                href = re.search(r'href="([^"]+)"', attrs)
                if not href:
                    pos = m.end()
                    continue
                extra["url"] = href.group(1)
            elif tag == "tg-emoji":
                eid = re.search(r'emoji-id="([^"]+)"', attrs)
                if not eid:
                    pos = m.end()
                    continue
                extra["custom_emoji_id"] = eid.group(1)
            stack.append((tag, {"type": TAG_TYPE[tag], **extra}))
        pos = m.end()
    tail = src[pos:]
    parts.append(tail)
    return "".join(parts), ents


def apply_vars(body: str, ents, variables: dict):
    out, mapping, pos = [], [], 0
    for m in VAR_RE.finditer(body):
        while pos < m.start():
            out.append(body[pos]); mapping.append(pos); pos += 1
        rep = variables.get(m.group(1), "")
        for ch in str(rep):
            out.append(ch); mapping.append(m.start())
        pos = m.end()
    while pos < len(body):
        out.append(body[pos]); mapping.append(pos); pos += 1
    text = "".join(out)
    result = []
    for e in ents:
        s = bisect_left(mapping, e["offset"])
        en = bisect_left(mapping, e["offset"] + e["length"])
        if en <= s:
            continue
        result.append({**e, "offset": s, "length": en - s})
    return text, result


def to_entities(data):
    out = []
    for e in data or []:
        kw = {"type": e["type"], "offset": e["offset"], "length": e["length"]}
        if e.get("url"):
            kw["url"] = e["url"]
        if e.get("custom_emoji_id"):
            kw["custom_emoji_id"] = e["custom_emoji_id"]
        if e.get("language"):
            kw["language"] = e["language"]
        out.append(MessageEntity(**kw))
    return out or None


def ser_entities(msg: Message):
    data = []
    for e in msg.entities or []:
        d = {"type": e.type, "offset": e.offset, "length": e.length}
        if e.url:
            d["url"] = e.url
        if e.custom_emoji_id:
            d["custom_emoji_id"] = e.custom_emoji_id
        if e.language:
            d["language"] = e.language
        data.append(d)
    return data


# ─────────────────────────── varsayılan metinler ───────────────────────────

DEFAULTS = {
    "welcome": (
        "💌 <b>{bot_name}</b>'a hoş geldin, {name}!\n\n"
        "📲 Tek kullanımlık SMS onay numaraları — saniyeler içinde teslim.\n"
        "💰 Bakiye: <b>{balance} ₺</b>\n\n"
        "Aşağıdan katalog, bakiye ve siparişlerine ulaşabilirsin."
    ),
    "catalog": "🛍 <b>Servisler</b>\n\nSMS onay almak istediğin servisi seç:",
    "catalog_empty": "😕 Şu an aktif servis yok. Birazdan tekrar bak.",
    "country_header": "🌍 <b>{service}</b>\n\nÜlke seç — fiyatlar ülkeye göre değişir:",
    "country_empty": "😕 Bu servis için stok yok.",
    "product": (
        "🧾 <b>Sipariş özeti</b>\n\n"
        "• Servis: <b>{service}</b>\n• Ülke: {country}\n• Fiyat: <b>{price} ₺</b>\n"
        "• Stok: {stock} adet\n\nOnaylıyor musun?"
    ),
    "buy_ok": (
        "✅ <b>Sipariş #{order}</b> oluşturuldu.\n\n"
        "📞 Numara: <code>{phone}</code>\n\n"
        "SMS kodu geldiğinde buraya düşecek. Bu ekranı açık tut."
    ),
    "code_arrived": (
        "🔔 <b>Sipariş #{order} — kod geldi!</b>\n\n"
        "📞 <code>{phone}</code>\n🔑 Kod: <code>{code}</code>\n\n"
        "Kodu ilgili servise gir. Sipariş kapandı."
    ),
    "no_stock": "😕 Bu ülke için stok bitti.",
    "insufficient": (
        "💸 Bakiyen yetersiz.\n\nGerekli: <b>{price} ₺</b>\nMevcut: <b>{balance} ₺</b>\n\n"
        "Bakiye yükle veya farklı bir ödeme yöntemi seç."
    ),
    "pay_menu": (
        "💳 <b>Sipariş #{order}</b> — {price} ₺\n\n"
        "⚡ <b>Stars</b>: anında onay, anında teslim\n"
        "🧾 <b>Havale / Papara / Kripto</b>: dekont gönder, admin onaylar"
    ),
    "pay_details": (
        "🧾 <b>Ödeme bilgileri</b> — {price} ₺\n\n"
        "{details}\n\n"
        "Açıklamaya <b>{code}</b> yaz. Ödeme sonrası <b>dekont ekran görüntüsünü</b> buraya gönder."
    ),
    "pay_wait_receipt": "📤 Dekontu (ekran görüntüsü) buraya gönder.",
    "pay_pending": "⏳ Dekontun alındı, admin onayı bekleniyor. Onaylanınca otomatik teslim edilir.",
    "pay_approved": "✅ Ödemen onaylandı! Sipariş #{order} işleme alındı.",
    "pay_rejected": "❌ Ödemen reddedildi. Sipariş #{order}.\n\n{reason}",
    "balance": "💰 <b>Bakiyen</b>\n\n{balance} ₺\n\nBakiye yükle veya siparişlerine bak.",
    "topup_menu": "💳 <b>Bakiye yükle</b>\n\nTutar seç veya kendin yaz:",
    "topup_ask": "✍️ Yüklenecek tutarı yaz (min {min} ₺):",
    "topup_bad": "❗️ Geçersiz tutar. {min} – {max} ₺ arası olmalı.",
    "orders": "📦 <b>Siparişlerin</b>\n\nBir siparişe dokun:",
    "orders_empty": "📭 Henüz siparişin yok.",
    "order_item": (
        "📦 <b>Sipariş #{order}</b>\n\n"
        "• Servis: {service}\n• Ülke: {country}\n• Fiyat: {price} ₺\n"
        "• Durum: {status}\n• Numara: <code>{phone}</code>\n• Kod: {code}"
    ),
    "order_cancelled": "🗑 Sipariş #{order} iptal edildi, numara stoğa döndü.",
    "support": "🛟 <b>Destek</b>\n\n{text}",
    "banned": "🚫 Hesabın askıya alındı. Destek: {support}",
    "maintenance": "🛠 <b>Bakımdayız.</b>\n\nKısa süre içinde döneceğiz.",
    "admin_home": "🛠 <b>Admin paneli</b>\n\n{stats}",
    "admin_denied": "🚫 Yetkin yok.",
    "admin_saved": "✅ Kaydedildi.",
    "admin_text_ask": (
        "✍️ <b>{label}</b> için yeni metni gönder.\n\n"
        "Değişkenler: {vars}\n\n"
        "Premium emoji eklemek için emojiyi kopyalayıp mesaja yapıştır — "
        "custom emoji olduğu gibi saklanır. İptal: /iptal"
    ),
    "admin_btn_ask": (
        "🔤 <b>{label}</b> butonu için yeni etiket gönder.\n\n"
        "Premium emoji kullanamıyorsan normal emoji yaz, buton metnine eklenir. İptal: /iptal"
    ),
    "admin_stock_ask": "📞 <b>{service} / {country}</b> için numaraları gönder (her satıra bir numara).",
    "admin_stock_done": "✅ {n} numara stoğa eklendi.",
    "admin_broadcast_ask": "📢 Duyuru mesajını gönder. Premium emoji desteklenir. İptal: /iptal",
    "admin_broadcast_done": "📢 Duyuru: {ok} gönderim, {fail} hata.",
    "admin_restore_ask": "📥 Yedek <code>.db</code> dosyasını gönder. Mevcut veri yedeklenip değiştirilecek.",
    "admin_restore_done": "✅ Yedek geri yüklendi ({n} kullanıcı, {o} sipariş).",
    "admin_restore_bad": "❌ Geçersiz yedek dosyası.",
    "admin_code_ask": "🔑 <b>Sipariş #{order}</b> için kodu gönder.",
    "admin_give_ask": "💰 <b>{name}</b> için eklenecek bakiyeyi yaz (eksi değer düşer).",
    "admin_promo_ask": "🎟 Kod, indirim yüzdesi ve limiti şu biçimde gönder:\n<code>KOD 10 100</code>",
}

TEXT_LABELS = {
    "welcome": "Karşılama",
    "catalog": "Katalog başlığı",
    "catalog_empty": "Katalog boş",
    "country_header": "Ülke seçimi başlığı",
    "country_empty": "Ülke stoğu boş",
    "product": "Ürün onay ekranı",
    "buy_ok": "Sipariş oluştu",
    "code_arrived": "Kod teslimi",
    "no_stock": "Stok yok",
    "insufficient": "Bakiye yetersiz",
    "pay_menu": "Ödeme yöntemi menüsü",
    "pay_details": "Ödeme bilgileri",
    "pay_wait_receipt": "Dekont iste",
    "pay_pending": "Ödeme beklemede",
    "pay_approved": "Ödeme onaylandı",
    "pay_rejected": "Ödeme reddedildi",
    "balance": "Bakiye ekranı",
    "topup_menu": "Bakiye yükleme menüsü",
    "topup_ask": "Tutar sor",
    "topup_bad": "Geçersiz tutar",
    "orders": "Sipariş listesi",
    "orders_empty": "Sipariş yok",
    "order_item": "Sipariş detayı",
    "order_cancelled": "Sipariş iptal",
    "support": "Destek",
    "banned": "Banlı kullanıcı",
    "maintenance": "Bakım modu",
    "admin_home": "Admin paneli",
}

DEFAULT_BUTTONS = [
    ("btn_catalog", "Katalog", "🛍", 0),
    ("btn_balance", "Bakiye", "💰", 1),
    ("btn_orders", "Siparişlerim", "📦", 2),
    ("btn_topup", "Bakiye Yükle", "💳", 3),
    ("btn_support", "Destek", "🛟", 4),
    ("btn_admin", "Admin", "🛠", 5),
]

CB_MAP = {
    "btn_catalog": "u:cat",
    "btn_balance": "u:bal",
    "btn_orders": "u:orders",
    "btn_topup": "u:topup",
    "btn_support": "u:support",
    "btn_admin": "adm:home",
}

SETTING_DEFAULTS = {
    "maintenance": "0",
    "auto_demo": "1",
    "demo_delay": "25",
    "reserve_minutes": "30",
    "stars_rate": "1.0",
    "min_topup": "10",
    "max_topup": "10000",
    "support": "@destek",
    "channel": "",
    "papara": "",
    "iban": "",
    "trc20": "",
    "ref_percent": "5",
    "backup_chat_id": str(BACKUP_CHAT_ID),
}

# ─────────────────────────── veritabanı ───────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  tg_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
  balance REAL DEFAULT 0, is_banned INTEGER DEFAULT 0,
  ref_by INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS services(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, emoji TEXT DEFAULT '',
  active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS countries(
  id INTEGER PRIMARY KEY AUTOINCREMENT, service_id INTEGER, name TEXT,
  flag TEXT DEFAULT '', price REAL DEFAULT 0, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS stock(
  id INTEGER PRIMARY KEY AUTOINCREMENT, country_id INTEGER, phone TEXT,
  status TEXT DEFAULT 'free', order_id INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, service_id INTEGER,
  country_id INTEGER, stock_id INTEGER, phone TEXT, price REAL,
  status TEXT DEFAULT 'await_pay', code TEXT, created_at INTEGER,
  reserved_until INTEGER, paid_at INTEGER, done_at INTEGER);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL,
  method TEXT, status TEXT DEFAULT 'pending', order_id INTEGER,
  file_id TEXT, payload TEXT, created_at INTEGER, decided_at INTEGER);
CREATE TABLE IF NOT EXISTS texts(key TEXT PRIMARY KEY, body TEXT, entities TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS buttons(
  key TEXT PRIMARY KEY, label TEXT, emoji TEXT DEFAULT '',
  active INTEGER DEFAULT 1, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS backups(id INTEGER PRIMARY KEY AUTOINCREMENT,
  file_id TEXT, size INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT,
  tg_id INTEGER, action TEXT, detail TEXT, created_at INTEGER);
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY, discount INTEGER DEFAULT 0,
  uses INTEGER DEFAULT 0, limit_uses INTEGER DEFAULT 0, active INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS idx_stock ON stock(country_id, status);
CREATE INDEX IF NOT EXISTS idx_orders ON orders(status);
"""


@contextlib.asynccontextmanager
async def db():
    conn = await aiosqlite.connect(DB_PATH)
    conn.row_factory = aiosqlite.Row
    try:
        yield conn
        await conn.commit()
    finally:
        await conn.close()


async def init_db():
    async with aiosqlite.connect(DB_PATH) as conn:
        await conn.executescript(SCHEMA)
        await conn.commit()
    async with db() as c:
        for k, v in SETTING_DEFAULTS.items():
            await c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        for key, label, emoji, sort in DEFAULT_BUTTONS:
            await c.execute(
                "INSERT OR IGNORE INTO buttons(key,label,emoji,active,sort) VALUES(?,?,?,1,?)",
                (key, label, emoji, sort),
            )
        cur = await c.execute("SELECT COUNT(*) FROM texts")
        if (await cur.fetchone())[0] == 0:
            for key, body in DEFAULTS.items():
                text, ents = html_to_entities(body)
                await c.execute(
                    "INSERT INTO texts(key,body,entities) VALUES(?,?,?)",
                    (key, text, _json(ents)),
                )
        cur = await c.execute("SELECT COUNT(*) FROM services")
        if (await cur.fetchone())[0] == 0:
            for name, emoji in (("Telegram", "✈️"), ("WhatsApp", "🟢"), ("Instagram", "📸")):
                cur2 = await c.execute(
                    "INSERT INTO services(name,emoji,active,sort) VALUES(?,?,1,0)", (name, emoji)
                )
                sid = cur2.lastrowid
                for country, flag, price in (
                    ("Türkiye", "🇹🇷", 12.0), ("Rusya", "🇷🇺", 9.0), ("Endonezya", "🇮🇩", 7.5)
                ):
                    await c.execute(
                        "INSERT INTO countries(service_id,name,flag,price,active) VALUES(?,?,?,?,1)",
                        (sid, country, flag, price),
                    )


def _json(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


def _loads(raw):
    import json
    try:
        return json.loads(raw or "[]")
    except Exception:
        return []


# ─────────────────────────── ayar / metin yardımcıları ───────────────────────────

async def get_setting(key: str, default: str = "") -> str:
    async with db() as c:
        cur = await c.execute("SELECT value FROM settings WHERE key=?", (key,))
        row = await cur.fetchone()
    return row["value"] if row else default


async def set_setting(key: str, value: str):
    async with db() as c:
        await c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


async def get_text_row(key: str):
    async with db() as c:
        cur = await c.execute("SELECT body,entities FROM texts WHERE key=?", (key,))
        row = await cur.fetchone()
    if row:
        return row["body"], _loads(row["entities"])
    body = DEFAULTS.get(key, f"[{key}]")
    return html_to_entities(body)


async def render(key: str, **variables):
    body, ents = await get_text_row(key)
    text, ents = apply_vars(body, ents, variables)
    return text, ents


async def send_text(chat_id: int, key: str, reply_markup=None, **variables) -> Message:
    text, ents = await render(key, **variables)
    return await bot.send_message(
        chat_id, text, entities=to_entities(ents),
        reply_markup=reply_markup, disable_web_page_preview=True,
    )


async def edit_text(cb: CallbackQuery, key: str, reply_markup=None, **variables):
    text, ents = await render(key, **variables)
    try:
        await cb.message.edit_text(
            text, entities=to_entities(ents),
            reply_markup=reply_markup, disable_web_page_preview=True,
        )
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


async def log_action(tg_id: int, action: str, detail: str = ""):
    async with db() as c:
        await c.execute(
            "INSERT INTO logs(tg_id,action,detail,created_at) VALUES(?,?,?,?)",
            (tg_id, action, detail, int(time.time())),
        )


async def is_admin(tg_id: int) -> bool:
    return tg_id in ADMIN_IDS


def money(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def fmt_ts(ts: int) -> str:
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))


# ─────────────────────────── klavyeler ───────────────────────────

async def main_menu_kb(tg_id: int) -> InlineKeyboardMarkup:
    async with db() as c:
        cur = await c.execute("SELECT key,label,emoji FROM buttons WHERE active=1 ORDER BY sort")
        rows = await cur.fetchall()
    buf, out = [], []
    for row in rows:
        if row["key"] == "btn_admin" and not await is_admin(tg_id):
            continue
        label = f"{row['emoji']} {row['label']}".strip()
        buf.append(InlineKeyboardButton(text=label, callback_data=CB_MAP[row["key"]]))
        if len(buf) == 2:
            out.append(buf)
            buf = []
    if buf:
        out.append(buf)
    return InlineKeyboardMarkup(inline_keyboard=out)


def back_kb(target: str, label: str = "‹ Geri") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label, callback_data=target)]])


# ─────────────────────────── kullanıcı kaydı ───────────────────────────

async def ensure_user(msg_or_cb) -> dict:
    user = msg_or_cb.from_user
    async with db() as c:
        cur = await c.execute("SELECT * FROM users WHERE tg_id=?", (user.id,))
        row = await cur.fetchone()
        if not row:
            await c.execute(
                "INSERT INTO users(tg_id,username,first_name,created_at) VALUES(?,?,?,?)",
                (user.id, user.username, user.first_name, int(time.time())),
            )
            cur = await c.execute("SELECT * FROM users WHERE tg_id=?", (user.id,))
            row = await cur.fetchone()
        else:
            await c.execute(
                "UPDATE users SET username=?, first_name=? WHERE tg_id=?",
                (user.username, user.first_name, user.id),
            )
    return dict(row)


# ─────────────────────────── FSM ───────────────────────────

class Adm(StatesGroup):
    text_value = State()
    btn_label = State()
    add_service = State()
    add_country = State()
    add_stock = State()
    broadcast = State()
    restore = State()
    setting = State()
    promo = State()
    give_balance = State()
    send_code = State()
    search_user = State()
    topup_amount = State()
    receipt = State()


# ─────────────────────────── kullanıcı akışı ───────────────────────────

@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    user = await ensure_user(msg)
    if user["is_banned"]:
        await send_text(msg.chat.id, "banned", support=await get_setting("support"))
        return
    if await get_setting("maintenance") == "1" and not await is_admin(msg.from_user.id):
        await send_text(msg.chat.id, "maintenance")
        return

    args = msg.text.split(maxsplit=1)
    if len(args) > 1 and args[1].isdigit():
        ref = int(args[1])
        if ref != msg.from_user.id:
            async with db() as c:
                await c.execute("UPDATE users SET ref_by=? WHERE tg_id=? AND ref_by IS NULL", (ref, user["id"]))

    await send_text(
        msg.chat.id, "welcome",
        reply_markup=await main_menu_kb(msg.from_user.id),
        bot_name=(await bot.get_me()).first_name,
        name=msg.from_user.first_name,
        balance=money(user["balance"]),
    )


@router.callback_query(F.data == "u:home")
async def cb_home(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    user = await ensure_user(cb)
    await edit_text(
        cb, "welcome", reply_markup=await main_menu_kb(cb.from_user.id),
        bot_name=(await bot.get_me()).first_name,
        name=cb.from_user.first_name, balance=money(user["balance"]),
    )
    await cb.answer()


@router.callback_query(F.data == "u:cat")
async def cb_catalog(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM services WHERE active=1 ORDER BY sort,id")
        services = await cur.fetchall()
    if not services:
        await edit_text(cb, "catalog_empty", reply_markup=back_kb("u:home"))
        await cb.answer()
        return
    rows = []
    for s in services:
        cur = await c.execute(
            "SELECT COUNT(*) FROM stock st JOIN countries co ON co.id=st.country_id "
            "WHERE co.service_id=? AND st.status='free'", (s["id"],)
        )
        n = (await cur.fetchone())[0]
        rows.append([InlineKeyboardButton(
            text=f"{s['emoji']} {s['name']} · {n}", callback_data=f"u:svc:{s['id']}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="u:home")])
    await edit_text(cb, "catalog", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("u:svc:"))
async def cb_service(cb: CallbackQuery):
    sid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM services WHERE id=? AND active=1", (sid,))
        service = await cur.fetchone()
        cur = await c.execute("SELECT * FROM countries WHERE service_id=? AND active=1 ORDER BY price", (sid,))
        countries = await cur.fetchall()
    if not service:
        await cb.answer("Servis kapalı", show_alert=True)
        return
    rows = []
    for co in countries:
        cur = await c.execute(
            "SELECT COUNT(*) FROM stock WHERE country_id=? AND status='free'", (co["id"],))
        n = (await cur.fetchone())[0]
        if n == 0:
            continue
        rows.append([InlineKeyboardButton(
            text=f"{co['flag']} {co['name']} — {money(co['price'])} ₺ · {n}",
            callback_data=f"u:cty:{sid}:{co['id']}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="u:cat")])
    if len(rows) == 1:
        await edit_text(cb, "country_empty", reply_markup=back_kb("u:cat"))
    else:
        await edit_text(cb, "country_header",
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                        service=service["name"])
    await cb.answer()


@router.callback_query(F.data.startswith("u:cty:"))
async def cb_country(cb: CallbackQuery):
    _, _, sid, cid = cb.data.split(":")
    async with db() as c:
        cur = await c.execute(
            "SELECT co.*, s.name AS sname, s.emoji AS semoji FROM countries co "
            "JOIN services s ON s.id=co.service_id WHERE co.id=?", (int(cid),))
        co = await cur.fetchone()
        cur = await c.execute("SELECT COUNT(*) FROM stock WHERE country_id=? AND status='free'", (int(cid),))
        n = (await cur.fetchone())[0]
    if not co or n == 0:
        await cb.answer("Stok bitti", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Satın al", callback_data=f"u:buy:{cid}")],
        [InlineKeyboardButton(text="‹ Geri", callback_data=f"u:svc:{sid}")],
    ])
    await edit_text(cb, "product", reply_markup=kb,
                    service=f"{co['semoji']} {co['sname']}",
                    country=f"{co['flag']} {co['name']}",
                    price=money(co["price"]), stock=n)
    await cb.answer()


async def take_stock(cid: int):
    async with db() as c:
        cur = await c.execute(
            "SELECT * FROM stock WHERE country_id=? AND status='free' ORDER BY id LIMIT 1", (cid,))
        row = await cur.fetchone()
        if not row:
            return None
        await c.execute("UPDATE stock SET status='reserved' WHERE id=?", (row["id"],))
        return dict(row)


async def create_order(user_id: int, cid: int, status: str):
    async with db() as c:
        cur = await c.execute(
            "SELECT co.*, s.name AS sname FROM countries co JOIN services s ON s.id=co.service_id "
            "WHERE co.id=?", (cid,))
        co = await cur.fetchone()
    stock = await take_stock(cid)
    if not stock:
        return None, None
    reserve = int(time.time()) + int(await get_setting("reserve_minutes", "30")) * 60
    async with db() as c:
        cur = await c.execute(
            "INSERT INTO orders(user_id,service_id,country_id,stock_id,phone,price,status,created_at,reserved_until)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (user_id, co["service_id"], cid, stock["id"], stock["phone"], co["price"],
             status, int(time.time()), reserve),
        )
        oid = cur.lastrowid
        await c.execute("UPDATE stock SET order_id=? WHERE id=?", (oid, stock["id"]))
    return oid, co


@router.callback_query(F.data.startswith("u:buy:"))
async def cb_buy(cb: CallbackQuery):
    user = await ensure_user(cb)
    if user["is_banned"]:
        await cb.answer("Hesabın askıda", show_alert=True)
        return
    cid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute(
            "SELECT co.*, s.name AS sname FROM countries co JOIN services s ON s.id=co.service_id "
            "WHERE co.id=?", (cid,))
        co = await cur.fetchone()
    if not co:
        await cb.answer("Ülke bulunamadı", show_alert=True)
        return

    if user["balance"] >= co["price"]:
        oid, _ = await create_order(user["id"], cid, "waiting_code")
        if not oid:
            await cb.answer("Stok bitti", show_alert=True)
            return
        async with db() as c:
            await c.execute("UPDATE users SET balance=balance-? WHERE tg_id=?", (co["price"], user["id"]))
            await c.execute("UPDATE orders SET paid_at=? WHERE id=?", (int(time.time()), oid))
            cur = await c.execute("SELECT phone FROM orders WHERE id=?", (oid,))
            phone = (await cur.fetchone())["phone"]
        await edit_text(cb, "buy_ok", reply_markup=back_kb("u:orders", "📦 Siparişlerim"),
                        order=oid, phone=phone)
        await cb.answer("Satın alındı")
        await notify_admins(f"🆕 <b>Bakiye ile satış</b>\nSipariş #{oid} · {phone} · {money(co['price'])} ₺")
        return

    oid, _ = await create_order(user["id"], cid, "await_pay")
    if not oid:
        await cb.answer("Stok bitti", show_alert=True)
        return
    await show_pay_menu(cb, oid, co["price"])


async def show_pay_menu(cb: CallbackQuery, oid: int, price: float):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ Stars ile öde", callback_data=f"u:pay:{oid}:stars")],
        [InlineKeyboardButton(text="🧾 Havale / Papara / Kripto", callback_data=f"u:pay:{oid}:manual")],
        [InlineKeyboardButton(text="🗑 İptal", callback_data=f"u:cancel:{oid}")],
    ])
    await edit_text(cb, "pay_menu", reply_markup=kb, order=oid, price=money(price))
    await cb.answer()


@router.callback_query(F.data.startswith("u:pay:"))
async def cb_pay(cb: CallbackQuery, state: FSMContext):
    _, _, oid, method = cb.data.split(":")
    oid = int(oid)
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",
                              (oid, cb.from_user.id))
        order = await cur.fetchone()
    if not order or order["status"] != "await_pay":
        await cb.answer("Sipariş ödeme beklemiyor", show_alert=True)
        return

    if method == "stars":
        rate = float(await get_setting("stars_rate", "1.0") or 1)
        stars = max(1, int(round(order["price"] * rate)))
        async with db() as c:
            cur = await c.execute(
                "INSERT INTO payments(user_id,amount,method,status,order_id,payload,created_at)"
                " VALUES(?,?,?,'pending',?,?,?)",
                (cb.from_user.id, order["price"], "stars", oid, "", int(time.time())),
            )
            pid = cur.lastrowid
            await c.execute("UPDATE payments SET payload=? WHERE id=?", (f"pay:{pid}", pid))
        await bot.send_invoice(
            cb.from_user.id,
            title=f"Sipariş #{oid}",
            description=f"SMS onay · {money(order['price'])} ₺",
            payload=f"pay:{pid}",
            currency="XTR",
            prices=[LabeledPrice(label=f"Sipariş #{oid}", amount=stars)],
        )
        await cb.answer("Fatura gönderildi")
        return

    details = []
    if await get_setting("papara"):
        details.append(f"💳 <b>Papara</b>: <code>{await get_setting('papara')}</code>")
    if await get_setting("iban"):
        details.append(f"🏦 <b>IBAN</b>: <code>{await get_setting('iban')}</code>")
    if await get_setting("trc20"):
        details.append(f"🪙 <b>TRC20</b>: <code>{await get_setting('trc20')}</code>")
    if not details:
        details.append("ℹ️ Ödeme bilgileri için desteğe yaz.")
    await state.set_state(Adm.receipt)
    await state.update_data(order_id=oid)
    await edit_text(cb, "pay_details", reply_markup=back_kb(f"u:orders", "📦 Siparişlerim"),
                    price=money(order["price"]), details="\n\n".join(details),
                    code=f"SMS{oid}")
    await cb.answer()


@router.message(Adm.receipt, F.content_type == ContentType.PHOTO)
async def receipt_photo(msg: Message, state: FSMContext):
    data = await state.get_data()
    oid = data.get("order_id")
    await state.clear()
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, msg.from_user.id))
        order = await cur.fetchone()
    if not order:
        await msg.answer("Sipariş bulunamadı.")
        return
    file_id = msg.photo[-1].file_id
    async with db() as c:
        cur = await c.execute(
            "INSERT INTO payments(user_id,amount,method,status,order_id,file_id,created_at)"
            " VALUES(?,?,'manual','pending',?,?,?)",
            (msg.from_user.id, order["price"], oid, file_id, int(time.time())),
        )
        pid = cur.lastrowid
    await send_text(msg.chat.id, "pay_pending", reply_markup=back_kb("u:orders", "📦 Siparişlerim"))
    await notify_admins(
        f"🧾 <b>Yeni dekont</b>\nÖdeme #{pid} · Sipariş #{oid} · {money(order['price'])} ₺\n"
        f"Kullanıcı: <code>{msg.from_user.id}</code>",
        photo=file_id, kb=pay_review_kb(pid),
    )


def pay_review_kb(pid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Onayla", callback_data=f"adm:pay:ok:{pid}"),
        InlineKeyboardButton(text="❌ Reddet", callback_data=f"adm:pay:no:{pid}"),
    ]])


@router.callback_query(F.data.startswith("u:cancel:"))
async def cb_cancel(cb: CallbackQuery):
    oid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (oid, cb.from_user.id))
        order = await cur.fetchone()
        if not order or order["status"] != "await_pay":
            await cb.answer("İptal edilemez", show_alert=True)
            return
        await c.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
        await c.execute("UPDATE stock SET status='free', order_id=NULL WHERE id=?", (order["stock_id"],))
    await edit_text(cb, "order_cancelled", reply_markup=back_kb("u:orders", "📦 Siparişlerim"), order=oid)
    await cb.answer("İptal edildi")


@router.callback_query(F.data == "u:bal")
async def cb_balance(cb: CallbackQuery):
    user = await ensure_user(cb)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Bakiye yükle", callback_data="u:topup")],
        [InlineKeyboardButton(text="‹ Geri", callback_data="u:home")],
    ])
    await edit_text(cb, "balance", reply_markup=kb, balance=money(user["balance"]))
    await cb.answer()


@router.callback_query(F.data == "u:topup")
async def cb_topup(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.topup_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{a} ₺", callback_data=f"u:tamt:{a}") for a in (50, 100)],
        [InlineKeyboardButton(text=f"{a} ₺", callback_data=f"u:tamt:{a}") for a in (250, 500)],
        [InlineKeyboardButton(text="‹ Geri", callback_data="u:bal")],
    ])
    await edit_text(cb, "topup_menu", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("u:tamt:"))
async def cb_topup_amount(cb: CallbackQuery, state: FSMContext):
    amount = float(cb.data.split(":")[2])
    await state.clear()
    await start_topup_payment(cb, amount)


async def start_topup_payment(cb: CallbackQuery, amount: float):
    async with db() as c:
        cur = await c.execute(
            "INSERT INTO payments(user_id,amount,method,status,created_at) VALUES(?,?,'stars','pending',?)",
            (cb.from_user.id, amount, int(time.time())),
        )
        pid = cur.lastrowid
        await c.execute("UPDATE payments SET payload=? WHERE id=?", (f"pay:{pid}", pid))
    rate = float(await get_setting("stars_rate", "1.0") or 1)
    stars = max(1, int(round(amount * rate)))
    await bot.send_invoice(
        cb.from_user.id, title="Bakiye yükleme",
        description=f"{money(amount)} ₺ bakiye", payload=f"pay:{pid}",
        currency="XTR", prices=[LabeledPrice(label="Bakiye", amount=stars)],
    )
    await cb.answer("Fatura gönderildi")


@router.message(Adm.topup_amount, F.text)
async def topup_custom(msg: Message, state: FSMContext):
    raw = msg.text.replace(",", ".").strip()
    mn = float(await get_setting("min_topup", "10"))
    mx = float(await get_setting("max_topup", "10000"))
    try:
        amount = float(raw)
    except ValueError:
        await send_text(msg.chat.id, "topup_bad", min=money(mn), max=money(mx))
        return
    if not (mn <= amount <= mx):
        await send_text(msg.chat.id, "topup_bad", min=money(mn), max=money(mx))
        return
    await state.clear()
    await start_topup_payment_cb(msg, amount)


async def start_topup_payment_cb(msg: Message, amount: float):
    async with db() as c:
        cur = await c.execute(
            "INSERT INTO payments(user_id,amount,method,status,created_at) VALUES(?,?,'stars','pending',?)",
            (msg.from_user.id, amount, int(time.time())),
        )
        pid = cur.lastrowid
        await c.execute("UPDATE payments SET payload=? WHERE id=?", (f"pay:{pid}", pid))
    rate = float(await get_setting("stars_rate", "1.0") or 1)
    stars = max(1, int(round(amount * rate)))
    await bot.send_invoice(
        msg.chat.id, title="Bakiye yükleme", description=f"{money(amount)} ₺ bakiye",
        payload=f"pay:{pid}", currency="XTR",
        prices=[LabeledPrice(label="Bakiye", amount=stars)],
    )


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await q.answer(ok=True)


@router.message(F.content_type == ContentType.SUCCESSFUL_PAYMENT)
async def on_paid(msg: Message):
    payload = msg.successful_payment.invoice_payload
    pid = int(payload.split(":")[1])
    async with db() as c:
        cur = await c.execute("SELECT * FROM payments WHERE id=?", (pid,))
        payment = await cur.fetchone()
        if not payment or payment["status"] != "pending":
            return
        await c.execute("UPDATE payments SET status='approved', decided_at=? WHERE id=?",
                        (int(time.time()), pid))
    if payment["order_id"]:
        await approve_order_payment(payment["order_id"], msg.from_user.id)
    else:
        async with db() as c:
            await c.execute("UPDATE users SET balance=balance+? WHERE tg_id=?",
                            (payment["amount"], msg.from_user.id))
        await msg.answer(f"✅ {money(payment['amount'])} ₺ bakiyene eklendi.")
    await notify_admins(f"⚡ <b>Stars ödemesi</b> · {money(payment['amount'])} ₺ · "
                        f"<code>{msg.from_user.id}</code>")


@router.callback_query(F.data == "u:orders")
async def cb_orders(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute(
            "SELECT o.*, s.name AS sname, co.name AS cname FROM orders o "
            "JOIN services s ON s.id=o.service_id JOIN countries co ON co.id=o.country_id "
            "WHERE o.user_id=? ORDER BY o.id DESC LIMIT 15", (cb.from_user.id,))
        orders = await cur.fetchall()
    if not orders:
        await edit_text(cb, "orders_empty", reply_markup=back_kb("u:home"))
        await cb.answer()
        return
    rows = [[InlineKeyboardButton(
        text=f"#{o['id']} · {o['sname']} · {STATUS_TR.get(o['status'], o['status'])}",
        callback_data=f"u:order:{o['id']}")] for o in orders]
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="u:home")])
    await edit_text(cb, "orders", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


STATUS_TR = {
    "await_pay": "ödeme bekliyor", "waiting_code": "kod bekleniyor",
    "done": "tamamlandı", "cancelled": "iptal", "expired": "süresi doldu",
}


@router.callback_query(F.data.startswith("u:order:"))
async def cb_order(cb: CallbackQuery):
    oid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute(
            "SELECT o.*, s.name AS sname, co.name AS cname FROM orders o "
            "JOIN services s ON s.id=o.service_id JOIN countries co ON co.id=o.country_id "
            "WHERE o.id=? AND o.user_id=?", (oid, cb.from_user.id))
        order = await cur.fetchone()
    if not order:
        await cb.answer("Bulunamadı", show_alert=True)
        return
    rows = []
    if order["status"] == "await_pay":
        rows.append([InlineKeyboardButton(text="💳 Ödeme yap", callback_data=f"u:pay:{oid}:manual")])
        rows.append([InlineKeyboardButton(text="🗑 İptal", callback_data=f"u:cancel:{oid}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="u:orders")])
    await edit_text(cb, "order_item", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                    order=oid, service=order["sname"], country=order["cname"],
                    price=money(order["price"]), status=STATUS_TR.get(order["status"], order["status"]),
                    phone=order["phone"], code=order["code"] or "—")
    await cb.answer()


@router.callback_query(F.data == "u:support")
async def cb_support(cb: CallbackQuery):
    await edit_text(cb, "support", reply_markup=back_kb("u:home"),
                    text=await get_setting("support"))
    await cb.answer()


# ─────────────────────────── ödeme onayı + teslim ───────────────────────────

async def approve_order_payment(oid: int, actor: int):
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=?", (oid,))
        order = await cur.fetchone()
        if not order or order["status"] not in ("await_pay", "cancelled"):
            return False
        await c.execute("UPDATE orders SET status='waiting_code', paid_at=? WHERE id=?",
                        (int(time.time()), oid))
        await c.execute("UPDATE stock SET status='reserved', order_id=? WHERE id=?",
                        (oid, order["stock_id"]))
    await send_text(order["user_id"], "pay_approved", order=oid)
    await log_action(actor, "payment_approve", str(oid))
    return True


async def deliver_code(oid: int, code: str):
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=?", (oid,))
        order = await cur.fetchone()
        if not order:
            return
        await c.execute("UPDATE orders SET status='done', code=?, done_at=? WHERE id=?",
                        (code, int(time.time()), oid))
        await c.execute("UPDATE stock SET status='sold' WHERE id=?", (order["stock_id"],))
    await send_text(order["user_id"], "code_arrived", order=oid, phone=order["phone"], code=code)
    await notify_admins(f"🔑 Kod teslim edildi · Sipariş #{oid} · <code>{code}</code>")


# ─────────────────────────── admin panel ───────────────────────────

@router.message(Command("admin"))
async def cmd_admin(msg: Message, state: FSMContext):
    if not await is_admin(msg.from_user.id):
        await msg.answer("Yetkin yok.")
        return
    await state.clear()
    await admin_home_msg(msg)


async def admin_home_msg(msg: Message):
    await send_text(msg.chat.id, "admin_home", reply_markup=admin_home_kb(), stats=await stats_text())


@router.callback_query(F.data == "adm:home")
async def cb_admin_home(cb: CallbackQuery, state: FSMContext):
    if not await is_admin(cb.from_user.id):
        await cb.answer("Yetkin yok", show_alert=True)
        return
    await state.clear()
    await edit_text(cb, "admin_home", reply_markup=admin_home_kb(), stats=await stats_text())
    await cb.answer()


async def stats_text() -> str:
    async with db() as c:
        async def one(sql, *a):
            cur = await c.execute(sql, a)
            return (await cur.fetchone())[0]
        users = await one("SELECT COUNT(*) FROM users")
        today = await one("SELECT COUNT(*) FROM users WHERE created_at>?", int(time.time()) - 86400)
        orders = await one("SELECT COUNT(*) FROM orders")
        done = await one("SELECT COUNT(*) FROM orders WHERE status='done'")
        waiting = await one("SELECT COUNT(*) FROM orders WHERE status='waiting_code'")
        pend = await one("SELECT COUNT(*) FROM payments WHERE status='pending'")
        stock = await one("SELECT COUNT(*) FROM stock WHERE status='free'")
        rev = await one("SELECT COALESCE(SUM(price),0) FROM orders WHERE status='done'")
        bal = await one("SELECT COALESCE(SUM(balance),0) FROM users")
    return (
        f"👥 Kullanıcı: <b>{users}</b> (24s: +{today})\n"
        f"📦 Sipariş: <b>{orders}</b> · tamam: <b>{done}</b> · kod bekleyen: <b>{waiting}</b>\n"
        f"🧾 Bekleyen ödeme: <b>{pend}</b>\n"
        f"📞 Boş stok: <b>{stock}</b>\n"
        f"💰 Ciro: <b>{money(rev)} ₺</b> · kullanıcı bakiyesi: <b>{money(bal)} ₺</b>"
    )


def admin_home_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 İstatistik", callback_data="adm:stats"),
         InlineKeyboardButton(text="🧾 Ödemeler", callback_data="adm:pays")],
        [InlineKeyboardButton(text="📦 Siparişler", callback_data="adm:orders"),
         InlineKeyboardButton(text="📞 Stok", callback_data="adm:stock")],
        [InlineKeyboardButton(text="🛍 Servisler", callback_data="adm:svcs"),
         InlineKeyboardButton(text="👥 Kullanıcılar", callback_data="adm:users")],
        [InlineKeyboardButton(text="📝 Metinler", callback_data="adm:texts"),
         InlineKeyboardButton(text="🔤 Butonlar", callback_data="adm:btns")],
        [InlineKeyboardButton(text="💾 Yedekler", callback_data="adm:backup"),
         InlineKeyboardButton(text="⚙️ Ayarlar", callback_data="adm:settings")],
        [InlineKeyboardButton(text="🎟 Promosyonlar", callback_data="adm:promos"),
         InlineKeyboardButton(text="📢 Duyuru", callback_data="adm:bc")],
        [InlineKeyboardButton(text="‹ Kapat", callback_data="u:home")],
    ])


@router.callback_query(F.data == "adm:stats")
async def cb_stats(cb: CallbackQuery):
    await edit_text(cb, "admin_home", reply_markup=back_kb("adm:home"), stats=await stats_text())
    await cb.answer()


@router.callback_query(F.data == "adm:pays")
async def cb_pays(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute(
            "SELECT p.*, u.first_name FROM payments p LEFT JOIN users u ON u.tg_id=p.user_id "
            "WHERE p.status='pending' ORDER BY p.id LIMIT 10")
        rows_ = await cur.fetchall()
    rows = []
    for p in rows_:
        rows.append([InlineKeyboardButton(
            text=f"#{p['id']} · {money(p['amount'])} ₺ · {p['method']}",
            callback_data=f"adm:payview:{p['id']}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text(
        f"🧾 <b>Bekleyen ödemeler</b> ({len(rows_)})", parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:payview:"))
async def cb_payview(cb: CallbackQuery):
    pid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM payments WHERE id=?", (pid,))
        p = await cur.fetchone()
    if not p:
        await cb.answer("Yok", show_alert=True)
        return
    text = (f"🧾 Ödeme #{p['id']}\n💰 {money(p['amount'])} ₺ · {p['method']}\n"
            f"👤 <code>{p['user_id']}</code>\n📦 Sipariş: {p['order_id'] or '—'}\n"
            f"🕒 {fmt_ts(p['created_at'])}")
    if p["file_id"]:
        await bot.send_photo(cb.from_user.id, p["file_id"], caption=text,
                             reply_markup=pay_review_kb(pid))
    else:
        await cb.message.answer(text, reply_markup=pay_review_kb(pid))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:pay:ok:"))
async def cb_pay_ok(cb: CallbackQuery):
    pid = int(cb.data.split(":")[3])
    async with db() as c:
        cur = await c.execute("SELECT * FROM payments WHERE id=?", (pid,))
        p = await cur.fetchone()
        if not p or p["status"] != "pending":
            await cb.answer("Zaten işlendi", show_alert=True)
            return
        await c.execute("UPDATE payments SET status='approved', decided_at=? WHERE id=?",
                        (int(time.time()), pid))
    if p["order_id"]:
        ok = await approve_order_payment(p["order_id"], cb.from_user.id)
        if ok:
            await bot.send_message(p["user_id"], f"✅ Ödemen onaylandı, sipariş #{p['order_id']} işleme alındı.")
    else:
        async with db() as c:
            await c.execute("UPDATE users SET balance=balance+? WHERE tg_id=?", (p["amount"], p["user_id"]))
        await bot.send_message(p["user_id"], f"✅ {money(p['amount'])} ₺ bakiyene eklendi.")
    await log_action(cb.from_user.id, "payment_ok", str(pid))
    with contextlib.suppress(TelegramBadRequest):
        await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Onaylandı")


@router.callback_query(F.data.startswith("adm:pay:no:"))
async def cb_pay_no(cb: CallbackQuery):
    pid = int(cb.data.split(":")[3])
    async with db() as c:
        cur = await c.execute("SELECT * FROM payments WHERE id=?", (pid,))
        p = await cur.fetchone()
        if not p or p["status"] != "pending":
            await cb.answer("Zaten işlendi", show_alert=True)
            return
        await c.execute("UPDATE payments SET status='rejected', decided_at=? WHERE id=?",
                        (int(time.time()), pid))
    await send_text(p["user_id"], "pay_rejected", order=p["order_id"] or pid,
                    reason="Dekont doğrulanamadı, tekrar deneyebilirsin.")
    await log_action(cb.from_user.id, "payment_no", str(pid))
    with contextlib.suppress(TelegramBadRequest):
        await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Reddedildi")


@router.callback_query(F.data == "adm:orders")
async def cb_adm_orders(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute(
            "SELECT o.*, s.name AS sname FROM orders o JOIN services s ON s.id=o.service_id "
            "WHERE o.status IN ('waiting_code','await_pay') ORDER BY o.id LIMIT 15")
        orders = await cur.fetchall()
    rows = [[InlineKeyboardButton(
        text=f"#{o['id']} · {o['sname']} · {STATUS_TR.get(o['status'], o['status'])}",
        callback_data=f"adm:order:{o['id']}")] for o in orders]
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text(f"📦 <b>Aktif siparişler</b> ({len(orders)})", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:order:"))
async def cb_adm_order(cb: CallbackQuery, state: FSMContext):
    oid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM orders WHERE id=?", (oid,))
        o = await cur.fetchone()
    if not o:
        await cb.answer("Yok", show_alert=True)
        return
    rows = []
    if o["status"] == "waiting_code":
        rows.append([InlineKeyboardButton(text="🔑 Kod gir", callback_data=f"adm:code:{oid}")])
    if o["status"] == "await_pay":
        rows.append([InlineKeyboardButton(text="✅ Ödemeyi onayla", callback_data=f"adm:forcepay:{oid}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:orders")])
    await cb.message.answer(
        f"📦 Sipariş #{oid}\n👤 <code>{o['user_id']}</code>\n📞 <code>{o['phone']}</code>\n"
        f"💰 {money(o['price'])} ₺ · {STATUS_TR.get(o['status'], o['status'])}\n"
        f"🕒 {fmt_ts(o['created_at'])}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:forcepay:"))
async def cb_forcepay(cb: CallbackQuery):
    oid = int(cb.data.split(":")[2])
    ok = await approve_order_payment(oid, cb.from_user.id)
    await cb.answer("Onaylandı" if ok else "Uygun değil", show_alert=not ok)


@router.callback_query(F.data.startswith("adm:code:"))
async def cb_code(cb: CallbackQuery, state: FSMContext):
    oid = int(cb.data.split(":")[2])
    await state.set_state(Adm.send_code)
    await state.update_data(order_id=oid)
    await send_text(cb.from_user.id, "admin_code_ask", order=oid)
    await cb.answer()


@router.message(Adm.send_code, F.text)
async def adm_code_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await deliver_code(data["order_id"], msg.text.strip())
    await msg.answer(f"✅ Kod teslim edildi · #{data['order_id']}")


@router.callback_query(F.data == "adm:svcs")
async def cb_svcs(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM services ORDER BY sort,id")
        svcs = await cur.fetchall()
    rows = [[InlineKeyboardButton(
        text=f"{'🟢' if s['active'] else '🔴'} {s['emoji']} {s['name']}",
        callback_data=f"adm:svc:{s['id']}")] for s in svcs]
    rows.append([InlineKeyboardButton(text="➕ Servis ekle", callback_data="adm:svcadd")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("🛍 <b>Servisler</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data == "adm:svcadd")
async def cb_svcadd(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.add_service)
    await cb.message.answer("➕ Servis adını gönder (istersen başında emoji):")
    await cb.answer()


@router.message(Adm.add_service, F.text)
async def adm_svc_input(msg: Message, state: FSMContext):
    await state.clear()
    parts = msg.text.strip().split(maxsplit=1)
    if len(parts) == 2 and not parts[0][0].isalnum():
        emoji, name = parts
    else:
        emoji, name = "", msg.text.strip()
    async with db() as c:
        await c.execute("INSERT INTO services(name,emoji,active,sort) VALUES(?,?,1,0)", (name, emoji))
    await msg.answer(f"✅ Eklendi: {name}")


@router.callback_query(F.data.startswith("adm:svc:"))
async def cb_svc(cb: CallbackQuery):
    sid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM services WHERE id=?", (sid,))
        s = await cur.fetchone()
        cur = await c.execute("SELECT * FROM countries WHERE service_id=? ORDER BY price", (sid,))
        cs = await cur.fetchall()
    if not s:
        await cb.answer("Yok", show_alert=True)
        return
    rows = [[InlineKeyboardButton(
        text=f"{'🟢' if co['active'] else '🔴'} {co['flag']} {co['name']} · {money(co['price'])} ₺",
        callback_data=f"adm:cty:{co['id']}")] for co in cs]
    rows.append([InlineKeyboardButton(text="➕ Ülke ekle", callback_data=f"adm:ctyadd:{sid}")])
    rows.append([InlineKeyboardButton(
        text="🔴 Pasifleştir" if s["active"] else "🟢 Aktifleştir", callback_data=f"adm:svctog:{sid}")])
    rows.append([InlineKeyboardButton(text="🗑 Servisi sil", callback_data=f"adm:svcdel:{sid}")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:svcs")])
    await cb.message.edit_text(f"🛍 <b>{s['name']}</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:svctog:"))
async def cb_svctog(cb: CallbackQuery):
    sid = int(cb.data.split(":")[2])
    async with db() as c:
        await c.execute("UPDATE services SET active=1-active WHERE id=?", (sid,))
    await cb.answer("Değiştirildi")


@router.callback_query(F.data.startswith("adm:svcdel:"))
async def cb_svcdel(cb: CallbackQuery):
    sid = int(cb.data.split(":")[2])
    async with db() as c:
        await c.execute("DELETE FROM services WHERE id=?", (sid,))
        await c.execute("DELETE FROM countries WHERE service_id=?", (sid,))
    await cb.answer("Silindi")


@router.callback_query(F.data.startswith("adm:ctyadd:"))
async def cb_ctyadd(cb: CallbackQuery, state: FSMContext):
    sid = int(cb.data.split(":")[2])
    await state.set_state(Adm.add_country)
    await state.update_data(service_id=sid)
    await cb.message.answer("➕ Ülke bilgisini gönder: <code>bayrak Ülke | fiyat</code>\n"
                            "Örnek: <code>🇹🇷 Türkiye | 12</code>", parse_mode="HTML")
    await cb.answer()


@router.message(Adm.add_country, F.text)
async def adm_cty_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    raw = msg.text.strip()
    price = 0.0
    if "|" in raw:
        raw, p = raw.rsplit("|", 1)
        with contextlib.suppress(ValueError):
            price = float(p.replace(",", ".").strip())
    parts = raw.strip().split(maxsplit=1)
    if len(parts) == 2 and not parts[0][0].isalnum():
        flag, name = parts
    else:
        flag, name = "", raw.strip()
    async with db() as c:
        await c.execute("INSERT INTO countries(service_id,name,flag,price,active) VALUES(?,?,?,?,1)",
                        (data["service_id"], name, flag, price))
    await msg.answer(f"✅ Ülke eklendi: {name} · {money(price)} ₺")


@router.callback_query(F.data.startswith("adm:cty:"))
async def cb_cty(cb: CallbackQuery):
    cid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT co.*, s.name AS sname FROM countries co "
                              "JOIN services s ON s.id=co.service_id WHERE co.id=?", (cid,))
        co = await cur.fetchone()
        cur = await c.execute("SELECT COUNT(*) FROM stock WHERE country_id=? AND status='free'", (cid,))
        free = (await cur.fetchone())[0]
    if not co:
        await cb.answer("Yok", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text="➕ Numara ekle", callback_data=f"adm:stockadd:{cid}")],
        [InlineKeyboardButton(text="💰 Fiyat değiştir", callback_data=f"adm:ctyprice:{cid}")],
        [InlineKeyboardButton(text="🔴 Pasifleştir" if co["active"] else "🟢 Aktifleştir",
                              callback_data=f"adm:ctytog:{cid}")],
        [InlineKeyboardButton(text="‹ Geri", callback_data=f"adm:svc:{co['service_id']}")],
    ]
    await cb.message.answer(
        f"🌍 <b>{co['sname']} / {co['flag']} {co['name']}</b>\n💰 {money(co['price'])} ₺\n"
        f"📞 Boş stok: {free}", parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ctytog:"))
async def cb_ctytog(cb: CallbackQuery):
    cid = int(cb.data.split(":")[2])
    async with db() as c:
        await c.execute("UPDATE countries SET active=1-active WHERE id=?", (cid,))
    await cb.answer("Değiştirildi")


@router.callback_query(F.data.startswith("adm:ctyprice:"))
async def cb_ctyprice(cb: CallbackQuery, state: FSMContext):
    cid = int(cb.data.split(":")[2])
    await state.set_state(Adm.setting)
    await state.update_data(kind="price", cid=cid)
    await cb.message.answer("💰 Yeni fiyatı yaz:")
    await cb.answer()


@router.callback_query(F.data.startswith("adm:stockadd:"))
async def cb_stockadd(cb: CallbackQuery, state: FSMContext):
    cid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT co.*, s.name AS sname FROM countries co "
                              "JOIN services s ON s.id=co.service_id WHERE co.id=?", (cid,))
        co = await cur.fetchone()
    await state.set_state(Adm.add_stock)
    await state.update_data(cid=cid)
    await send_text(cb.from_user.id, "admin_stock_ask", service=co["sname"], country=co["name"])
    await cb.answer()


@router.message(Adm.add_stock, F.text)
async def adm_stock_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    lines = [l.strip() for l in msg.text.splitlines() if l.strip()]
    async with db() as c:
        for phone in lines:
            await c.execute("INSERT INTO stock(country_id,phone,status,created_at) VALUES(?,?,'free',?)",
                            (data["cid"], phone, int(time.time())))
    await send_text(msg.chat.id, "admin_stock_done", n=len(lines))


@router.callback_query(F.data == "adm:stock")
async def cb_stock(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute(
            "SELECT co.id, co.name, co.flag, s.name AS sname, COUNT(st.id) AS n FROM countries co "
            "JOIN services s ON s.id=co.service_id LEFT JOIN stock st "
            "ON st.country_id=co.id AND st.status='free' GROUP BY co.id ORDER BY s.id, co.id")
        rows_ = await cur.fetchall()
    rows = [[InlineKeyboardButton(text=f"{r['sname']} / {r['flag']} {r['name']} · {r['n']}",
                                  callback_data=f"adm:cty:{r['id']}")] for r in rows_]
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("📞 <b>Stok durumu</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data == "adm:users")
async def cb_users(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT 12")
        users = await cur.fetchall()
    rows = [[InlineKeyboardButton(text=f"{u['first_name']} · {money(u['balance'])} ₺ · {u['tg_id']}",
                                  callback_data=f"adm:user:{u['tg_id']}")] for u in users]
    rows.append([InlineKeyboardButton(text="🔍 ID ile ara", callback_data="adm:userfind")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("👥 <b>Son kullanıcılar</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data == "adm:userfind")
async def cb_userfind(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.search_user)
    await cb.message.answer("🔍 Kullanıcı ID'sini yaz:")
    await cb.answer()


@router.message(Adm.search_user, F.text)
async def adm_userfind(msg: Message, state: FSMContext):
    await state.clear()
    if not msg.text.strip().lstrip("-").isdigit():
        await msg.answer("Sayı gir.")
        return
    await show_user_card(msg.chat.id, int(msg.text.strip()))


async def show_user_card(chat_id: int, tg_id: int):
    async with db() as c:
        cur = await c.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,))
        u = await cur.fetchone()
        cur = await c.execute("SELECT COUNT(*) FROM orders WHERE user_id=?", (tg_id,))
        orders = (await cur.fetchone())[0]
    if not u:
        await bot.send_message(chat_id, "Kullanıcı yok.")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Bakiye ekle", callback_data=f"adm:give:{tg_id}")],
        [InlineKeyboardButton(text="🚫 Banla" if not u["is_banned"] else "✅ Banı kaldır",
                              callback_data=f"adm:ban:{tg_id}")],
        [InlineKeyboardButton(text="‹ Geri", callback_data="adm:users")],
    ])
    await bot.send_message(
        chat_id,
        f"👤 <b>{u['first_name']}</b> (@{u['username'] or '—'})\n"
        f"🆔 <code>{u['tg_id']}</code>\n💰 {money(u['balance'])} ₺\n📦 {orders} sipariş\n"
        f"🕒 {fmt_ts(u['created_at'])}", parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("adm:user:"))
async def cb_user(cb: CallbackQuery):
    await show_user_card(cb.from_user.id, int(cb.data.split(":")[2]))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ban:"))
async def cb_ban(cb: CallbackQuery):
    tg_id = int(cb.data.split(":")[2])
    async with db() as c:
        await c.execute("UPDATE users SET is_banned=1-is_banned WHERE tg_id=?", (tg_id,))
    await cb.answer("Değiştirildi")


@router.callback_query(F.data.startswith("adm:give:"))
async def cb_give(cb: CallbackQuery, state: FSMContext):
    tg_id = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT first_name FROM users WHERE tg_id=?", (tg_id,))
        u = await cur.fetchone()
    await state.set_state(Adm.give_balance)
    await state.update_data(tg_id=tg_id)
    await send_text(cb.from_user.id, "admin_give_ask", name=(u["first_name"] if u else tg_id))
    await cb.answer()


@router.message(Adm.give_balance, F.text)
async def adm_give_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    try:
        amount = float(msg.text.replace(",", ".").strip())
    except ValueError:
        await msg.answer("Sayı gir.")
        return
    async with db() as c:
        await c.execute("UPDATE users SET balance=balance+? WHERE tg_id=?", (amount, data["tg_id"]))
    await msg.answer(f"✅ {money(amount)} ₺ işlendi.")
    with contextlib.suppress(Exception):
        await bot.send_message(data["tg_id"], f"💰 Bakiyene {money(amount)} ₺ eklendi.")


@router.callback_query(F.data == "adm:texts")
async def cb_texts(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT key FROM texts ORDER BY key")
        keys = [r["key"] for r in await cur.fetchall()]
    rows = [[InlineKeyboardButton(text=TEXT_LABELS.get(k, k), callback_data=f"adm:text:{k}")]
            for k in keys]
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("📝 <b>Metinler</b>\n\nDüzenlemek için dokun.", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:text:"))
async def cb_text(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 2)[2]
    body, _ = await get_text_row(key)
    await state.set_state(Adm.text_value)
    await state.update_data(key=key)
    await send_text(cb.from_user.id, "admin_text_ask",
                    label=TEXT_LABELS.get(key, key),
                    vars=", ".join(sorted(set(VAR_RE.findall(body)))) or "—")
    await cb.answer()


@router.message(Adm.text_value)
async def adm_text_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    body = msg.text or msg.caption or ""
    ents = ser_entities(msg)
    async with db() as c:
        await c.execute("UPDATE texts SET body=?, entities=? WHERE key=?",
                        (body, _json(ents), data["key"]))
    await send_text(msg.chat.id, "admin_saved")
    await send_text(msg.chat.id, data["key"], bot_name=(await bot.get_me()).first_name,
                    name=msg.from_user.first_name, balance="0", order="1", price="0",
                    service="Servis", country="Ülke", stock="0", phone="+90", code="000000",
                    details="…", text="…", stats="…", support="…", min="10", max="100",
                    label="…", vars="…", n="0", ok="0", fail="0", name_="…")


@router.callback_query(F.data == "adm:btns")
async def cb_btns(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM buttons ORDER BY sort")
        rows_ = await cur.fetchall()
    rows = []
    for b in rows_:
        rows.append([
            InlineKeyboardButton(text=f"{'🟢' if b['active'] else '🔴'} {b['emoji']} {b['label']}",
                                 callback_data=f"adm:btn:{b['key']}"),
        ])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("🔤 <b>Menü butonları</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:btn:"))
async def cb_btn(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 2)[2]
    await state.set_state(Adm.btn_label)
    await state.update_data(key=key)
    async with db() as c:
        cur = await c.execute("SELECT label FROM buttons WHERE key=?", (key,))
        row = await cur.fetchone()
    await send_text(cb.from_user.id, "admin_btn_ask", label=(row["label"] if row else key))
    await cb.answer()


@router.message(Adm.btn_label, F.text)
async def adm_btn_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    raw = msg.text.strip()
    emoji = ""
    m = re.match(r"^(\S+)\s+(.*)$", raw)
    if m and not m.group(1)[0].isalnum():
        emoji, raw = m.group(1), m.group(2)
    async with db() as c:
        await c.execute("UPDATE buttons SET label=?, emoji=? WHERE key=?",
                        (raw, emoji, data["key"]))
        await c.execute("UPDATE buttons SET active=1 WHERE key=?", (data["key"],))
    await send_text(msg.chat.id, "admin_saved")


@router.callback_query(F.data.startswith("adm:btntog:"))
async def cb_btntog(cb: CallbackQuery):
    key = cb.data.split(":", 2)[2]
    async with db() as c:
        await c.execute("UPDATE buttons SET active=1-active WHERE key=?", (key,))
    await cb.answer("Değiştirildi")


@router.callback_query(F.data == "adm:settings")
async def cb_settings(cb: CallbackQuery):
    keys = ["maintenance", "auto_demo", "demo_delay", "reserve_minutes", "stars_rate",
            "min_topup", "max_topup", "support", "channel", "papara", "iban", "trc20",
            "ref_percent", "backup_chat_id"]
    async with db() as c:
        cur = await c.execute("SELECT key,value FROM settings")
        vals = {r["key"]: r["value"] for r in await cur.fetchall()}
    rows = [[InlineKeyboardButton(text=f"{k} = {vals.get(k, '')[:24]}", callback_data=f"adm:set:{k}")]
            for k in keys]
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text("⚙️ <b>Ayarlar</b>", parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:set:"))
async def cb_set(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 2)[2]
    await state.set_state(Adm.setting)
    await state.update_data(kind="setting", key=key)
    await cb.message.answer(f"⚙️ <code>{key}</code> için yeni değeri yaz:")
    await cb.answer()


@router.message(Adm.setting, F.text)
async def adm_setting_input(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    if data.get("kind") == "price":
        with contextlib.suppress(ValueError):
            async with db() as c:
                await c.execute("UPDATE countries SET price=? WHERE id=?",
                                (float(msg.text.replace(",", ".")), data["cid"]))
        await msg.answer("✅ Fiyat güncellendi.")
        return
    await set_setting(data["key"], msg.text.strip())
    await msg.answer("✅ Ayar güncellendi.")


@router.callback_query(F.data == "adm:promos")
async def cb_promos(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM promos ORDER BY code")
        rows_ = await cur.fetchall()
    text = "🎟 <b>Promosyonlar</b>\n\n" + (
        "\n".join(f"<code>{r['code']}</code> · %{r['discount']} · {r['uses']}/{r['limit_uses'] or '∞'}"
                  for r in rows_) or "—")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Ekle", callback_data="adm:promo_add")],
        [InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")],
    ])
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "adm:promo_add")
async def cb_promo_add(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.promo)
    await send_text(cb.from_user.id, "admin_promo_ask")
    await cb.answer()


@router.message(Adm.promo, F.text)
async def adm_promo_input(msg: Message, state: FSMContext):
    await state.clear()
    parts = msg.text.split()
    if len(parts) < 2 or not parts[1].isdigit():
        await msg.answer("Biçim: KOD indirim limit")
        return
    code = parts[0].upper()
    discount = int(parts[1])
    limit = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    async with db() as c:
        await c.execute("INSERT OR REPLACE INTO promos(code,discount,uses,limit_uses,active)"
                        " VALUES(?,?,0,?,1)", (code, discount, limit))
    await msg.answer(f"✅ {code} eklendi.")


@router.callback_query(F.data == "adm:bc")
async def cb_bc(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.broadcast)
    await send_text(cb.from_user.id, "admin_broadcast_ask")
    await cb.answer()


@router.message(Adm.broadcast)
async def adm_bc_input(msg: Message, state: FSMContext):
    await state.clear()
    async with db() as c:
        cur = await c.execute("SELECT tg_id FROM users WHERE is_banned=0")
        ids = [r["tg_id"] for r in await cur.fetchall()]
    ok = fail = 0
    for tg_id in ids:
        try:
            await bot.copy_message(tg_id, msg.chat.id, msg.message_id)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await send_text(msg.chat.id, "admin_broadcast_done", ok=ok, fail=fail)


# ─────────────────────────── yedekleme ───────────────────────────

async def snapshot_db() -> str:
    fd, path = tempfile.mkstemp(suffix=".db", prefix="backup_")
    os.close(fd)

    def _copy():
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

    await asyncio.get_event_loop().run_in_executor(None, _copy)
    return path


async def backup_target_chat() -> int:
    raw = await get_setting("backup_chat_id", "0")
    with contextlib.suppress(ValueError):
        value = int(raw)
        if value:
            return value
    return BACKUP_CHAT_ID


async def make_backup(reason: str = "auto") -> bool:
    chat_id = await backup_target_chat()
    if not chat_id:
        log.warning("Yedek grubu tanımlı değil")
        return False
    path = await snapshot_db()
    try:
        size = os.path.getsize(path)
        doc = FSInputFile(path, filename=f"smsbot_{int(time.time())}.db")
        sent = await bot.send_document(
            chat_id, doc,
            caption=f"💾 <b>Yedek</b> · {reason}\n🕒 {fmt_ts(int(time.time()))} · {size // 1024} KB",
            parse_mode="HTML",
        )
        async with db() as c:
            await c.execute("INSERT INTO backups(file_id,size,created_at) VALUES(?,?,?)",
                            (sent.document.file_id, size, int(time.time())))
            cur = await c.execute("SELECT id,file_id FROM backups ORDER BY id DESC LIMIT -1 OFFSET ?",
                                  (KEEP_BACKUPS,))
            old = await cur.fetchall()
            for row in old:
                with contextlib.suppress(Exception):
                    await bot.delete_message(chat_id, row["id"] and 0 or 0)
                await c.execute("DELETE FROM backups WHERE id=?", (row["id"],))
        return True
    except Exception as exc:
        log.exception("Yedek alınamadı: %s", exc)
        return False
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


async def backup_loop():
    while True:
        await asyncio.sleep(BACKUP_INTERVAL)
        try:
            await make_backup("otomatik")
        except Exception:
            log.exception("backup_loop")


@router.callback_query(F.data == "adm:backup")
async def cb_backup(cb: CallbackQuery):
    async with db() as c:
        cur = await c.execute("SELECT * FROM backups ORDER BY id DESC LIMIT 10")
        rows_ = await cur.fetchall()
    rows = [[InlineKeyboardButton(text=f"♻️ {fmt_ts(b['created_at'])} · {b['size'] // 1024} KB",
                                  callback_data=f"adm:restore:{b['id']}")] for b in rows_]
    rows.append([InlineKeyboardButton(text="💾 Şimdi yedekle", callback_data="adm:backup_now")])
    rows.append([InlineKeyboardButton(text="📥 Dosyadan geri yükle", callback_data="adm:restore_file")])
    rows.append([InlineKeyboardButton(text="‹ Geri", callback_data="adm:home")])
    await cb.message.edit_text(
        f"💾 <b>Yedekler</b>\n\nHedef: <code>{await get_setting('backup_chat_id') or '—'}</code>\n"
        f"Aralık: her {BACKUP_INTERVAL // 60} dk · tutulan: {KEEP_BACKUPS}",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data == "adm:backup_now")
async def cb_backup_now(cb: CallbackQuery):
    await cb.answer("Alınıyor…")
    ok = await make_backup(f"manuel · {cb.from_user.id}")
    await cb.message.answer("✅ Yedek gönderildi." if ok else "❌ Yedek alınamadı.")


@router.callback_query(F.data.startswith("adm:restore:"))
async def cb_restore(cb: CallbackQuery):
    bid = int(cb.data.split(":")[2])
    async with db() as c:
        cur = await c.execute("SELECT * FROM backups WHERE id=?", (bid,))
        row = await cur.fetchone()
    if not row:
        await cb.answer("Yedek yok", show_alert=True)
        return
    await cb.answer("Geri yükleniyor…")
    buf = io.BytesIO()
    await bot.download(row["file_id"], destination=buf)
    await restore_from_bytes(buf.getvalue(), cb.from_user.id)
    await cb.message.answer("✅ Yedek geri yüklendi.")


@router.callback_query(F.data == "adm:restore_file")
async def cb_restore_file(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.restore)
    await send_text(cb.from_user.id, "admin_restore_ask")
    await cb.answer()


@router.message(Adm.restore, F.document)
async def adm_restore_doc(msg: Message, state: FSMContext):
    await state.clear()
    buf = io.BytesIO()
    await bot.download(msg.document.file_id, destination=buf)
    ok = await restore_from_bytes(buf.getvalue(), msg.from_user.id)
    await msg.answer("✅ Geri yüklendi." if ok else "❌ Geçersiz dosya.")


async def restore_from_bytes(data: bytes, actor: int) -> bool:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        with open(path, "wb") as f:
            f.write(data)
        with sqlite3.connect(path) as conn:
            cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {r[0] for r in cur.fetchall()}
            if not {"users", "orders", "texts", "settings"} <= tables:
                return False
            users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]

        safe = DB_PATH + ".pre_restore"
        with contextlib.suppress(OSError):
            os.replace(DB_PATH, safe)
        os.replace(path, DB_PATH)
        async with db() as c:
            await c.execute("INSERT INTO logs(tg_id,action,detail,created_at) VALUES(?,?,?,?)",
                            (actor, "restore", f"{users} kullanıcı / {orders} sipariş", int(time.time())))
        await init_db()
        return True
    except Exception:
        log.exception("restore")
        return False
    finally:
        with contextlib.suppress(OSError):
            if os.path.exists(path):
                os.remove(path)


# ─────────────────────────── arka plan görevleri ───────────────────────────

async def auto_delivery_loop():
    while True:
        await asyncio.sleep(5)
        try:
            if await get_setting("auto_demo") != "1":
                continue
            delay = int(await get_setting("demo_delay", "25"))
            limit = int(time.time()) - delay
            async with db() as c:
                cur = await c.execute(
                    "SELECT id FROM orders WHERE status='waiting_code' AND paid_at<=? LIMIT 5", (limit,))
                ids = [r["id"] for r in await cur.fetchall()]
            for oid in ids:
                await deliver_code(oid, f"{random.randint(100000, 999999)}")
        except Exception:
            log.exception("auto_delivery_loop")


async def expire_loop():
    while True:
        await asyncio.sleep(30)
        try:
            now = int(time.time())
            async with db() as c:
                cur = await c.execute(
                    "SELECT id, stock_id FROM orders WHERE status='await_pay' AND reserved_until<?", (now,))
                rows = await cur.fetchall()
                for r in rows:
                    await c.execute("UPDATE orders SET status='expired' WHERE id=?", (r["id"],))
                    await c.execute("UPDATE stock SET status='free', order_id=NULL WHERE id=?", (r["stock_id"],))
        except Exception:
            log.exception("expire_loop")


async def notify_admins(text: str, photo: str | None = None, kb=None):
    for admin in ADMIN_IDS:
        try:
            if photo:
                await bot.send_photo(admin, photo, caption=text, parse_mode="HTML", reply_markup=kb)
            else:
                await bot.send_message(admin, text, parse_mode="HTML")
        except Exception:
            pass


# ─────────────────────────── komutlar ───────────────────────────

@router.message(Command("iptal"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("İptal edildi.")
    if await is_admin(msg.from_user.id):
        await admin_home_msg(msg)


@router.message(Command("bak"))
async def cmd_backup(msg: Message):
    if not await is_admin(msg.from_user.id):
        return
    ok = await make_backup(f"komut · {msg.from_user.id}")
    await msg.answer("✅ Yedek gönderildi." if ok else "❌ Yedek alınamadı.")


@router.message(Command("id"))
async def cmd_id(msg: Message):
    await msg.answer(f"🆔 <code>{msg.from_user.id}</code>", parse_mode="HTML")


# ─────────────────────────── başlat ───────────────────────────

async def main():
    global bot
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN tanımlı değil.")
    await init_db()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=None))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await bot.set_my_commands([
        Command(command="start", description="Başlat"),
        Command(command="id", description="ID'm"),
    ])
    for admin in ADMIN_IDS:
        with contextlib.suppress(Exception):
            await bot.set_my_commands([
                Command(command="start", description="Başlat"),
                Command(command="admin", description="Admin paneli"),
                Command(command="bak", description="Yedek al"),
                Command(command="id", description="ID'm"),
            ], scope=None)

    asyncio.create_task(backup_loop())
    asyncio.create_task(auto_delivery_loop())
    asyncio.create_task(expire_loop())

    log.info("Bot başladı · admin sayısı %s", len(ADMIN_IDS))
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
