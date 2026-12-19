#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SMS ONAY - tek dosyalık Telegram botu (Aiogram 3 / SQLite / Railway)

Kurulum:
  pip install -r requirements.txt
requirements.txt:
  aiogram>=3.13,<4

Railway Variables:
  BOT_TOKEN       = BotFather'dan YENİ token
  ADMIN_IDS       = 9195108334 (virgülle birden fazla)
  BACKUP_GROUP_ID = -1005892558043
  DB_PATH         = /data/sms_onay.db
  BACKUP_INTERVAL = 600
  TRON_API_URL    = https://api.trongrid.io
  TRON_API_KEY    = (isteğe bağlı TronGrid API key)

ÖNEMLİ:
- IBAN dekont görseli, banka API'si olmadan gerçek transferi kanıtlamaz.
  IBAN ödemeleri "inceleme gerekli" olarak kaydedilir; otomatik onaylanmaz.
- TRON kontrolü public TronGrid node API'siyle yapılır. Bu, banka/ödeme
  sağlayıcısı entegrasyonu değildir; internet ve node erişimi gerektirir.
- TRC20 ödemesi USDT sözleşmesi üzerinden kontrol edilir. Admin panelinden
  alıcı cüzdanı, token sözleşmesi, ondalık ve TL/USDT kuru ayarlanır.
- Gerçek SMS sağlayıcısı yoktur. Ürünler katalog/test amaçlıdır; gerçek SMS
  siparişi API bağlanana kadar tamamlanmış gösterilmez.
- Bot tokenini kaynak koda koymayın. Daha önce paylaşılan tokeni iptal edip
  yeni tokeni Railway Variables'a girin.
"""

import asyncio
import html
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    FSInputFile, MessageEntity
)

# ---------------- CONFIG ----------------

BOT_TOKEN = os.getenv("BOT_TOKEN", "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "9195108334").split(",")
             if x.strip().isdigit()}
BACKUP_GROUP_ID = int(os.getenv("BACKUP_GROUP_ID", "-1005892558043"))
DB_PATH = Path(os.getenv("DB_PATH", "/data/sms_onay.db"))
BACKUP_INTERVAL = max(60, int(os.getenv("BACKUP_INTERVAL", "600")))
TRON_API_URL = os.getenv("TRON_API_URL", "https://api.trongrid.io").rstrip("/")
TRON_API_KEY = os.getenv("TRON_API_KEY", "").strip()
DEFAULT_USDT_CONTRACT = "TXLAQ63Xg1NAzckPwKHvzw7CSEmLMEqcdj"

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN Railway Variables içine eklenmelidir.")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("sms_onay")
bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# Kullanıcı geçici akışları: RAM'de tutulur; kalıcı ödeme kayıtları SQLite'tadır.
user_states = {}
admin_states = {}

# ---------------- DATABASE ----------------

def connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          user_id INTEGER PRIMARY KEY, username TEXT NOT NULL DEFAULT '',
          balance REAL NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS products(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          description TEXT NOT NULL DEFAULT '', price REAL NOT NULL,
          active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS payments(
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
          method TEXT NOT NULL, amount REAL NOT NULL, credit_tl REAL NOT NULL,
          reference TEXT NOT NULL UNIQUE, tx_hash TEXT UNIQUE,
          proof_file_id TEXT, status TEXT NOT NULL DEFAULT 'pending',
          note TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL,
          checked_at INTEGER, credited_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS settings(
          key TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders(
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
          product_id INTEGER NOT NULL, product_name TEXT NOT NULL,
          price REAL NOT NULL, status TEXT NOT NULL DEFAULT 'waiting_provider',
          created_at INTEGER NOT NULL
        );
        """)
        defaults = {
          "welcome": "💌 <b>SMS ONAY</b>\\nOtomatik ödeme ve teslim altyapısı. Hoş geldin!",
          "support": "🆘 Destek için bot yöneticisiyle iletişime geçebilirsin.",
          "iban": "", "iban_owner": "", "tron_wallet": "",
          "tron_contract": DEFAULT_USDT_CONTRACT, "tron_decimals": "6",
          "tron_rate": "1", "min_deposit": "1",
          "menu_emoji": "", "backup_note": "SMS ONAY otomatik yedeği",
          "sms_provider_enabled": "0"
        }
        for k, v in defaults.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def get_setting(key, default=""):
    with connect() as con:
        r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def put_setting(key, value):
    with connect() as con:
        con.execute("""INSERT INTO settings(key,value) VALUES(?,?)
          ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (key, str(value)))


def add_user(user):
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO users(user_id,username,created_at) VALUES(?,?,?)",
                    (user.id, user.username or "", int(time.time())))
        con.execute("UPDATE users SET username=? WHERE user_id=?", (user.username or "", user.id))


def is_admin(uid):
    return uid in ADMIN_IDS


def fmt(value):
    return f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def esc(value):
    return html.escape(str(value or ""))


# ---------------- KEYBOARDS ----------------

def user_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
      [InlineKeyboardButton(text="🛍 Hizmetler", callback_data="u:products"),
       InlineKeyboardButton(text="💰 Bakiyem", callback_data="u:balance")],
      [InlineKeyboardButton(text="➕ Bakiye Yükle", callback_data="u:deposit"),
       InlineKeyboardButton(text="📜 İşlemlerim", callback_data="u:history")],
      [InlineKeyboardButton(text="🆘 Destek", callback_data="u:support")]
    ])


def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
      [InlineKeyboardButton(text="📊 İstatistikler", callback_data="a:stats"),
       InlineKeyboardButton(text="👥 Kullanıcılar", callback_data="a:users")],
      [InlineKeyboardButton(text="🛍 Ürün Yönetimi", callback_data="a:products"),
       InlineKeyboardButton(text="➕ Ürün Ekle", callback_data="a:addproduct")],
      [InlineKeyboardButton(text="🏦 IBAN Ayarları", callback_data="a:iban"),
       InlineKeyboardButton(text="₮ TRON Ayarları", callback_data="a:tron")],
      [InlineKeyboardButton(text="✏️ Mesajlar", callback_data="a:messages"),
       InlineKeyboardButton(text="😀 Premium Emoji", callback_data="a:emoji")],
      [InlineKeyboardButton(text="💳 Ödeme Bildirimleri", callback_data="a:pending"),
       InlineKeyboardButton(text="💾 Yedekleme", callback_data="a:backup")]
    ])


def back_admin():
    return InlineKeyboardMarkup(inline_keyboard=[
      [InlineKeyboardButton(text="⬅️ Admin Paneli", callback_data="a:home")]
    ])



# ---------------- ADMIN UI / MESSAGE ENTITY HELPERS ----------------

def inline(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def save_message_slot(slot, message):
    """Save complete message text + Telegram entities, including premium emoji IDs."""
    text = message.text or message.caption or ""
    entities = message.entities if message.text is not None else message.caption_entities
    packed = [e.model_dump(exclude_none=True) for e in (entities or [])]
    put_setting(f"msg_{slot}_text", text)
    put_setting(f"msg_{slot}_entities", json.dumps(packed, ensure_ascii=False))


def saved_entities(slot):
    try:
        raw = json.loads(get_setting(f"msg_{slot}_entities", "[]"))
        return [MessageEntity.model_validate(x) for x in raw]
    except Exception:
        return []


async def send_saved_message(chat_id, slot, fallback, reply_markup=None):
    text = get_setting(f"msg_{slot}_text", "")
    if not text:
        return await bot.send_message(chat_id, fallback, reply_markup=reply_markup)
    return await bot.send_message(
        chat_id, text, entities=saved_entities(slot), parse_mode=None,
        reply_markup=reply_markup
    )


def iban_settings_kb():
    return inline([
      [InlineKeyboardButton(text="✏️ IBAN değiştir", callback_data="cfg:iban")],
      [InlineKeyboardButton(text="👤 Alıcı adını değiştir", callback_data="cfg:iban_owner")],
      [InlineKeyboardButton(text="🗑 IBAN bilgilerini sil", callback_data="cfg:iban_clear")],
      [InlineKeyboardButton(text="⬅️ Admin paneli", callback_data="a:home")]
    ])


def tron_settings_kb():
    return inline([
      [InlineKeyboardButton(text="✏️ Cüzdan adresi", callback_data="cfg:tron_wallet")],
      [InlineKeyboardButton(text="🪙 USDT sözleşmesi", callback_data="cfg:tron_contract")],
      [InlineKeyboardButton(text="💱 USDT/TL kuru", callback_data="cfg:tron_rate"),
       InlineKeyboardButton(text="🔢 Ondalık", callback_data="cfg:tron_decimals")],
      [InlineKeyboardButton(text="🗑 Cüzdanı sil", callback_data="cfg:tron_clear")],
      [InlineKeyboardButton(text="⬅️ Admin paneli", callback_data="a:home")]
    ])


def messages_settings_kb():
    return inline([
      [InlineKeyboardButton(text="👋 Karşılama mesajı", callback_data="cfg:msg_welcome")],
      [InlineKeyboardButton(text="🆘 Destek mesajı", callback_data="cfg:msg_support")],
      [InlineKeyboardButton(text="⬅️ Admin paneli", callback_data="a:home")]
    ])


def emoji_settings_kb():
    return inline([
      [InlineKeyboardButton(text="💌 Menü üstü Premium emoji", callback_data="cfg:emoji_menu")],
      [InlineKeyboardButton(text="👋 Emoji'li karşılama mesajı", callback_data="cfg:msg_welcome")],
      [InlineKeyboardButton(text="🆘 Emoji'li destek mesajı", callback_data="cfg:msg_support")],
      [InlineKeyboardButton(text="🗑 Menü emojisını sil", callback_data="cfg:emoji_clear")],
      [InlineKeyboardButton(text="⬅️ Admin paneli", callback_data="a:home")]
    ])


# ---------------- TRON TRC20 VERIFICATION ----------------

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def b58decode_check(address):
    """Base58Check decode; returns 21-byte Tron address (0x41 + 20 bytes)."""
    num = 0
    for ch in address:
        if ch not in _B58:
            raise ValueError("Geçersiz TRON adresi.")
        num = num * 58 + _B58.index(ch)
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    pad = len(address) - len(address.lstrip("1"))
    raw = b"\x00" * pad + raw
    if len(raw) < 5:
        raise ValueError("TRON adresi geçersiz.")
    payload, checksum = raw[:-4], raw[-4:]
    import hashlib
    check = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    if check != checksum or len(payload) != 21 or payload[0] != 0x41:
        raise ValueError("TRON adres kontrolü başarısız.")
    return payload.hex()


def tron_post(path, body):
    url = TRON_API_URL + path
    headers = {"Content-Type": "application/json"}
    if TRON_API_KEY:
        headers["TRON-PRO-API-KEY"] = TRON_API_KEY
    req = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def verify_trc20_transfer(txid, expected_to, expected_contract, expected_amount, decimals):
    """Verify successful confirmed TRC20 Transfer log to configured wallet."""
    if not re.fullmatch(r"[a-fA-F0-9]{64}", txid or ""):
        return False, "İşlem hash'i 64 karakterlik hex olmalıdır."
    try:
        txinfo = tron_post("/walletsolidity/gettransactioninfobyid", {"value": txid})
        if not txinfo or txinfo.get("id", "").lower() != txid.lower():
            return False, "İşlem blokzincirde bulunamadı veya henüz indekslenmedi."
        receipt = txinfo.get("receipt", {})
        if receipt.get("result") != "SUCCESS":
            return False, "İşlem başarılı olarak tamamlanmamış."
        if not txinfo.get("blockNumber"):
            return False, "İşlem henüz bloğa dahil olmamış."
        to_hex = b58decode_check(expected_to)[2:].lower()
        contract_hex = b58decode_check(expected_contract)[2:].lower()
        transfer_topic = "ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
        for item in txinfo.get("log", []):
            address = str(item.get("address", "")).lower().replace("0x", "")
            topics = item.get("topics", [])
            if len(topics) < 3 or address[-40:] != contract_hex:
                continue
            if str(topics[0]).lower().replace("0x", "") != transfer_topic:
                continue
            recipient = str(topics[2]).lower().replace("0x", "")[-40:]
            if recipient != to_hex:
                continue
            raw_amount = int(str(item.get("data", "0x0")), 16)
            actual = raw_amount / (10 ** int(decimals))
            if abs(actual - float(expected_amount)) <= max(10 ** (-int(decimals)), 0.000001):
                return True, f"Doğrulandı: {actual} token, blok {txinfo.get('blockNumber')}."
        return False, "Alıcı, token sözleşmesi veya tutar eşleşmedi."
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError) as e:
        return False, f"Zincir kontrolü yapılamadı: {str(e)[:180]}"
    except Exception as e:
        return False, f"Beklenmeyen doğrulama hatası: {str(e)[:180]}"


# ---------------- BACKUP / RESTORE ----------------

def make_backup():
    folder = Path(tempfile.mkdtemp(prefix="sms_onay_"))
    try:
        dbfile = folder / "sms_onay.db"
        with sqlite3.connect(DB_PATH) as src, sqlite3.connect(dbfile) as dst:
            src.backup(dst)
        meta = {"created_at": int(time.time()), "version": 2}
        (folder / "backup_info.json").write_text(json.dumps(meta), encoding="utf-8")
        archive = folder / f"sms_onay_{int(time.time())}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(dbfile, "sms_onay.db")
            z.write(folder / "backup_info.json", "backup_info.json")
        return archive, folder
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


async def send_backup():
    if not BACKUP_GROUP_ID:
        raise RuntimeError("BACKUP_GROUP_ID ayarlı değil.")
    archive, folder = make_backup()
    try:
        await bot.send_document(
            BACKUP_GROUP_ID, FSInputFile(archive),
            caption=f"💾 <b>{esc(get_setting('backup_note'))}</b>\\n"
                    f"Tarih: {time.strftime('%d.%m.%Y %H:%M:%S')}"
        )
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def restore_backup(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        if "sms_onay.db" not in names:
            raise ValueError("Yedekte veritabanı yok.")
        tmp = DB_PATH.with_suffix(".restore")
        with z.open("sms_onay.db") as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        test = sqlite3.connect(tmp)
        result = test.execute("PRAGMA integrity_check").fetchone()[0]
        test.close()
        if result != "ok":
            tmp.unlink(missing_ok=True)
            raise ValueError("Veritabanı bütünlük kontrolü başarısız.")
        os.replace(tmp, DB_PATH)


async def backup_worker():
    await asyncio.sleep(15)
    while True:
        try:
            await send_backup()
        except Exception:
            log.exception("Otomatik yedekleme başarısız")
        await asyncio.sleep(BACKUP_INTERVAL)


# ---------------- PAYMENT FLOW ----------------

def new_reference():
    return "SMS-" + secrets.token_hex(4).upper()


async def notify_admins(text, document=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
            if document:
                await bot.send_document(admin_id, document)
        except Exception:
            log.exception("Admin bildirimi gönderilemedi: %s", admin_id)


async def create_payment(user_id, method, amount, credit_tl, reference):
    with connect() as con:
        cur = con.execute(
          """INSERT INTO payments(user_id,method,amount,credit_tl,reference,created_at)
             VALUES(?,?,?,?,?,?)""",
          (user_id, method, amount, credit_tl, reference, int(time.time()))
        )
        return cur.lastrowid


async def mark_payment(payment_id, status, note):
    with connect() as con:
        row = con.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
        if not row or row["status"] != "pending":
            return None
        con.execute("UPDATE payments SET status=?,note=?,checked_at=? WHERE id=?",
                    (status, note[:500], int(time.time()), payment_id))
        if status == "approved":
            con.execute("UPDATE users SET balance=balance+? WHERE user_id=?",
                        (row["credit_tl"], row["user_id"]))
            con.execute("UPDATE payments SET credited_at=? WHERE id=?",
                        (int(time.time()), payment_id))
        return dict(row)


@dp.message(CommandStart())
async def start(message: Message):
    add_user(message.from_user)
    menu_text = get_setting("msg_menu_emoji_text", "")
    if menu_text:
        await bot.send_message(message.chat.id, menu_text,
            entities=saved_entities("menu_emoji"), parse_mode=None)
    await send_saved_message(message.chat.id, "welcome", get_setting("welcome"), user_keyboard())


@dp.message(Command("admin"))
async def admin_cmd(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer("🛠 <b>SMS ONAY Admin Paneli</b>", reply_markup=admin_keyboard())


@dp.callback_query(F.data == "u:home")
async def user_home(call: CallbackQuery):
    await send_saved_message(call.from_user.id, "welcome", get_setting("welcome"), user_keyboard())
    await call.answer()


@dp.callback_query(F.data == "u:balance")
async def user_balance(call: CallbackQuery):
    with connect() as con:
        row = con.execute("SELECT balance FROM users WHERE user_id=?", (call.from_user.id,)).fetchone()
    bal = row["balance"] if row else 0
    await call.message.edit_text(f"💰 Bakiyen: <b>{fmt(bal)} TL</b>", reply_markup=user_keyboard())
    await call.answer()


@dp.callback_query(F.data == "u:products")
async def user_products(call: CallbackQuery):
    with connect() as con:
        rows = con.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC").fetchall()
    if not rows:
        body = "Şu anda aktif hizmet bulunmuyor."
    else:
        body = "\\n\\n".join(
          f"<b>{esc(r['name'])}</b> — {fmt(r['price'])} TL\\n{esc(r['description'])}\\n"
          f"/satinal_{r['id']}" for r in rows
        )
    await call.message.edit_text("🛍 <b>SMS Hizmetleri</b>\\n\\n" + body +
      "\\n\\n<i>SMS sağlayıcısı bağlanana kadar siparişler test modundadır.</i>",
      reply_markup=user_keyboard())
    await call.answer()


@dp.message(F.text.regexp(r"^/satinal_\\d+$"))
async def buy_product(message: Message):
    add_user(message.from_user)
    pid = int(message.text.split("_", 1)[1])
    with connect() as con:
        product = con.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
        user = con.execute("SELECT balance FROM users WHERE user_id=?", (message.from_user.id,)).fetchone()
        if not product:
            await message.answer("Ürün bulunamadı.")
            return
        if not user or user["balance"] < product["price"]:
            await message.answer("Yetersiz bakiye. Önce bakiye yüklemelisin.")
            return
        # Provider yokken bakiye tahsil edilmez ve sipariş teslim edildi gösterilmez.
        con.execute(
          "INSERT INTO orders(user_id,product_id,product_name,price,status,created_at) VALUES(?,?,?,?,?,?)",
          (message.from_user.id, pid, product["name"], product["price"], "waiting_provider", int(time.time()))
        )
    await message.answer("Sipariş talebin kaydedildi. SMS sağlayıcısı bağlanmadığı için ödeme tahsil edilmedi ve teslimat başlatılmadı.")


@dp.callback_query(F.data == "u:deposit")
async def deposit_menu(call: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
      [InlineKeyboardButton(text="🏦 IBAN / Havale", callback_data="dep:iban")],
      [InlineKeyboardButton(text="₮ TRON USDT (TRC20)", callback_data="dep:tron")],
      [InlineKeyboardButton(text="⬅️ Ana Menü", callback_data="u:home")]
    ])
    await call.message.edit_text("➕ <b>Ödeme yöntemini seç:</b>", reply_markup=kb)
    await call.answer()


@dp.callback_query(F.data == "dep:iban")
async def iban_deposit(call: CallbackQuery):
    iban = get_setting("iban")
    owner = get_setting("iban_owner")
    if not iban:
        await call.answer("IBAN henüz admin panelinden ayarlanmamış.", show_alert=True)
        return
    user_states[call.from_user.id] = {"step": "iban_amount"}
    await call.message.answer(
      f"🏦 <b>IBAN Havale</b>\\nAlıcı: <b>{esc(owner)}</b>\\n"
      f"IBAN: <code>{esc(iban)}</code>\\n\\nYüklemek istediğin TL tutarını gönder."
    )
    await call.answer()


@dp.callback_query(F.data == "dep:tron")
async def tron_deposit(call: CallbackQuery):
    wallet = get_setting("tron_wallet")
    if not wallet:
        await call.answer("TRON cüzdanı henüz admin panelinden ayarlanmamış.", show_alert=True)
        return
    user_states[call.from_user.id] = {"step": "tron_amount"}
    await call.message.answer(
      "₮ <b>TRON USDT (TRC20)</b>\\n"
      f"Alıcı: <code>{esc(wallet)}</code>\\n"
      f"Token sözleşmesi: <code>{esc(get_setting('tron_contract'))}</code>\\n"
      f"Kur: 1 USDT = {esc(get_setting('tron_rate'))} TL\\n\\n"
      "Göndermek istediğin USDT miktarını yaz (örn. 10)."
    )
    await call.answer()


@dp.message(lambda m: m.from_user and m.from_user.id in user_states, F.photo | F.document | F.text)
async def user_payment_input(message: Message):
    uid = message.from_user.id
    state = user_states.get(uid)
    if not state:
        return
    step = state.get("step")

    if step in ("iban_amount", "tron_amount"):
        if not message.text:
            await message.answer("Lütfen tutarı sayı olarak gönder.")
            return
        try:
            amount = float(message.text.replace(",", ".").strip())
            if amount <= 0 or amount > 1_000_000:
                raise ValueError()
        except Exception:
            await message.answer("Geçerli bir tutar gir. Örnek: 10 veya 250")
            return
        ref = new_reference()
        if step == "iban_amount":
            pid = await create_payment(uid, "iban", amount, amount, ref)
            user_states[uid] = {"step": "iban_proof", "payment_id": pid, "reference": ref}
            await message.answer(
              f"Ödeme tutarı: <b>{fmt(amount)} TL</b>\\nAçıklama kodu: <code>{ref}</code>\\n\\n"
              "Havale açıklamasına bu kodu ekle ve dekont görselini/PDF'yi gönder. "
              "Dekont otomatik olarak adminlere bildirilir; banka API'si olmadan kesin doğrulama yapılamaz."
            )
        else:
            rate = float(get_setting("tron_rate", "1"))
            credit = amount * rate
            pid = await create_payment(uid, "tron_trc20", amount, credit, ref)
            user_states[uid] = {"step": "tron_hash", "payment_id": pid, "amount": amount,
                                "credit_tl": credit, "reference": ref}
            await message.answer(
              f"Talep: <b>{amount:g} USDT</b>\\nBakiye karşılığı: <b>{fmt(credit)} TL</b>\\n"
              f"Referans: <code>{ref}</code>\\n\\nÖdemeyi yukarıdaki TRON adresine USDT-TRC20 olarak gönder. "
              "Ardından işlem hash'ini (64 karakter) gönder."
            )
        return

    if step == "iban_proof":
        if message.photo:
            file_id = message.photo[-1].file_id
        elif message.document:
            file_id = message.document.file_id
        else:
            await message.answer("Dekont görseli veya PDF dosyası gönder.")
            return
        pid = state["payment_id"]
        with connect() as con:
            con.execute("UPDATE payments SET proof_file_id=?,status='manual_review' WHERE id=?",
                        (file_id, pid))
        with connect() as con:
            p = con.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
        await notify_admins(
          f"🏦 <b>IBAN dekont bildirimi</b>\\nÖdeme #{pid}\\nKullanıcı: <code>{uid}</code>\\n"
          f"Tutar: {fmt(p['amount'])} TL\\nAçıklama kodu: <code>{esc(p['reference'])}</code>\\n"
          "Durum: Banka API'si bulunmadığından manuel inceleme gerekli."
        )
        for aid in ADMIN_IDS:
            try:
                await bot.send_document(aid, file_id) if message.document else await bot.send_photo(aid, file_id)
            except Exception:
                pass
        user_states.pop(uid, None)
        await message.answer("Dekont alındı. Banka hareketi otomatik doğrulanamadığı için inceleme bekliyor.")
        return

    if step == "tron_hash":
        txid = (message.text or "").strip()
        if not re.fullmatch(r"[a-fA-F0-9]{64}", txid):
            await message.answer("Geçerli 64 karakterlik TRON işlem hash'i gönder.")
            return
        state["tx_hash"] = txid
        pid = state["payment_id"]
        with connect() as con:
            con.execute("UPDATE payments SET tx_hash=? WHERE id=? AND status='pending'", (txid, pid))
        await message.answer("🔎 İşlem blokzincirde kontrol ediliyor. Biraz bekle...")
        wallet = get_setting("tron_wallet")
        contract = get_setting("tron_contract", DEFAULT_USDT_CONTRACT)
        decimals = int(get_setting("tron_decimals", "6"))
        ok, detail = await asyncio.to_thread(
            verify_trc20_transfer, txid, wallet, contract, state["amount"], decimals
        )
        if ok:
            p = await mark_payment(pid, "approved", detail)
            if p:
                await message.answer(
                  f"✅ <b>Ödeme otomatik doğrulandı.</b>\\n{fmt(p['credit_tl'])} TL bakiyene eklendi."
                )
                await notify_admins(
                  f"✅ <b>TRON ödemesi otomatik doğrulandı</b>\\n#{pid}\\n"
                  f"Kullanıcı: <code>{uid}</code>\\nHash: <code>{txid}</code>\\n{esc(detail)}"
                )
            else:
                await message.answer("Bu ödeme daha önce işlenmiş.")
        else:
            with connect() as con:
                con.execute("UPDATE payments SET status='manual_review',note=?,checked_at=? WHERE id=?",
                            (detail, int(time.time()), pid))
            await message.answer(
              "⚠️ İşlem otomatik doğrulanamadı. Ödeme onaylanmadı; hash ve açıklama adminlere iletildi."
            )
            await notify_admins(
              f"⚠️ <b>TRON ödeme kontrolü başarısız</b>\\n#{pid}\\nKullanıcı: <code>{uid}</code>\\n"
              f"Hash: <code>{txid}</code>\\nSonuç: {esc(detail)}"
            )
        user_states.pop(uid, None)
        return


@dp.callback_query(F.data == "u:history")
async def history(call: CallbackQuery):
    with connect() as con:
        rows = con.execute("SELECT * FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 10",
                           (call.from_user.id,)).fetchall()
    if not rows:
        text = "Henüz ödeme işlemin yok."
    else:
        text = "📜 <b>Son işlemlerin</b>\\n\\n" + "\\n".join(
          f"#{r['id']} · {r['method']} · {fmt(r['amount'])} · {esc(r['status'])}"
          for r in rows
        )
    await call.message.edit_text(text, reply_markup=user_keyboard())
    await call.answer()


@dp.callback_query(F.data == "u:support")
async def support(call: CallbackQuery):
    support_text = get_setting("msg_support_text", "")
    if support_text:
        await call.message.answer(support_text, entities=saved_entities("support"), parse_mode=None,
                                  reply_markup=user_keyboard())
    else:
        await call.message.edit_text(get_setting("support"), reply_markup=user_keyboard())
    await call.answer()


# ---------------- ADMIN PANEL ----------------

@dp.callback_query(F.data.startswith("a:"))
async def admin_router(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Yetkin yok.", show_alert=True)
        return
    action = call.data.split(":")[1]
    if action == "home":
        await call.message.edit_text("🛠 <b>SMS ONAY Admin Paneli</b>", reply_markup=admin_keyboard())
    elif action == "stats":
        with connect() as con:
            users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            pay_count = con.execute("SELECT COUNT(*) n FROM payments").fetchone()["n"]
            turnover = con.execute("SELECT COALESCE(SUM(credit_tl),0) s FROM payments WHERE status='approved'").fetchone()["s"]
            waiting = con.execute("SELECT COUNT(*) n FROM payments WHERE status IN ('pending','manual_review')").fetchone()["n"]
        await call.message.answer(
          f"📊 <b>İstatistikler</b>\\nKullanıcı: {users}\\nÖdeme: {pay_count}\\n"
          f"Onaylanan bakiye: {fmt(turnover)} TL\\nBekleyen inceleme: {waiting}", reply_markup=back_admin()
        )
    elif action == "users":
        with connect() as con:
            rows = con.execute("SELECT user_id,username,balance FROM users ORDER BY created_at DESC LIMIT 20").fetchall()
        body = "\\n".join(f"{r['user_id']} @{esc(r['username'])} · {fmt(r['balance'])} TL" for r in rows)
        await call.message.answer("<b>Son kullanıcılar</b>\\n" + (body or "Kullanıcı yok."), reply_markup=back_admin())
    elif action == "products":
        with connect() as con:
            rows = con.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
        body = "\\n".join(
          f"#{r['id']} {esc(r['name'])} — {fmt(r['price'])} TL ({'aktif' if r['active'] else 'pasif'})"
          for r in rows
        )
        await call.message.answer(
          "<b>Ürünler</b>\\n" + (body or "Ürün yok.") +
          "\\n\\n/urun_ekle Ad | Fiyat | Açıklama\\n/urun_sil ID", reply_markup=back_admin()
        )
    elif action == "addproduct":
        admin_states[call.from_user.id] = "add_product"
        await call.message.answer("Ürün bilgilerini gönder: <code>Ad | Fiyat | Açıklama</code>")
    elif action == "iban":
        await call.message.answer(
          f"Mevcut IBAN: <code>{esc(get_setting('iban') or 'Ayarlı değil')}</code>\\n"
          f"Alıcı: {esc(get_setting('iban_owner') or 'Ayarlı değil')}\\n\\n"
          "/iban_ayarla IBAN | Alıcı Adı", reply_markup=back_admin()
        )
    elif action == "tron":
        await call.message.answer(
          f"Cüzdan: <code>{esc(get_setting('tron_wallet') or 'Ayarlı değil')}</code>\\n"
          f"USDT sözleşmesi: <code>{esc(get_setting('tron_contract'))}</code>\\n"
          f"Ondalık: {esc(get_setting('tron_decimals'))}\\n"
          f"Kur: 1 USDT = {esc(get_setting('tron_rate'))} TL\\n\\n"
          "/tron_cuzdan T...\\n/tron_sozlesme T...\\n/tron_kur 32.5\\n/tron_ondalik 6",
          reply_markup=back_admin()
        )
    elif action == "messages":
        await call.message.answer(
          "/hosgeldin_mesaji Yeni mesaj\\n/destek_mesaji Yeni mesaj", reply_markup=back_admin()
        )
    elif action == "emoji":
        await call.message.answer(
          "Premium emoji ayarları:\\n/emoji_ayarla anahtar emoji_id\\n"
          "Örnek: /emoji_ayarla menu 5368324170671202286\\n"
          "Kayıtlı emoji ID'leri yedeklenir. Mesajlara özel emoji entity eklemek için "
          "Telegram custom emoji mesaj entity'si gerekir; buton metinlerinde Telegram kısıtları geçerlidir.",
          reply_markup=back_admin()
        )
    elif action == "pending":
        with connect() as con:
            rows = con.execute(
              "SELECT id,user_id,method,amount,status,reference,note FROM payments "
              "WHERE status IN ('pending','manual_review') ORDER BY id DESC LIMIT 15"
            ).fetchall()
        body = "\\n\\n".join(
          f"#{r['id']} · {r['method']} · {fmt(r['amount'])} · {r['status']}\\n"
          f"Kullanıcı: {r['user_id']} · {r['reference']}\\n{esc(r['note'])}"
          for r in rows
        )
        await call.message.answer("<b>Ödeme bildirimleri</b>\\n" + (body or "Bekleyen işlem yok."),
                                  reply_markup=back_admin())
    elif action == "backup":
        kb = InlineKeyboardMarkup(inline_keyboard=[
          [InlineKeyboardButton(text="📤 Şimdi yedekle", callback_data="a:backupnow")],
          [InlineKeyboardButton(text="📥 Yedek yükle", callback_data="a:restore")],
          [InlineKeyboardButton(text="⬅️ Geri", callback_data="a:home")]
        ])
        await call.message.answer(f"Yedek aralığı: {BACKUP_INTERVAL} saniye (10 dakika varsayılan).",
                                  reply_markup=kb)
    elif action == "backupnow":
        try:
            await send_backup()
            await call.message.answer("✅ Yedek backup grubuna gönderildi.")
        except Exception as e:
            await call.message.answer(f"Yedekleme hatası: {esc(e)}")
    elif action == "restore":
        admin_states[call.from_user.id] = "restore"
        await call.message.answer("Geri yüklenecek SMS ONAY .zip yedeğini gönder.")
    await call.answer()




@dp.callback_query(F.data.startswith("cfg:"))
async def config_button_handler(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Yetkin yok.", show_alert=True)
        return
    key = call.data.split(":", 1)[1]
    prompts = {
      "iban": ("IBAN numarasını gönder:", "set_iban"),
      "iban_owner": ("IBAN alıcı adını gönder:", "set_iban_owner"),
      "tron_wallet": ("TRON (T...) cüzdan adresini gönder:", "set_tron_wallet"),
      "tron_contract": ("USDT-TRC20 sözleşme adresini gönder:", "set_tron_contract"),
      "tron_rate": ("1 USDT karşılığı TL kurunu gönder (örn. 32.5):", "set_tron_rate"),
      "tron_decimals": ("Token ondalık sayısını gönder (USDT için 6):", "set_tron_decimals"),
      "msg_welcome": ("Yeni karşılama mesajını gönder. Premium emojiler, biçimlendirme ve satır sonları korunur.", "set_msg_welcome"),
      "msg_support": ("Yeni destek mesajını gönder. Premium emojiler ve biçimlendirme korunur.", "set_msg_support"),
      "emoji_menu": ("Menü başlığında gösterilecek Premium emoji(leri) içeren mesajı gönder. Bot bu mesajı kullanıcılara normal sohbet mesajı olarak gönderecek.", "set_emoji_menu")
    }
    if key == "iban_clear":
        put_setting("iban", ""); put_setting("iban_owner", "")
        await call.answer("IBAN bilgileri silindi.", show_alert=True)
        await call.message.answer("IBAN bilgileri silindi.", reply_markup=iban_settings_kb())
        return
    if key == "tron_clear":
        put_setting("tron_wallet", "")
        await call.answer("TRON cüzdanı silindi.", show_alert=True)
        await call.message.answer("TRON cüzdanı silindi.", reply_markup=tron_settings_kb())
        return
    if key == "emoji_clear":
        put_setting("msg_menu_emoji_text", "")
        put_setting("msg_menu_emoji_entities", "[]")
        await call.answer("Menü emojisi silindi.", show_alert=True)
        await call.message.answer("Menü emojisi silindi.", reply_markup=emoji_settings_kb())
        return
    if key in prompts:
        prompt, state = prompts[key]
        admin_states[call.from_user.id] = state
        await call.message.answer(prompt, reply_markup=inline([[InlineKeyboardButton(text="İptal", callback_data="a:home")]]))
    await call.answer()


@dp.callback_query(F.data.startswith("prod:"))
async def product_button_handler(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Yetkin yok.", show_alert=True)
        return
    _, action, raw_id = call.data.split(":")
    pid = int(raw_id)
    with connect() as con:
        product = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if not product:
        await call.answer("Ürün bulunamadı.", show_alert=True)
        return
    if action == "delete":
        with connect() as con:
            con.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
        await call.message.edit_text("Ürün pasife alındı.", reply_markup=back_admin())
    elif action == "toggle":
        new_value = 0 if product["active"] else 1
        with connect() as con:
            con.execute("UPDATE products SET active=? WHERE id=?", (new_value, pid))
        await call.message.edit_text("Ürün durumu güncellendi.", reply_markup=back_admin())
    elif action == "price":
        admin_states[call.from_user.id] = f"edit_price:{pid}"
        await call.message.answer("Yeni ürün fiyatını TL olarak gönder:")
    elif action == "name":
        admin_states[call.from_user.id] = f"edit_name:{pid}"
        await call.message.answer("Yeni ürün adını gönder:")
    else:
        kb = inline([
          [InlineKeyboardButton(text="✏️ Adı değiştir", callback_data=f"prod:name:{pid}"),
           InlineKeyboardButton(text="💰 Fiyatı değiştir", callback_data=f"prod:price:{pid}")],
          [InlineKeyboardButton(text="🟢 Aktif / Pasif", callback_data=f"prod:toggle:{pid}"),
           InlineKeyboardButton(text="🗑 Pasife al", callback_data=f"prod:delete:{pid}")],
          [InlineKeyboardButton(text="⬅️ Ürün listesi", callback_data="a:products")]
        ])
        await call.message.answer(
          f"<b>{esc(product['name'])}</b>\nFiyat: {fmt(product['price'])} TL\nDurum: {'Aktif' if product['active'] else 'Pasif'}",
          reply_markup=kb)
    await call.answer()


@dp.callback_query(F.data.startswith("payadmin:"))
async def payment_admin_button(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Yetkin yok.", show_alert=True)
        return
    _, action, raw_id = call.data.split(":")
    pid = int(raw_id)
    with connect() as con:
        row = con.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
        if not row or row["status"] not in ("pending", "manual_review"):
            await call.answer("İşlem zaten sonuçlanmış.", show_alert=True)
            return
        if action == "approve":
            con.execute("UPDATE payments SET status='approved',note='Admin tarafından harici kayıt kontrol edilerek onaylandı',checked_at=?,credited_at=? WHERE id=?",
                        (int(time.time()), int(time.time()), pid))
            con.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (row["credit_tl"], row["user_id"]))
        else:
            con.execute("UPDATE payments SET status='rejected',note='Admin tarafından reddedildi',checked_at=? WHERE id=?",
                        (int(time.time()), pid))
    await bot.send_message(row["user_id"], "✅ Ödemen doğrulandı ve bakiyene eklendi." if action == "approve" else "❌ Ödeme bildirimin reddedildi.")
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer("İşlem tamamlandı.")


@dp.message(Command("urun_ekle"))
async def cmd_add_product(message: Message):
    if not is_admin(message.from_user.id):
        return
    raw = message.text.partition(" ")[2]
    try:
        name, price, desc = [x.strip() for x in raw.split("|", 2)]
        price = float(price.replace(",", "."))
        if price <= 0 or not name:
            raise ValueError()
        with connect() as con:
            con.execute("INSERT INTO products(name,description,price,created_at) VALUES(?,?,?,?)",
                        (name[:100], desc[:300], price, int(time.time())))
        await message.answer("✅ Ürün eklendi.")
    except Exception:
        await message.answer("Kullanım: /urun_ekle Ürün | Fiyat | Açıklama")


@dp.message(Command("urun_sil"))
async def cmd_delete_product(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        pid = int(message.text.split(maxsplit=1)[1])
        with connect() as con:
            con.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
        await message.answer("Ürün pasife alındı.")
    except Exception:
        await message.answer("Kullanım: /urun_sil ID")


@dp.message(Command("iban_ayarla"))
async def cmd_set_iban(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        iban, owner = message.text.partition(" ")[2].split("|", 1)
        put_setting("iban", iban.strip())
        put_setting("iban_owner", owner.strip())
        await message.answer("✅ IBAN ve alıcı adı kaydedildi.")
    except Exception:
        await message.answer("Kullanım: /iban_ayarla TR... | Alıcı Adı")


@dp.message(Command("tron_cuzdan"))
async def cmd_tron_wallet(message: Message):
    if not is_admin(message.from_user.id):
        return
    address = message.text.partition(" ")[2].strip()
    try:
        b58decode_check(address)
        put_setting("tron_wallet", address)
        await message.answer("✅ TRON alıcı cüzdanı kaydedildi.")
    except Exception as e:
        await message.answer(f"Geçersiz TRON adresi: {esc(e)}")


@dp.message(Command("tron_sozlesme"))
async def cmd_tron_contract(message: Message):
    if not is_admin(message.from_user.id):
        return
    address = message.text.partition(" ")[2].strip()
    try:
        b58decode_check(address)
        put_setting("tron_contract", address)
        await message.answer("✅ TRC20 token sözleşmesi kaydedildi.")
    except Exception as e:
        await message.answer(f"Geçersiz sözleşme adresi: {esc(e)}")


@dp.message(Command("tron_kur"))
async def cmd_tron_rate(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        rate = float(message.text.split(maxsplit=1)[1].replace(",", "."))
        if rate <= 0:
            raise ValueError()
        put_setting("tron_rate", rate)
        await message.answer(f"✅ Kur ayarlandı: 1 USDT = {fmt(rate)} TL")
    except Exception:
        await message.answer("Kullanım: /tron_kur 32.5")


@dp.message(Command("tron_ondalik"))
async def cmd_tron_decimals(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        n = int(message.text.split(maxsplit=1)[1])
        if not 0 <= n <= 18:
            raise ValueError()
        put_setting("tron_decimals", n)
        await message.answer("Ondalık basamak kaydedildi.")
    except Exception:
        await message.answer("Kullanım: /tron_ondalik 6")


@dp.message(Command("hosgeldin_mesaji"))
async def cmd_welcome(message: Message):
    if not is_admin(message.from_user.id):
        return
    value = message.text.partition(" ")[2].strip()
    if value:
        put_setting("welcome", value[:3500])
        await message.answer("Başlangıç mesajı güncellendi.")
    else:
        await message.answer("Kullanım: /hosgeldin_mesaji Yeni mesaj")


@dp.message(Command("destek_mesaji"))
async def cmd_support(message: Message):
    if not is_admin(message.from_user.id):
        return
    value = message.text.partition(" ")[2].strip()
    if value:
        put_setting("support", value[:2000])
        await message.answer("Destek mesajı güncellendi.")
    else:
        await message.answer("Kullanım: /destek_mesaji Yeni mesaj")


@dp.message(Command("emoji_ayarla"))
async def cmd_emoji(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        key, emoji_id = message.text.split(maxsplit=2)[1:]
        if not emoji_id.isdigit():
            raise ValueError()
        try:
            data = json.loads(get_setting("custom_emojis", "{}"))
        except Exception:
            data = {}
        data[key] = emoji_id
        put_setting("custom_emojis", json.dumps(data))
        await message.answer(f"✅ {esc(key)} premium emoji ID kaydedildi.")
    except Exception:
        await message.answer("Kullanım: /emoji_ayarla anahtar emoji_id")


@dp.message(Command("yedek"))
async def cmd_backup(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        await send_backup()
        await message.answer("✅ Yedek backup grubuna gönderildi.")
    except Exception as e:
        await message.answer(f"Yedekleme başarısız: {esc(e)}")


@dp.message(Command("yedek_yukle"))
async def cmd_restore(message: Message):
    if not is_admin(message.from_user.id):
        return
    admin_states[message.from_user.id] = "restore"
    await message.answer("Yedek .zip dosyasını gönder.")


@dp.message(F.document)
async def admin_document_handler(message: Message):
    if not is_admin(message.from_user.id) or admin_states.get(message.from_user.id) != "restore":
        return
    if not (message.document.file_name or "").lower().endswith(".zip"):
        await message.answer("Yalnızca .zip yedek dosyası kabul edilir.")
        return
    fd, tmp_name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        await bot.download(message.document, destination=tmp)
        restore_backup(tmp)
        admin_states.pop(message.from_user.id, None)
        await message.answer("✅ Yedek geri yüklendi. Botu yeniden başlat.")
    except Exception as e:
        await message.answer(f"❌ Geri yükleme başarısız: {esc(e)}")
    finally:
        tmp.unlink(missing_ok=True)


@dp.message(lambda m: m.from_user and m.from_user.id in admin_states,
            F.text | F.photo | F.document)
async def admin_state_handler(message: Message):
    if not is_admin(message.from_user.id):
        return
    uid = message.from_user.id
    state = admin_states.get(uid, "")

    # Restore uploads are handled by the dedicated document handler.
    if state == "restore":
        return

    if state in ("set_msg_welcome", "set_msg_support", "set_emoji_menu"):
        if not message.text and not message.caption:
            await message.answer("Lütfen metin içeren bir mesaj gönder. Premium emoji varsa entity bilgisiyle birlikte kaydedilir.")
            return
        slot = {"set_msg_welcome": "welcome", "set_msg_support": "support",
                "set_emoji_menu": "menu_emoji"}[state]
        save_message_slot(slot, message)
        admin_states.pop(uid, None)
        await message.answer("✅ Mesaj ve varsa Premium emoji entity'leri kaydedildi.", reply_markup=admin_keyboard())
        return

    raw = (message.text or "").strip()
    if state == "set_iban":
        if not raw:
            await message.answer("IBAN boş olamaz. Tekrar gönder:")
            return
        put_setting("iban", raw)
        admin_states.pop(uid, None)
        await message.answer("✅ IBAN kaydedildi.", reply_markup=iban_settings_kb())
    elif state == "set_iban_owner":
        if not raw:
            await message.answer("Alıcı adı boş olamaz. Tekrar gönder:")
            return
        put_setting("iban_owner", raw[:120])
        admin_states.pop(uid, None)
        await message.answer("✅ Alıcı adı kaydedildi.", reply_markup=iban_settings_kb())
    elif state == "set_tron_wallet":
        try:
            b58decode_check(raw)
            put_setting("tron_wallet", raw)
            admin_states.pop(uid, None)
            await message.answer("✅ TRON cüzdanı kaydedildi.", reply_markup=tron_settings_kb())
        except Exception as e:
            await message.answer(f"Adres geçersiz: {esc(e)}. Yeniden gönder:")
    elif state == "set_tron_contract":
        try:
            b58decode_check(raw)
            put_setting("tron_contract", raw)
            admin_states.pop(uid, None)
            await message.answer("✅ Token sözleşmesi kaydedildi.", reply_markup=tron_settings_kb())
        except Exception as e:
            await message.answer(f"Sözleşme adresi geçersiz: {esc(e)}. Yeniden gönder:")
    elif state == "set_tron_rate":
        try:
            val = float(raw.replace(",", "."))
            if val <= 0: raise ValueError()
            put_setting("tron_rate", val)
            admin_states.pop(uid, None)
            await message.answer(f"✅ Kur kaydedildi: 1 USDT = {fmt(val)} TL", reply_markup=tron_settings_kb())
        except Exception:
            await message.answer("Geçerli bir pozitif sayı gönder. Örnek: 32.5")
    elif state == "set_tron_decimals":
        try:
            val = int(raw)
            if not 0 <= val <= 18: raise ValueError()
            put_setting("tron_decimals", val)
            admin_states.pop(uid, None)
            await message.answer("✅ Ondalık basamak kaydedildi.", reply_markup=tron_settings_kb())
        except Exception:
            await message.answer("0 ile 18 arasında tam sayı gönder. USDT için genellikle 6.")
    elif state == "add_product":
        try:
            name, price, desc = [x.strip() for x in raw.split("|", 2)]
            price = float(price.replace(",", "."))
            if price <= 0 or not name: raise ValueError()
            with connect() as con:
                con.execute("INSERT INTO products(name,description,price,created_at) VALUES(?,?,?,?)",
                            (name[:100], desc[:300], price, int(time.time())))
            admin_states.pop(uid, None)
            await message.answer("✅ Ürün eklendi.", reply_markup=admin_keyboard())
        except Exception:
            await message.answer("Format: Ürün adı | Fiyat | Açıklama")
    elif state.startswith("edit_price:"):
        try:
            pid = int(state.split(":")[1]); price = float(raw.replace(",", "."))
            if price <= 0: raise ValueError()
            with connect() as con: con.execute("UPDATE products SET price=? WHERE id=?", (price, pid))
            admin_states.pop(uid, None)
            await message.answer("✅ Ürün fiyatı güncellendi.", reply_markup=admin_keyboard())
        except Exception:
            await message.answer("Geçerli fiyat gönder. Örnek: 125")
    elif state.startswith("edit_name:"):
        try:
            pid = int(state.split(":")[1])
            if not raw: raise ValueError()
            with connect() as con: con.execute("UPDATE products SET name=? WHERE id=?", (raw[:100], pid))
            admin_states.pop(uid, None)
            await message.answer("✅ Ürün adı güncellendi.", reply_markup=admin_keyboard())
        except Exception:
            await message.answer("Ürün adı boş olamaz. Tekrar gönder:")



@dp.message(Command("odeme_onay"))
async def cmd_payment_approve(message: Message):
    """Admin only: use only after checking the actual bank statement."""
    if not is_admin(message.from_user.id):
        return
    try:
        pid = int(message.text.split(maxsplit=1)[1])
        with connect() as con:
            row = con.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
            if not row or row["status"] not in ("pending", "manual_review"):
                await message.answer("Ödeme bulunamadı veya daha önce işlendi.")
                return
            con.execute("UPDATE payments SET status='approved',note='Admin tarafından banka kaydından doğrulandı',checked_at=?,credited_at=? WHERE id=?",
                        (int(time.time()), int(time.time()), pid))
            con.execute("UPDATE users SET balance=balance+? WHERE user_id=?",
                        (row["credit_tl"], row["user_id"]))
        await bot.send_message(row["user_id"], f"✅ #{pid} numaralı ödemen doğrulandı. {fmt(row['credit_tl'])} TL bakiyene eklendi.")
        await message.answer("Ödeme onaylandı ve bakiye yüklendi.")
    except Exception:
        await message.answer("Kullanım: /odeme_onay ID")


@dp.message(Command("odeme_red"))
async def cmd_payment_reject(message: Message):
    if not is_admin(message.from_user.id):
        return
    try:
        pid = int(message.text.split(maxsplit=1)[1])
        with connect() as con:
            row = con.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
            if not row or row["status"] not in ("pending", "manual_review"):
                await message.answer("Ödeme bulunamadı veya daha önce işlendi.")
                return
            con.execute("UPDATE payments SET status='rejected',note='Admin tarafından reddedildi',checked_at=? WHERE id=?",
                        (int(time.time()), pid))
        await bot.send_message(row["user_id"], f"❌ #{pid} numaralı ödeme bildirimin reddedildi.")
        await message.answer("Ödeme reddedildi.")
    except Exception:
        await message.answer("Kullanım: /odeme_red ID")


# ---------------- STARTUP ----------------

async def main():
    init_db()
    asyncio.create_task(backup_worker())
    log.info("SMS ONAY başlatılıyor.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
