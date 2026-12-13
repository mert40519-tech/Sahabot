#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SAHA / GİRİŞ BOTU — tek dosya, Railway uyumlu.
Yedek: gizli grupta pinlenen JSON. Butonlarda emoji P() / btn_emoji(), mesajlarda premium E().
"""

import os
import io
import json
import html
import uuid
import asyncio
import logging
import datetime
from zoneinfo import ZoneInfo

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    MessageEntity,
)
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ------------------------------------------------------------------ AYARLAR
BOT_RELEASE = "MATADOR-2026.12.13-r2"
TOKEN = os.environ.get("BOT_TOKEN", "9288527076:AAEyQS52aTSoObqtcEbqFS5ujnfGeFnBSLY").strip()
BACKUP_CHAT_ID = os.environ.get("BACKUP_CHAT_ID", "-1005892558043").strip()
ANNOUNCE_CHAT_ID = os.environ.get("CHAT_ID", "").strip() or BACKUP_CHAT_ID
WALLET_BOT = os.environ.get("WALLET_BOT", "Ahpabwalletbot").strip().lstrip("@")

ADMIN_IDS = set()
for _p in (os.environ.get("ADMIN_IDS", "9195108334") + "," + os.environ.get("ADMIN_ID", "")).split(","):
    _p = _p.strip()
    if _p.lstrip("-").isdigit():
        ADMIN_IDS.add(int(_p))

TZ = ZoneInfo("Europe/Istanbul")
DATA_PATH = "data.json"
BACKUP_DELAY = 4.0
RAPOR_SAAT = (23, 45)
STOP_SAAT = (23, 55)

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s | %(message)s", level=logging.INFO)
log = logging.getLogger("bot")

# ------------------------------------------------------------------ VARSAYILANLAR
def _e(c):
    return {"c": c, "id": None}


DEFAULT = {
    "seq": 1000,
    "saha": {"aktif": False, "ad_soyad": None, "iban": None, "banka": None, "oran": 40},
    "emojis": {
        "check": _e("✅"), "cross": _e("❌"), "iban": _e("💳"), "kt": _e("📩"),
        "saha_on": _e("🟢"), "saha_off": _e("🔴"), "oran": _e("🎯"), "user": _e("👤"),
        "bell": _e("🔔"), "cash": _e("💵"), "kasa": _e("🧾"), "wallet": _e("💳"),
        "adres": _e("🔖"), "cek": _e("⬇️"), "plus": _e("➕"), "trash": _e("🗑"),
        "rapor": _e("📅"), "wait": _e("⏳"), "info": _e("ℹ️"), "lock": _e("🔒"),
        "paint": _e("🎨"), "text": _e("📝"), "back": _e("↩️"), "reset": _e("♻️"),
        "off": _e("🔌"), "key": _e("🔑"),
    },
    "texts": {
        "welcome": (
            "{user} <b>Hoş geldiniz</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{saha_on} <b>Saha Durumu:</b> {durum}\n"
            "{oran} <b>Güncel Oran:</b> %{oran}\n"
            "{iban} <b>Güncel IBAN:</b> <code>{iban_txt}</code>\n\n"
            "/iban — Güncel IBAN bilgisi\n"
            "/kt Ad Soyad Tutar — Atış bildirimi\n"
            "/kasa — Kasa ve hakediş bilgisi\n"
            "/kasacek — Hakediş çekim talebi\n"
            "/adres — Çekim (TRX) adresi kaydı"
        ),
        "panel": (
            "{info} <b>YÖNETİCİ PANELİ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{saha} <b>Saha:</b> {durum}\n"
            "{oran} <b>Oran:</b> %{deger}\n"
            "{iban} <b>IBAN:</b> <code>{iban_txt}</code>"
        ),
        "kt_ad": "{kt} <b>ATIŞ BİLDİRİMİ (1/2)</b>\n━━━━━━━━━━━━━━━━━━━━\nLütfen <b>Ad Soyad</b> bilgisini giriniz:",
        "kt_tutar": "{kt} <b>ATIŞ BİLDİRİMİ (2/2)</b>\n━━━━━━━━━━━━━━━━━━━━\nLütfen <b>Miktar</b> bilgisini giriniz:",
        "kt_alindi": (
            "{wait} <b>İşleme alınıyor...</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{user} <b>Alıcı:</b> {ad}\n"
            "{cash} <b>Tutar:</b> {miktar}\n"
            "{info} <b>Durum:</b> Yönetici onayı bekleniyor.\n"
            "{kasa} <b>İşlem No:</b> <code>{islem_no}</code>"
        ),
        "kt_onay": (
            "{check} <b>MATADOR — ATIŞ ONAYLANDI</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "📋 <b>İşlem No:</b> <code>{islem_no}</code>\n"
            "💵 <b>Atış Tutarı:</b> {miktar}\n"
            "📉 <b>Komisyon:</b> %{oran}\n"
            "💸 <b>Kesinti:</b> {kesinti}\n"
            "✅ <b>Eklenen Hakediş:</b> {eklenen}\n"
            "💼 <b>Güncel Çekilebilir Kasa:</b> {guncel_kasa}"
        ),
        "kt_red": (
            "{cross} <b>MATADOR — ATIŞ REDDEDİLDİ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{kasa} <b>İşlem No:</b> <code>{islem_no}</code>\n"
            "{user} <b>Alıcı:</b> {ad}\n"
            "{cash} <b>Atış Tutarı:</b> {miktar}"
        ),
        "cekim": (
            "{check} <b>ÇEKİM TALEBİNİZ ALINDI</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{cash} <b>Talep Tutarı:</b> {miktar}\n"
            "{adres} <b>Çekim Adresi:</b> <code>{adres_no}</code>\n\n"
            "{wallet} Ödeme sürecine ilişkin bilgilendirme ve geri dönüşler "
            "@{wallet_bot} üzerinden sağlanacaktır.\n\n"
            "<b>Matador Saha</b>"
        ),
        "saha_stop": (
            "{off} <b>Matador Saha — SAHA DURUMU: STOP / BLOKE</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Lütfen yeni IBAN paylaşılana kadar <b>atış almayınız</b>.\n"
            "{iban} /iban komutu ile güncel IBAN kontrolü yapabilirsiniz."
        ),
        "iban_ok": (
            "{iban} <b>Matador Saha — YENİ IBAN AKTİF</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{user} <b>Ad Soyad:</b> {ad}\n"
            "{iban} <b>IBAN:</b> <code>{no}</code>\n"
            "{kasa} <b>Banka:</b> {banka}\n\n"
            "{check} <b>Atış alınabilir.</b>\n"
            "{iban} /iban komutu ile IBAN bilgisi alabilirsiniz."
        ),
        "yetkisiz": (
            "{lock} <b>Erişim Yetkiniz Bulunmamaktadır</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{bell} Yöneticiye erişim talebiniz iletildi. Lütfen onay bekleyiniz."
        ),
        "onaylandi": "{check} <b>İşlem izniniz onaylandı.</b> /start ile botu kullanmaya başlayabilirsiniz.",
        "reddedildi": "{cross} <b>Erişim talebiniz reddedildi.</b>",
        "banli": "{cross} <b>Bot erişiminiz kısıtlandı.</b>\n\nDetay için yöneticiyle iletişime geçiniz.",
        "duyuru": "{bell} <b>Matador Saha — DUYURU</b>\n━━━━━━━━━━━━━━━━━━━━\n{metin}",
        "cekildi": (
            "{check} <b>Matador Saha — ÇEKİM ONAYLANDI</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{cash} <b>Ödenen Tutar:</b> {miktar}\n"
            "{adres} <b>Çekim Adresi:</b> <code>{adres_no}</code>\n"
            "{kasa} <b>Güncel Kasa:</b> {kasa_tutar}\n\n"
            "<b>Matador Saha</b>"
        ),
        "cekilmedi": (
            "{cross} <b>Matador Saha — ÇEKİM REDDEDİLDİ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "{cash} <b>Tutar:</b> {miktar}\n"
            "{kasa} <b>Güncel Kasa:</b> {kasa_tutar}\n\n"
            "<b>Matador Saha</b>"
        ),
    },
    "users": {},
    "atislar": [],
    "cekimler": [],
    "_backup": {"chat_id": None, "msg_id": None},
}

EMOJI_META = {
    "check": "Onay", "cross": "Red / İptal", "iban": "IBAN", "kt": "Atış bildirimi",
    "saha_on": "Saha aktif", "saha_off": "Saha stop", "oran": "Oran", "user": "Kullanıcı",
    "bell": "Duyuru", "cash": "Para", "kasa": "Kasa", "wallet": "Cüzdan",
    "adres": "Çekim adresi", "cek": "Hakediş çek", "plus": "Ekle", "trash": "Sil",
    "rapor": "Rapor", "wait": "Bekleme", "info": "Bilgi", "lock": "Kilit / ban",
    "paint": "Emoji paneli", "text": "Metin paneli", "back": "Geri", "reset": "Sıfırla",
    "off": "Stop", "key": "Anahtar",
}

TEXT_META = {
    "welcome": "/start karşılama",
    "panel": "Yönetici paneli",
    "kt_ad": "/kt 1. adım",
    "kt_tutar": "/kt 2. adım",
    "kt_alindi": "/kt bildirim alındı",
    "kt_onay": "Atış onaylandı",
    "kt_red": "Atış reddedildi",
    "cekim": "Çekim talebi alındı",
    "saha_stop": "Saha stop duyurusu",
    "iban_ok": "IBAN eklendi duyurusu",
    "yetkisiz": "Yetkisiz erişim",
    "onaylandi": "İzin onaylandı",
    "reddedildi": "İzin reddedildi",
    "banli": "Ban mesajı",
    "duyuru": "Duyuru şablonu",
    "cekildi": "Çekim onaylandı",
    "cekilmedi": "Çekim reddedildi",
}

DATA = {}
_backup_task = None
_LOCAL_DATA_VALID = False

# ------------------------------------------------------------------ VERİ
def _deep_merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v


def load_local():
    global DATA, _LOCAL_DATA_VALID
    _LOCAL_DATA_VALID = False
    DATA = json.loads(json.dumps(DEFAULT))
    if os.path.exists(DATA_PATH):
        try:
            with open(DATA_PATH, encoding="utf-8") as f:
                _deep_merge(DATA, json.load(f))
                _LOCAL_DATA_VALID = True
        except Exception:
            log.exception("yerel veri okunamadı")
    for k, v in DEFAULT["emojis"].items():
        DATA["emojis"].setdefault(k, v)
    for k, v in DEFAULT["texts"].items():
        DATA["texts"].setdefault(k, v)


async def save(bot):
    global _backup_task
    payload = json.dumps(DATA, ensure_ascii=False, indent=1)
    try:
        tmp_path = DATA_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, DATA_PATH)
    except Exception:
        log.exception("diske atomik kayıt yapılamadı")
    if bot and BACKUP_CHAT_ID:
        if _backup_task and not _backup_task.done():
            _backup_task.cancel()
        _backup_task = asyncio.create_task(_push_later(bot, payload))


async def _push_later(bot, payload):
    try:
        await asyncio.sleep(BACKUP_DELAY)
        await push_backup(bot, payload)
    except asyncio.CancelledError:
        pass


async def push_backup(bot, payload):
    try:
        old = DATA.get("_backup") or {}
        msg = await bot.send_document(
            BACKUP_CHAT_ID,
            InputFile(io.BytesIO(payload.encode("utf-8")), filename="yedek.json"),
            caption="🗄 otomatik yedek",
        )
        pinned = False
        try:
            await bot.pin_chat_message(BACKUP_CHAT_ID, msg.message_id, disable_notification=True)
            pinned = True
        except Exception:
            log.warning("Yeni yedek gönderildi ancak sabitlenemedi; eski yedek korunuyor.")
        if pinned:
            DATA["_backup"] = {"chat_id": BACKUP_CHAT_ID, "msg_id": msg.message_id}
            tmp_path = DATA_PATH + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(DATA, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, DATA_PATH)
            if old.get("chat_id") and old.get("msg_id") and str(old["msg_id"]) != str(msg.message_id):
                try:
                    await bot.unpin_chat_message(old["chat_id"], old["msg_id"])
                    await bot.delete_message(old["chat_id"], old["msg_id"])
                except Exception:
                    log.warning("Eski yedek temizlenemedi; yeni yedek korunuyor.")
    except Exception:
        log.exception("yedek gönderilemedi")


async def restore_from_backup(bot):
    global DATA
    if _LOCAL_DATA_VALID:
        log.info("geçerli yerel veri bulundu; eski Telegram yedeği yüklenmedi")
        return
    if not BACKUP_CHAT_ID:
        return
    try:
        chat = await bot.get_chat(BACKUP_CHAT_ID)
        pm = getattr(chat, "pinned_message", None)
        if pm and pm.document:
            f = await pm.document.get_file()
            raw = await f.download_as_bytearray()
            fresh = json.loads(json.dumps(DEFAULT))
            _deep_merge(fresh, json.loads(bytes(raw).decode("utf-8")))
            DATA = fresh
            DATA["_backup"] = {"chat_id": BACKUP_CHAT_ID, "msg_id": pm.message_id}
            log.info("yedekten geri yüklendi")
    except Exception:
        log.exception("yedek geri yüklenemedi")

# ------------------------------------------------------------------ YARDIMCI
def is_admin(uid) -> bool:
    return int(uid) in ADMIN_IDS


def E(key: str) -> str:
    e = DATA["emojis"].get(key) or {}
    if e.get("id"):
        return f'<tg-emoji emoji-id="{e["id"]}">{html.escape(e.get("c") or "⭐")}</tg-emoji>'
    return html.escape(e.get("c", ""))


def P(key: str) -> str:
    e = DATA["emojis"].get(key) or {}
    if e.get("btn"):
        return str(e["btn"]).strip()[:4]
    if e.get("id"):
        return ""
    return str(e.get("c", "")).strip()[:4]


def btn_emoji(key: str, label: str, callback_data: str) -> InlineKeyboardButton:
    e = DATA["emojis"].get(key) or {}
    custom_id = str(e["id"]).strip() if e.get("id") else None
    prefix = P(key)
    text = f"{prefix} {label}".strip() if prefix else label
    if custom_id:
        try:
            return InlineKeyboardButton(
                text=text,
                callback_data=callback_data,
                icon_custom_emoji_id=custom_id,
            )
        except TypeError:
            return InlineKeyboardButton(
                text=text,
                callback_data=callback_data,
                api_kwargs={"icon_custom_emoji_id": custom_id},
            )
    return InlineKeyboardButton(text=text, callback_data=callback_data)


def esc(v) -> str:
    return html.escape(str(v if v is not None else ""))


def money(v) -> str:
    v = float(v)
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


class _Safe(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def T(key: str, **kw) -> str:
    tpl = DATA["texts"].get(key) or DEFAULT["texts"].get(key, "")
    kw.setdefault("wallet_bot", WALLET_BOT)
    return tpl.format_map(_Safe(kw))


def _atis_onay_karti(a: dict, kesinti: float, eklenen: float, guncel_kasa: float) -> io.BytesIO:
    """Onaylanan atış için Telegram'a gönderilecek MATADOR tasarım kartı."""
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1200, 1080
    im = Image.new("RGB", (W, H))
    px = im.load()
    for y in range(H):
        t = y / max(1, H - 1)
        c = (int(8 + 13*t), int(7 + 5*t), int(25 + 25*t))
        for x in range(W):
            glow = max(0, 1 - abs(x - W*0.5)/(W*0.7))
            px[x, y] = (min(255, c[0] + int(12*glow)), min(255, c[1] + int(2*glow)), min(255, c[2] + int(25*glow)))
    d = ImageDraw.Draw(im)
    regular = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    bold = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    def font(size, is_bold=False):
        path = bold if is_bold else regular
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            return ImageFont.load_default()
    white, muted, purple, green = (245, 241, 255), (190, 178, 220), (166, 65, 255), (40, 235, 100)
    d.rounded_rectangle((35, 35, W-35, H-35), radius=42, outline=purple, width=5, fill=(13, 12, 32))
    d.rounded_rectangle((75, 75, W-75, 230), radius=28, outline=(20, 170, 70), width=4, fill=(9, 30, 26))
    d.text((W//2, 115), '✓  MATADOR - ATIS ONAYLANDI  ✓', font=font(43, True), fill=green, anchor='mm')
    d.text((95, 285), 'İŞLEM BİLGİLERİ', font=font(27, True), fill=purple)
    d.line((95, 330, W-95, 330), fill=(92, 42, 150), width=3)
    rows = [
        ('İşlem No', str(a.get('islem_no') or a.get('no') or '-')),
        ('Atış Tutarı', money(a.get('miktar', 0))),
        ('Komisyon', f"%{a.get('oran', 0):g}"),
        ('Kesinti', money(kesinti)),
        ('Eklenen Hakediş', money(eklenen)),
        ('Güncel Çekilebilir Kasa', money(guncel_kasa)),
    ]
    y = 385
    for label, value in rows:
        d.text((105, y), label, font=font(29, True), fill=muted)
        vf = font(31 if len(value) < 28 else 25, True)
        d.text((W-105, y), value, font=vf, fill=white, anchor='ra')
        y += 105
        if y < 1000:
            d.line((105, y-22, W-105, y-22), fill=(45, 37, 73), width=2)
    d.text((W//2, H-85), 'MATADOR SAHA', font=font(30, True), fill=purple, anchor='mm')
    out = io.BytesIO()
    im.save(out, format='PNG', optimize=True)
    out.seek(0)
    return out



def _atis_karar_metni(a: dict, onay: bool, kesinti: float,
                      eklenen: float, guncel_kasa: float) -> str:
    """Kritik atış kararı; eski data.json metin şablonlarından bağımsızdır."""
    no = esc(a.get("islem_no") or a.get("no") or "-")
    tutar = money(a.get("miktar", 0))
    if onay:
        oran = float(a.get("oran") or 0)
        oran_txt = str(int(oran)) if oran.is_integer() else str(oran).replace(".", ",")
        return (
            "✅ <b>MATADOR | ATIŞ ONAYLANDI</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 <b>İşlem No:</b> <code>{no}</code>\n"
            f"💵 <b>Atış Tutarı:</b> {tutar}\n"
            f"📉 <b>Komisyon Oranı:</b> %{oran_txt}\n"
            f"💸 <b>Komisyon Kesintisi:</b> {money(kesinti)}\n"
            f"🟢 <b>Hesabınıza Eklenen:</b> {money(eklenen)}\n"
            f"💼 <b>Güncel Çekilebilir Hakediş:</b> {money(guncel_kasa)}\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "<b>MATADOR SAHA</b>"
        )
    return (
        "❌ <b>MATADOR | ATIŞ REDDEDİLDİ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 <b>İşlem No:</b> <code>{no}</code>\n"
        f"👤 <b>Alıcı:</b> {esc(a.get('ad') or '—')}\n"
        f"💵 <b>Atış Tutarı:</b> {tutar}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>MATADOR SAHA</b>"
    )


def saha_durum_txt() -> str:
    return "Aktif" if DATA["saha"]["aktif"] else "Stop"


def iban_txt() -> str:
    s = DATA["saha"]
    if not s.get("iban"):
        return "—"
    return f"{s.get('ad_soyad') or ''} — {s['iban']} ({s.get('banka') or '—'})".strip()


def hakedis(uid: str) -> float:
    kazanc = sum(a["miktar"] * (a.get("oran") or 0) / 100.0
                 for a in DATA["atislar"] if a["uid"] == uid and a["durum"] == "onay")
    odenen = sum(c["miktar"] for c in DATA["cekimler"] if c["uid"] == uid and c["durum"] == "odendi")
    return round(kazanc - odenen, 2)


def ciro(uid: str) -> float:
    return round(sum(a["miktar"] for a in DATA["atislar"] if a["uid"] == uid and a["durum"] == "onay"), 2)


def aktif_mi(uid) -> bool:
    u = DATA["users"].get(str(uid))
    return bool(u and u.get("approved") and not u.get("banned"))


def hedef_kullanicilar():
    return [
        uid for uid, r in DATA.get("users", {}).items()
        if not r.get("banned") and (r.get("approved") or is_admin(uid))
    ]


def _find_user(target_raw: str):
    q = (target_raw or "").strip()
    if not q:
        return None
    if q.lstrip("-").isdigit() and q in DATA["users"]:
        return q, DATA["users"][q]
    uname = q.lstrip("@").lower()
    for uid, r in DATA["users"].items():
        if (r.get("username") or "").lower() == uname:
            return uid, r
    for uid, r in DATA["users"].items():
        if (r.get("name") or "").lower() == q.lower():
            return uid, r
    return None


async def notify(ctx, chat_id, text, kb=None):
    try:
        await ctx.bot.send_message(int(chat_id), text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception:
        pass


async def notify_admins(ctx, text, kb=None):
    for a in ADMIN_IDS:
        await notify(ctx, a, text, kb)


async def notify_users(ctx, text, kb=None, exclude_uids=None):
    ex = {str(x) for x in (exclude_uids or ())}
    for uid in hedef_kullanicilar():
        if uid not in ex:
            await notify(ctx, uid, text, kb)


async def announce(ctx, text):
    if ANNOUNCE_CHAT_ID:
        await notify(ctx, ANNOUNCE_CHAT_ID, text)


def _iban_kaldir_mesaji(sebep: str = "") -> str:
    sebep_str = (sebep or "").strip()
    satir = f"\n{E('info')} <b>Sebep:</b> {esc(sebep_str)}" if sebep_str else ""
    return (
        f"{E('off')} <b>Matador Saha — IBAN KALDIRILDI (STOP)</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━"
        f"{satir}\n"
        f"{E('cross')} Lütfen yeni IBAN eklenene kadar <b>atış almayınız</b>.\n"
        f"{E('iban')} /iban komutu ile güncel durum kontrolü yapabilirsiniz."
    )

# ------------------------------------------------------------------ KLAVYELER
def user_kb():
    return InlineKeyboardMarkup([
        [btn_emoji("adres", "Çekim Adresim", "u:adres"),
         btn_emoji("cek", "Hakediş Çek", "u:cek")],
        [btn_emoji("rapor", "İşlem Raporlarım", "u:atislar"),
         btn_emoji("rapor", "Çekim Raporları", "u:cekimler")],
    ])


def ana_menu_btn():
    return InlineKeyboardMarkup([[btn_emoji("back", "Ana Menü", "u:menu")]])


def admin_kb():
    return InlineKeyboardMarkup([
        [btn_emoji("iban", "IBAN Ekle", "p:iban_ekle"),
         btn_emoji("trash", "IBAN Kaldır", "p:iban_sil")],
        [btn_emoji("saha_on", "Saha Aç", "p:saha_ac"),
         btn_emoji("saha_off", "Saha Kapat", "p:saha_kapat")],
        [btn_emoji("oran", "Oran Ayarla", "p:oran"),
         btn_emoji("bell", "Duyuru Gönder", "p:duyuru")],
        [btn_emoji("user", "Kullanıcılar", "p:kullanicilar"),
         btn_emoji("paint", "Emoji Ayarları", "p:emojiler")],
        [btn_emoji("text", "Metin Ayarları", "p:metinler"),
         btn_emoji("rapor", "Kasa / Rapor", "p:rapor")],
    ])


def iptal_kb(admin=False):
    return InlineKeyboardMarkup([
        [btn_emoji("cross", "İptal Et", "iptal")],
        [btn_emoji("back", "Panele Dön" if admin else "Ana Menü", "p:panel" if admin else "u:menu")],
    ])


def panel_text():
    s = DATA["saha"]
    return T("panel",
             info=E("info"), saha=E("saha_on") if s["aktif"] else E("saha_off"),
             durum=saha_durum_txt(), oran=E("oran"), deger=s.get("oran"),
             iban=E("iban"), iban_txt=esc(iban_txt()))


async def panel_gonder(q, ctx):
    await q.edit_message_text(panel_text(), parse_mode=ParseMode.HTML, reply_markup=admin_kb())

# ------------------------------------------------------------------ KULLANICI & İZİN
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    uid = str(u.id)
    rec = DATA["users"].get(uid)
    if rec is None:
        rec = {"id": uid, "name": u.full_name, "username": u.username,
               "approved": is_admin(u.id), "banned": False, "adres": None}
        DATA["users"][uid] = rec
        await save(ctx.bot)
    else:
        rec["name"], rec["username"] = u.full_name, u.username
    await save(ctx.bot)

    if rec.get("banned"):
        await update.message.reply_text(T("banli", cross=E("cross")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    if not rec.get("approved") and not is_admin(u.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        kb = InlineKeyboardMarkup([[
            btn_emoji("check", "Onayla", f"ok:{uid}"),
            btn_emoji("cross", "Reddet", f"no:{uid}"),
        ]])
        await notify_admins(
            ctx,
            f"{E('key')} <b>Matador Saha — YENİ ERİŞİM TALEBİ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"{E('user')} <b>Ad:</b> {esc(u.full_name)}\n"
            f"<b>Kullanıcı:</b> @{esc(u.username or '—')}\n"
            f"<b>ID:</b> <code>{uid}</code>",
            kb,
        )
        await save(ctx.bot)
        return

    await update.message.reply_text(
        T("welcome", user=E("user") + " " + esc(u.full_name),
          saha_on=E("saha_on") if DATA["saha"]["aktif"] else E("saha_off"),
          durum=saha_durum_txt(), oran=DATA["saha"]["oran"],
          iban=E("iban"), iban_txt=esc(iban_txt())),
        parse_mode=ParseMode.HTML, reply_markup=user_kb(),
    )


async def cmd_izinver(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not ctx.args:
        await update.message.reply_text(
            f"{E('info')} Kullanım: <code>/izinver ID veya @kullaniciadi</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    target_raw = " ".join(ctx.args).strip()
    found = _find_user(target_raw)
    if found:
        uid, r = found
        r["approved"] = True
        r["banned"] = False
    else:
        if not target_raw.lstrip("-").isdigit():
            await update.message.reply_text(
                f"{E('cross')} Kullanıcı bulunamadı. Kayıtlı ID veya @kullanıcıadı girin.",
                parse_mode=ParseMode.HTML,
            )
            return
        uid = target_raw
        r = {"id": uid, "name": uid, "username": None, "approved": True, "banned": False, "adres": None}
        DATA["users"][uid] = r

    await notify(ctx, uid, T("onaylandi", check=E("check")))
    await update.message.reply_text(
        f"{E('check')} <b>İzin Verildi</b>\n"
        f"{E('user')} <b>Kullanıcı:</b> {esc(r.get('name') or uid)} (<code>{uid}</code>)",
        parse_mode=ParseMode.HTML,
    )
    await save(ctx.bot)


async def cmd_izinkaldir(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not ctx.args:
        await update.message.reply_text(
            f"{E('info')} Kullanım: <code>/izinkaldir ID veya @kullaniciadi</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    target_raw = " ".join(ctx.args).strip()
    found = _find_user(target_raw)
    if not found:
        await update.message.reply_text(
            f"{E('cross')} Kullanıcı bulunamadı.",
            parse_mode=ParseMode.HTML,
        )
        return
    uid, r = found
    r["approved"] = False
    await notify(ctx, uid, T("reddedildi", cross=E("cross")))
    await update.message.reply_text(
        f"{E('cross')} <b>İzin Kaldırıldı</b>\n"
        f"{E('user')} <b>Kullanıcı:</b> {esc(r.get('name') or uid)} (<code>{uid}</code>)",
        parse_mode=ParseMode.HTML,
    )
    await save(ctx.bot)


async def cmd_giris(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(panel_text(), parse_mode=ParseMode.HTML, reply_markup=admin_kb())


async def cmd_iptal(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("state", None)
    kb = admin_kb() if is_admin(update.effective_user.id) else ana_menu_btn()
    await update.message.reply_text(f"{E('cross')} İşlem iptal edildi.", parse_mode=ParseMode.HTML, reply_markup=kb)

# ------------------------------------------------------------------ ATIŞ
def _tutar_parse(raw) -> float:
    s = str(raw).strip().replace(" ", "").replace("₺", "").replace("TL", "").replace("tl", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    v = round(float(s), 2)
    if v <= 0:
        raise ValueError
    return v


async def _kt_kaydet(update: Update, ctx: ContextTypes.DEFAULT_TYPE, ad: str, raw):
    try:
        miktar = _tutar_parse(raw)
    except Exception:
        await update.message.reply_text(f"{E('cross')} Geçerli bir miktar girin (örn: 5000).", parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    u = update.effective_user
    DATA["seq"] += 1
    no = DATA["seq"]
    islem_no = uuid.uuid4().hex[:12]
    oran_deger = DATA["saha"]["oran"]
    rec = {
        "no": no,
        "islem_no": islem_no,
        "uid": str(u.id),
        "ad": ad[:80],
        "miktar": miktar,
        "oran": oran_deger,
        "durum": "beklemede",
        "bekleme_mesaj_id": None,
        "tarih": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
    }
    DATA["atislar"].append(rec)

    bekleme_mesaji = await update.message.reply_text(
        T(
            "kt_alindi",
            wait=E("wait"),
            user=E("user"),
            cash=E("cash"),
            info=E("info"),
            kasa=E("kasa"),
            no=no,
            islem_no=esc(islem_no),
            ad=esc(rec["ad"]),
            miktar=money(miktar),
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=ana_menu_btn(),
    )
    rec["bekleme_mesaj_id"] = bekleme_mesaji.message_id

    kb = InlineKeyboardMarkup([[
        btn_emoji("check", "Onayla", f"aok:{no}"),
        btn_emoji("cross", "Reddet", f"ano:{no}"),
    ]])
    await notify_admins(
        ctx,
        f"{E('kt')} <b>Matador Saha — ATIŞ BİLDİRİMİ (#{no})</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('kasa')} <b>İşlem No:</b> <code>{esc(islem_no)}</code>\n"
        f"{E('user')} {esc(rec['ad'])} (@{esc(u.username or '—')})\n"
        f"{E('cash')} <b>Miktar:</b> {money(miktar)}\n"
        f"{E('oran')} <b>Oran:</b> %{oran_deger}",
        kb,
    )
    await save(ctx.bot)


async def cmd_kt(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not aktif_mi(u.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    if not DATA["saha"]["aktif"] or not DATA["saha"].get("iban"):
        await update.message.reply_text(T("saha_stop", off=E("off"), iban=E("iban")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    args = ctx.args or []
    if args:
        joined = " ".join(args)
        if "|" in joined:
            parts = [x.strip() for x in joined.split("|")]
            if len(parts) >= 2 and parts[0] and parts[1]:
                await _kt_kaydet(update, ctx, parts[0], parts[1])
                return
        elif len(args) >= 2:
            await _kt_kaydet(update, ctx, " ".join(args[:-1]), args[-1])
            return

    ctx.user_data["state"] = "kt_ad"
    await update.message.reply_text(T("kt_ad", kt=E("kt")), parse_mode=ParseMode.HTML, reply_markup=iptal_kb())


async def state_kt_ad(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ad = update.message.text.strip()
    if not ad:
        return
    ctx.user_data["kt_ad"] = ad[:80]
    ctx.user_data["state"] = "kt_tutar"
    await update.message.reply_text(T("kt_tutar", kt=E("kt")), parse_mode=ParseMode.HTML, reply_markup=iptal_kb())


async def state_kt_tutar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ad = ctx.user_data.pop("kt_ad", "")
    ctx.user_data.pop("state", None)
    await _kt_kaydet(update, ctx, ad, update.message.text.strip())

# ------------------------------------------------------------------ BİLGİ
async def cmd_iban(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not aktif_mi(update.effective_user.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    s = DATA["saha"]
    if not s.get("iban"):
        await update.message.reply_text(T("saha_stop", off=E("off"), iban=E("iban")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    await update.message.reply_text(
        f"{E('iban')} <b>GÜNCEL IBAN BİLGİSİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('user')} <b>Ad Soyad:</b> {esc(s.get('ad_soyad') or '—')}\n"
        f"{E('iban')} <b>IBAN:</b> <code>{esc(s.get('iban'))}</code>\n"
        f"{E('kasa')} <b>Banka:</b> {esc(s.get('banka') or '—')}\n"
        f"{E('saha_on') if s['aktif'] else E('saha_off')} <b>Saha:</b> {saha_durum_txt()}",
        parse_mode=ParseMode.HTML,
        reply_markup=ana_menu_btn(),
    )


async def cmd_kasa(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not aktif_mi(u.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    await update.message.reply_text(
        f"{E('kasa')} <b>KASA BİLGİSİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<b>Ciro:</b> {money(ciro(str(u.id)))}\n"
        f"{E('oran')} <b>Oran:</b> %{DATA['saha']['oran']}\n"
        f"{E('cash')} <b>Hakedişiniz:</b> {money(hakedis(str(u.id)))}",
        parse_mode=ParseMode.HTML,
        reply_markup=ana_menu_btn(),
    )


async def cmd_adres(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not aktif_mi(u.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    cur = DATA["users"][str(u.id)].get("adres")
    ctx.user_data["state"] = "adres"
    await update.message.reply_text(
        f"{E('adres')} Çekim (TRX) adresinizi gönderin."
        + (f"\n\n<b>Mevcut:</b> <code>{esc(cur)}</code>" if cur else ""),
        parse_mode=ParseMode.HTML, reply_markup=iptal_kb(),
    )


async def state_adres(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    a = update.message.text.strip().replace(" ", "")
    if not (a.upper().startswith("T") and len(a) == 34):
        await update.message.reply_text(f"{E('cross')} Geçersiz TRX adresi (T ile başlar, 34 karakter).", parse_mode=ParseMode.HTML, reply_markup=iptal_kb())
        return
    ctx.user_data.pop("state", None)
    DATA["users"][str(update.effective_user.id)]["adres"] = a
    await update.message.reply_text(
        f"{E('check')} Çekim adresiniz kaydedildi:\n<code>{esc(a)}</code>", parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
    await save(ctx.bot)

# ------------------------------------------------------------------ ÇEKİM
async def _cekim_baslat(ctx: ContextTypes.DEFAULT_TYPE, uid: str, reply_fn, edit_fn=None):
    rec = DATA["users"].get(str(uid), {})
    if not rec.get("adres"):
        msg_txt = f"{E('cross')} Önce çekim adresinizi kaydedin."
        kb = InlineKeyboardMarkup([
            [btn_emoji("adres", "Adres Kaydet", "u:adres")],
            [btn_emoji("back", "Ana Menü", "u:menu")],
        ])
        if edit_fn:
            await edit_fn(msg_txt, parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await reply_fn(msg_txt, parse_mode=ParseMode.HTML, reply_markup=kb)
        return

    bakiye = hakedis(str(uid))
    if bakiye <= 0:
        msg_txt = f"{E('cross')} Çekilebilir hakedişiniz bulunmamaktadır.\n{E('kasa')} <b>Güncel Kasa:</b> {money(bakiye)}"
        if edit_fn:
            await edit_fn(msg_txt, parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        else:
            await reply_fn(msg_txt, parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    ctx.user_data["state"] = "cekim_miktar"
    prompt_txt = (
        f"{E('cek')} <b>HAKEDİŞ ÇEKİM TALEBİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('kasa')} <b>Çekilebilir Kasa:</b> {money(bakiye)}\n"
        f"{E('adres')} <b>Adres:</b> <code>{esc(rec['adres'])}</code>\n\n"
        f"Lütfen çekmek istediğiniz <b>miktarı</b> giriniz:"
    )
    if edit_fn:
        await edit_fn(prompt_txt, parse_mode=ParseMode.HTML, reply_markup=iptal_kb())
    else:
        await reply_fn(prompt_txt, parse_mode=ParseMode.HTML, reply_markup=iptal_kb())


async def state_cekim_miktar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    uid = str(u.id)
    rec = DATA["users"].get(uid, {})
    bakiye = hakedis(uid)

    try:
        tutar = _tutar_parse(update.message.text.strip())
    except Exception:
        await update.message.reply_text(
            f"{E('cross')} Geçerli bir çekim miktarı giriniz (örn: 1000).",
            parse_mode=ParseMode.HTML,
            reply_markup=iptal_kb(),
        )
        return

    if tutar > bakiye:
        await update.message.reply_text(
            f"{E('cross')} Girdiğiniz tutar kasa bakiyenizi aşıyor.\n"
            f"{E('kasa')} <b>Çekilebilir Kasa:</b> {money(bakiye)}\n\n"
            f"Lütfen kasadaki tutarı aşmayan bir miktar giriniz:",
            parse_mode=ParseMode.HTML,
            reply_markup=iptal_kb(),
        )
        return

    ctx.user_data.pop("state", None)
    idx = len(DATA["cekimler"])
    DATA["cekimler"].append({
        "uid": uid, "miktar": tutar, "adres": rec["adres"], "durum": "beklemede",
        "tarih": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
    })
    await update.message.reply_text(
        T("cekim", check=E("check"), wallet=E("wallet"), cash=E("cash"),
          adres=E("adres"), miktar=money(tutar), adres_no=esc(rec["adres"])),
        parse_mode=ParseMode.HTML,
        reply_markup=ana_menu_btn(),
    )

    kb = InlineKeyboardMarkup([[
        btn_emoji("check", "Ödendi", f"cod:{idx}"),
        btn_emoji("cross", "Reddet", f"cnd:{idx}")]])
    await notify_admins(
        ctx,
        f"{E('cash')} <b>Matador Saha — ÇEKİM TALEBİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('user')} {esc(u.full_name)} (@{esc(u.username or '—')})\n"
        f"{E('cash')} <b>Tutar:</b> {money(tutar)}\n"
        f"{E('kasa')} <b>Mevcut Kasa:</b> {money(bakiye)}\n"
        f"{E('adres')} <code>{esc(rec['adres'])}</code>",
        kb,
    )
    await save(ctx.bot)


async def cmd_kasacek(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not aktif_mi(update.effective_user.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    await _cekim_baslat(ctx, str(update.effective_user.id), update.message.reply_text)

# ------------------------------------------------------------------ RAPOR
async def cmd_atislar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not aktif_mi(update.effective_user.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    uid = str(update.effective_user.id)
    rows = [a for a in DATA["atislar"] if a["uid"] == uid][-20:]
    if not rows:
        await update.message.reply_text(f"{E('info')} Kayıtlı atışınız yok.", parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    out = [f"{E('kt')} #{a['no']} · {money(a['miktar'])} · <b>{a['durum'].upper()}</b>" for a in reversed(rows)]
    await update.message.reply_text("\n".join(out), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())


async def cmd_cekimler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not aktif_mi(update.effective_user.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    uid = str(update.effective_user.id)
    rows = [c for c in DATA["cekimler"] if c["uid"] == uid][-20:]
    if not rows:
        await update.message.reply_text(f"{E('info')} Kayıtlı çekiminiz yok.", parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    out = [f"{E('cash')} {money(c['miktar'])} · <b>{c['durum'].upper()}</b> · {c['tarih'][:16]}"
           for c in reversed(rows)]
    await update.message.reply_text("\n".join(out), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())


def _kullanici_gun_sonu_metni(uid: str, now: datetime.datetime) -> str:
    bas = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    onay = [a for a in DATA["atislar"] if a["uid"] == str(uid) and a["durum"] == "onay" and a["tarih"] >= bas]
    cek = [c for c in DATA["cekimler"] if c["uid"] == str(uid) and c["durum"] == "odendi" and c["tarih"] >= bas]
    u_ciro = sum(a["miktar"] for a in onay)
    u_kazanc = sum(a["miktar"] * a.get("oran", 0) / 100.0 for a in onay)
    u_cek = sum(c["miktar"] for c in cek)
    return (
        f"{E('bell')} <b>Matador Saha — GÜN SONU RAPORUNUZ ({now:%d.%m.%Y %H:%M})</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('check')} <b>Onaylı Atış:</b> {len(onay)} Adet\n"
        f"{E('kasa')} <b>Ciro:</b> {money(u_ciro)}\n"
        f"{E('cash')} <b>Kazanç:</b> {money(u_kazanc)}\n"
        f"{E('cek')} <b>Ödenen Çekim:</b> {money(u_cek)}\n"
        f"{E('cash')} <b>Güncel Hakediş:</b> {money(hakedis(str(uid)))}"
    )


async def cmd_rapor(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not aktif_mi(u.id):
        await update.message.reply_text(T("yetkisiz", lock=E("lock"), bell=E("bell")), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return
    now = datetime.datetime.now(TZ)
    await update.message.reply_text(_kullanici_gun_sonu_metni(str(u.id), now), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())


async def gunluk_rapor(bot):
    now = datetime.datetime.now(TZ)
    bas = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    bit = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    gun = [a for a in DATA["atislar"] if bas <= a["tarih"] < bit]
    onay = [a for a in gun if a["durum"] == "onay"]
    cek = [c for c in DATA["cekimler"] if bas <= c["tarih"] < bit and c["durum"] == "odendi"]
    ciro_t = sum(a["miktar"] for a in onay)
    kazanc = sum(a["miktar"] * a.get("oran", 0) / 100 for a in onay)
    cek_t = sum(c["miktar"] for c in cek)

    ozet = (
        f"{E('bell')} <b>Matador Saha — GÜN SONU HESAP KAPANIŞI ({now:%H:%M})</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{E('rapor')} <b>GÜNLÜK İŞLEM RAPORU</b>\n\n"
        f"{E('cash')} <b>Toplam Ciro:</b> {money(ciro_t)}\n"
        f"{E('cash')} <b>Toplam Kazanç:</b> {money(kazanc)}\n"
        f"{E('check')} <b>Toplam Onaylanan Atış:</b> {len(onay)} Adet\n"
        f"{E('cash')} <b>Toplam Ödenen Çekim:</b> {money(cek_t)} - {len(cek)} İşlem"
    )
    detay = [f"Gunluk rapor {now:%d.%m.%Y %H:%M}", "", "--- ATISLAR ---"]
    for a in gun:
        detay.append(f"#{a['no']} | {a['ad']} | {a['miktar']} | %{a.get('oran')} | {a['durum']} | {a['uid']}")
    detay += ["", "--- CEKIMLER ---"]
    for c in cek:
        detay.append(f"{c['miktar']} | {c['adres']} | {c['durum']} | {c['uid']}")

    aid = str(min(ADMIN_IDS)) if ADMIN_IDS else "0"
    fname = f"gunluk_rapor_{aid}_{now:%Y-%m-%d}.txt"
    raw_bytes = "\n".join(detay).encode("utf-8")
    for a in ADMIN_IDS:
        try:
            await bot.send_message(a, ozet, parse_mode=ParseMode.HTML)
            await bot.send_document(
                a, InputFile(io.BytesIO(raw_bytes), filename=fname),
                caption=f"{E('rapor')} Detaylı Günlük İşlem Raporunuz ekte yer almaktadır.",
                parse_mode=ParseMode.HTML)
        except Exception:
            pass

    for uid in hedef_kullanicilar():
        try:
            await bot.send_message(int(uid), _kullanici_gun_sonu_metni(uid, now), parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        except Exception:
            pass


async def gunluk_stop(bot):
    txt = T("saha_stop", off=E("off"), iban=E("iban"))
    hedefler = []
    if ANNOUNCE_CHAT_ID:
        hedefler.append(str(ANNOUNCE_CHAT_ID))
    for uid in hedef_kullanicilar():
        if uid not in hedefler:
            hedefler.append(uid)
    for a in ADMIN_IDS:
        if str(a) not in hedefler:
            hedefler.append(str(a))
    for hedef in hedefler:
        try:
            await bot.send_message(int(hedef), txt, parse_mode=ParseMode.HTML)
        except Exception:
            pass

# ------------------------------------------------------------------ CALLBACK
ADMIN_ONLY = ("p:", "em:", "emb:", "emr:", "embr:", "tx:", "txr:", "usr:", "ban:",
              "unban:", "revoke:", "grant:", "usrpage:", "ok:", "no:", "aok:", "ano:", "cod:", "cnd:")


async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    d = q.data or ""
    uid = q.from_user.id

    if d.startswith(ADMIN_ONLY) and not is_admin(uid):
        await q.answer("Bu buton sadece yönetici içindir.", show_alert=True)
        return
    if d.startswith("u:") and not aktif_mi(uid):
        await q.answer("Bu işlem için erişim izniniz bulunmuyor.", show_alert=True)
        return

    if d == "iptal":
        await q.answer("İptal edildi")
        ctx.user_data.pop("state", None)
        if is_admin(uid):
            await panel_gonder(q, ctx)
        else:
            await q.edit_message_text(f"{E('cross')} İşlem iptal edildi.", parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    # ---- kullanıcı butonları
    if d == "u:menu":
        await q.answer()
        ctx.user_data.pop("state", None)
        await q.edit_message_text(
            T("welcome", user=E("user") + " " + esc(q.from_user.full_name),
              saha_on=E("saha_on") if DATA["saha"]["aktif"] else E("saha_off"),
              durum=saha_durum_txt(), oran=DATA["saha"]["oran"],
              iban=E("iban"), iban_txt=esc(iban_txt())),
            parse_mode=ParseMode.HTML,
            reply_markup=user_kb(),
        )
        return

    if d == "u:adres":
        await q.answer()
        ctx.user_data["state"] = "adres"
        cur = DATA["users"].get(str(uid), {}).get("adres")
        await q.edit_message_text(
            f"{E('adres')} Çekim (TRX) adresinizi gönderin."
            + (f"\n\n<b>Mevcut:</b> <code>{esc(cur)}</code>" if cur else ""),
            parse_mode=ParseMode.HTML, reply_markup=iptal_kb())
        return

    if d == "u:cek":
        await q.answer()
        await _cekim_baslat(ctx, str(uid), q.message.reply_text, edit_fn=q.edit_message_text)
        return

    if d == "u:atislar":
        await q.answer()
        rows = [a for a in DATA["atislar"] if a["uid"] == str(uid)][-20:]
        out = "\n".join(f"{E('kt')} #{a['no']} · {money(a['miktar'])} · <b>{a['durum'].upper()}</b>"
                        for a in reversed(rows)) or f"{E('info')} Kayıt yok."
        await q.edit_message_text(out, parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    if d == "u:cekimler":
        await q.answer()
        rows = [c for c in DATA["cekimler"] if c["uid"] == str(uid)][-20:]
        out = "\n".join(f"{E('cash')} {money(c['miktar'])} · <b>{c['durum'].upper()}</b> · {c['tarih'][:16]}"
                        for c in reversed(rows)) or f"{E('info')} Kayıt yok."
        await q.edit_message_text(out, parse_mode=ParseMode.HTML, reply_markup=ana_menu_btn())
        return

    # ---- erişim onayı
    if d.startswith(("ok:", "no:")):
        t = d.split(":")[1]
        r = DATA["users"].setdefault(t, {"id": t, "name": t, "username": None,
                                         "approved": False, "banned": False, "adres": None})
        onay = d.startswith("ok:")
        r["approved"] = onay
        await save(ctx.bot)
        await q.answer("Onaylandı" if onay else "Reddedildi")
        await notify(ctx, t, T("onaylandi", check=E("check")) if onay else T("reddedildi", cross=E("cross")))
        durum_satiri = (
            f"{E('check')} <b>ERİŞİM TALEBİ ONAYLANDI</b>"
            if onay else
            f"{E('cross')} <b>ERİŞİM TALEBİ REDDEDİLDİ</b>"
        )
        await q.edit_message_text(
            f"{q.message.html_text}\n━━━━━━━━━━━━━━━━━━━━\n{durum_satiri}",
            parse_mode=ParseMode.HTML,
            reply_markup=None,
        )
        await save(ctx.bot)
        return

    # ---- atış kararı
    if d.startswith(("aok:", "ano:")):
        try:
            no = int(d.split(":", 1)[1])
        except (TypeError, ValueError):
            await q.answer("Geçersiz atış kaydı", show_alert=True)
            return
        a = next((x for x in DATA["atislar"] if x["no"] == no), None)
        if not a:
            await q.answer("Atış bulunamadı", show_alert=True)
            return
        if a["durum"] != "beklemede":
            await q.answer("Bu atış zaten işlenmiş", show_alert=True)
            return
        onay = d.startswith("aok:")
        a["durum"] = "onay" if onay else "red"
        await save(ctx.bot)
        await q.answer("Onaylandı" if onay else "Reddedildi")
        oran_val = float(a.get("oran") or 0)
        kesinti_val = round(a["miktar"] * oran_val / 100.0, 2)
        eklenen_val = round(a["miktar"] - kesinti_val, 2)
        guncel_kasa_val = hakedis(a["uid"])
        # Eski data.json şablonlarını atla: daima güncel MATADOR bildirimi gönder.
        txt = _atis_karar_metni(a, onay, kesinti_val, eklenen_val, guncel_kasa_val)
        if onay:
            try:
                kart = _atis_onay_karti(a, kesinti_val, eklenen_val, guncel_kasa_val)
                await ctx.bot.send_photo(
                    chat_id=int(a["uid"]),
                    photo=InputFile(kart, filename="matador_atis_onay.png"),
                    reply_markup=ana_menu_btn(),
                )
            except Exception:
                log.exception("Atış onay görseli gönderilemedi; yeni MATADOR metin bildirimi kullanılacak")
                try:
                    await ctx.bot.send_message(
                        chat_id=int(a["uid"]), text=txt,
                        parse_mode=ParseMode.HTML,
                        reply_markup=ana_menu_btn(),
                        disable_web_page_preview=True,
                    )
                except Exception:
                    log.exception("Atış onay metin bildirimi de gönderilemedi")
        else:
            try:
                await ctx.bot.send_message(
                    chat_id=int(a["uid"]), text=txt,
                    parse_mode=ParseMode.HTML,
                    reply_markup=ana_menu_btn(),
                    disable_web_page_preview=True,
                )
            except Exception:
                log.exception("Atış red bildirimi gönderilemedi")
        durum_satiri = (
            f"{E('check')} <b>ATIŞ ONAYLANDI — #{no}</b>"
            if onay else
            f"{E('cross')} <b>ATIŞ REDDEDİLDİ — #{no}</b>"
        )
        # Kullanıcının bekleme mesajını temizle; karar mesajı tek ve net kalsın.
        bekleme_id = a.get("bekleme_mesaj_id")
        if bekleme_id:
            try:
                await ctx.bot.delete_message(chat_id=int(a["uid"]), message_id=int(bekleme_id))
            except Exception:
                pass
        await q.edit_message_text(
            durum_satiri,
            parse_mode=ParseMode.HTML,
            reply_markup=None,
        )
        await save(ctx.bot)
        return

    # ---- çekim kararı
    if d.startswith(("cod:", "cnd:")):
        try:
            idx = int(d.split(":", 1)[1])
        except (TypeError, ValueError):
            await q.answer("Geçersiz çekim kaydı", show_alert=True)
            return
        c = DATA["cekimler"][idx] if 0 <= idx < len(DATA["cekimler"]) else None
        if not c:
            await q.answer("Kayıt yok", show_alert=True)
            return
        if c["durum"] != "beklemede":
            await q.answer("Bu çekim zaten işlenmiş", show_alert=True)
            return
        odendi = d.startswith("cod:")
        c["durum"] = "odendi" if odendi else "red"
        await save(ctx.bot)
        await q.answer("Ödendi" if odendi else "Reddedildi")
        kalan_kasa = money(hakedis(c["uid"]))
        await notify(
            ctx,
            c["uid"],
            T(
                "cekildi" if odendi else "cekilmedi",
                check=E("check"),
                cross=E("cross"),
                cash=E("cash"),
                adres=E("adres"),
                kasa=E("kasa"),
                miktar=money(c["miktar"]),
                adres_no=esc(c.get("adres") or "—"),
                kasa_tutar=kalan_kasa,
            ),
            kb=ana_menu_btn(),
        )
        durum_satiri = (
            f"{E('check')} <b>ÇEKİM TALEBİ ONAYLANDI (ÖDENDİ)</b>"
            if odendi else
            f"{E('cross')} <b>ÇEKİM TALEBİ REDDEDİLDİ</b>"
        )
        await q.edit_message_text(
            f"{q.message.html_text}\n━━━━━━━━━━━━━━━━━━━━\n{durum_satiri}",
            parse_mode=ParseMode.HTML,
            reply_markup=None,
        )
        await save(ctx.bot)
        return

    # ---- panel
    if d in ("p:panel", "p:geri"):
        await q.answer()
        await panel_gonder(q, ctx)
        return

    if d == "p:iban_ekle":
        await q.answer()
        ctx.user_data["state"] = "iban_ekle"
        await q.edit_message_text(
            f"{E('iban')} Şu formatta gönderin:\n<code>AD SOYAD | TR..IBAN | BANKA</code>",
            parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return

    if d == "p:iban_sil":
        await q.answer()
        ctx.user_data["state"] = "iban_sil_sebep"
        await q.edit_message_text(
            f"{E('trash')} IBAN kaldırma sebebini yazın (veya sebep eklemeden geçmek için <code>-</code> gönderin):",
            parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return

    if d in ("p:saha_ac", "p:saha_kapat"):
        ac = d == "p:saha_ac"
        if ac and not DATA["saha"].get("iban"):
            await q.answer("Önce IBAN ekleyin", show_alert=True)
            return
        DATA["saha"]["aktif"] = ac
        await q.answer("Saha açıldı" if ac else "Saha kapatıldı")
        durum_msg = (
            f"{E('saha_on')} <b>Matador Saha — SAHA DURUMU: AKTİF</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"{E('check')} Atış alınabilir.\n"
            f"{E('iban')} /iban komutu ile güncel IBAN alabilirsiniz."
            if ac else
            T("saha_stop", off=E("off"), iban=E("iban"))
        )
        await announce(ctx, durum_msg)
        await notify_users(ctx, durum_msg)
        await panel_gonder(q, ctx)
        await save(ctx.bot)
        return

    if d == "p:oran":
        await q.answer()
        ctx.user_data["state"] = "oran"
        await q.edit_message_text(f"{E('oran')} Yeni oranı yüzde olarak girin (örn: 40):",
                                  parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return

    if d == "p:duyuru":
        await q.answer()
        ctx.user_data["state"] = "duyuru"
        await q.edit_message_text(f"{E('bell')} Duyuru metnini gönderin:",
                                  parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return

    if d == "p:rapor":
        await q.answer("Gün sonu raporu gönderiliyor")
        await gunluk_rapor(ctx.bot)
        await panel_gonder(q, ctx)
        return

    # ---- kullanıcılar
    if d == "p:kullanicilar":
        await q.answer()
        await _kullanicilar(q, 0)
        return

    if d.startswith("usrpage:"):
        await q.answer()
        await _kullanicilar(q, int(d.split(":")[1]))
        return

    if d.startswith("usr:"):
        await q.answer()
        t = d.split(":")[1]
        r = DATA["users"].get(t)
        if not r:
            await q.edit_message_text(f"{E('info')} Kullanıcı yok.", parse_mode=ParseMode.HTML)
            return
        durum = "BANLI" if r.get("banned") else ("İZİNLİ" if r.get("approved") else "İZİNSİZ")
        kb = InlineKeyboardMarkup([
            [btn_emoji("cross" if r.get("approved") else "check",
                       "İzni Kaldır" if r.get("approved") else "İzin Ver",
                       f"revoke:{t}" if r.get("approved") else f"grant:{t}")],
            [btn_emoji("plus" if r.get("banned") else "lock",
                       "Banı Kaldır" if r.get("banned") else "Banla",
                       f"unban:{t}" if r.get("banned") else f"ban:{t}")],
            [btn_emoji("back", "Listeye Dön", "p:kullanicilar")],
        ])
        await q.edit_message_text(
            f"{E('user')} <b>{esc(r.get('name'))}</b>\n@{esc(r.get('username') or '—')}\n"
            f"ID: <code>{t}</code>\n\nDurum: <b>{durum}</b>\n"
            f"{E('adres')} {esc(r.get('adres') or '—')}\n"
            f"{E('cash')} Hakediş: {money(hakedis(t))}",
            parse_mode=ParseMode.HTML, reply_markup=kb)
        return

    if d.startswith(("grant:", "revoke:", "ban:", "unban:")):
        t = d.split(":")[1]
        r = DATA["users"].get(t)
        if not r:
            await q.answer("Kullanıcı yok", show_alert=True)
            return
        tur = d.split(":")[0]
        if tur == "grant":
            r["approved"], r["banned"] = True, False
            await notify(ctx, t, T("onaylandi", check=E("check")))
        elif tur == "revoke":
            r["approved"] = False
            await notify(ctx, t, T("reddedildi", cross=E("cross")))
        elif tur == "ban":
            r["banned"] = True
            await notify(ctx, t, T("banli", cross=E("cross")))
        else:
            r["banned"] = False
            await notify(ctx, t, T("onaylandi", check=E("check")))
        await q.answer("Tamam")
        await save(ctx.bot)
        await _kullanicilar(q, 0)
        return

    # ---- emoji paneli
    if d == "p:emojiler":
        await q.answer()
        await _emojiler(q)
        return

    if d.startswith("em:"):
        key = d.split(":")[1]
        await q.answer()
        e = DATA["emojis"].get(key) or {}
        ctx.user_data["state"] = f"emoji:{key}"
        await q.edit_message_text(
            f"{E(key)} <b>{EMOJI_META.get(key, key)}</b> emojisi ayarlanıyor.\n\n"
            f"Tür: <b>{'premium' if e.get('id') else 'normal'}</b>\n"
            f"Buton karşılığı: <code>{esc(e.get('btn') or e.get('c'))}</code>\n\n"
            "Normal emoji için emojiyi, premium için premium emojiyi tek başına gönder.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [btn_emoji("text", "Buton Karakteri", f"emb:{key}")],
                [btn_emoji("reset", "Varsayılana Dön", f"emr:{key}")],
                [btn_emoji("back", "Panele Dön", "p:emojiler")],
                [btn_emoji("cross", "İptal Et", "iptal"), btn_emoji("back", "Ana Panel", "p:panel")]]))
        return

    if d.startswith("emb:"):
        key = d.split(":")[1]
        await q.answer()
        ctx.user_data["state"] = f"buton:{key}"
        await q.edit_message_text(
            f"{E('text')} <b>{EMOJI_META.get(key, key)}</b> için buton karakteri.\n\n"
            "Butonda görünecek karakteri gönder (en fazla 4 karakter).",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [btn_emoji("reset", "Butonu Sıfırla", f"embr:{key}")],
                [btn_emoji("back", "Geri", f"em:{key}")],
                [btn_emoji("cross", "İptal Et", "iptal"), btn_emoji("back", "Ana Panel", "p:panel")]]))
        return

    if d.startswith("embr:"):
        key = d.split(":")[1]
        (DATA["emojis"].get(key) or {}).pop("btn", None)
        await q.answer("Sıfırlandı")
        await save(ctx.bot)
        await _emojiler(q)
        return

    if d.startswith("emr:"):
        key = d.split(":")[1]
        DATA["emojis"][key] = json.loads(json.dumps(DEFAULT["emojis"][key]))
        await q.answer("Sıfırlandı")
        await save(ctx.bot)
        await _emojiler(q)
        return

    # ---- metin paneli
    if d == "p:metinler":
        await q.answer()
        await _metinler(q)
        return

    if d.startswith("tx:"):
        key = d.split(":")[1]
        await q.answer()
        ctx.user_data["state"] = f"metin:{key}"
        await q.edit_message_text(
            f"{E('text')} <b>{TEXT_META.get(key, key)}</b> metni ayarlanıyor.\n\n"
            f"Mevcut:\n<pre>{esc(DATA['texts'].get(key))}</pre>\n\nYeni metni gönder.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [btn_emoji("reset", "Varsayılana Dön", f"txr:{key}")],
                [btn_emoji("back", "Panele Dön", "p:metinler")],
                [btn_emoji("cross", "İptal Et", "iptal"), btn_emoji("back", "Ana Panel", "p:panel")]]))
        return

    if d.startswith("txr:"):
        key = d.split(":")[1]
        DATA["texts"][key] = DEFAULT["texts"][key]
        await q.answer("Sıfırlandı")
        await save(ctx.bot)
        await _metinler(q)
        return


async def _kullanicilar(q, page):
    items = list(DATA["users"].values())
    per = 8
    rows = []
    for r in items[page * per:(page + 1) * per]:
        mark_key = "lock" if r.get("banned") else ("check" if r.get("approved") else "wait")
        rows.append([btn_emoji(mark_key, r.get("name") or r["id"], f"usr:{r['id']}")])
    nav = []
    if page > 0:
        nav.append(btn_emoji("back", "◀", f"usrpage:{page - 1}"))
    if (page + 1) * per < len(items):
        nav.append(InlineKeyboardButton("▶", callback_data=f"usrpage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([btn_emoji("back", "Panele Dön", "p:panel")])
    await q.edit_message_text(f"{E('user')} <b>Kullanıcılar ({len(items)})</b>",
                              parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))


async def _emojiler(q):
    rows, line = [], []
    for key, label in EMOJI_META.items():
        mark = " ✦" if (DATA["emojis"].get(key) or {}).get("id") else ""
        line.append(btn_emoji(key, f"{label}{mark}", f"em:{key}"))
        if len(line) == 2:
            rows.append(line)
            line = []
    if line:
        rows.append(line)
    rows.append([btn_emoji("back", "Panele Dön", "p:panel")])
    await q.edit_message_text(
        f"{E('paint')} <b>EMOJİ AYARLARI</b>\n\nDeğiştirmek istediğin emojiye dokun.\n✦ = premium.",
        parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))


async def _metinler(q):
    rows = [[InlineKeyboardButton(label, callback_data=f"tx:{key}")] for key, label in TEXT_META.items()]
    rows.append([btn_emoji("back", "Panele Dön", "p:panel")])
    await q.edit_message_text(f"{E('text')} <b>METİN AYARLARI</b>",
                              parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))

# ------------------------------------------------------------------ DURUM MAKİNESİ
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    state = ctx.user_data.get("state")
    if not state:
        return
    txt = (update.message.text or "").strip()
    if not txt:
        return

    if state == "kt_ad":
        await state_kt_ad(update, ctx)
    elif state == "kt_tutar":
        await state_kt_tutar(update, ctx)
    elif state == "cekim_miktar":
        await state_cekim_miktar(update, ctx)
    elif state == "adres":
        await state_adres(update, ctx)
    elif state == "iban_ekle":
        await state_iban_ekle(update, ctx, txt)
    elif state == "iban_sil_sebep":
        await state_iban_sil_sebep(update, ctx, txt)
    elif state == "oran":
        await state_oran(update, ctx, txt)
    elif state == "duyuru":
        await state_duyuru(update, ctx, txt)
    elif state.startswith("emoji:"):
        await state_emoji(update, ctx, state.split(":", 1)[1])
    elif state.startswith("buton:"):
        await state_buton(update, ctx, state.split(":", 1)[1])
    elif state.startswith("metin:"):
        await state_metin(update, ctx, state.split(":", 1)[1])


async def state_iban_ekle(update, ctx, txt):
    parts = [p.strip() for p in txt.split("|")]
    if len(parts) < 3 or not parts[1].upper().startswith("TR"):
        await update.message.reply_text(f"{E('cross')} Format: <code>AD SOYAD | TR..IBAN | BANKA</code>",
                                        parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return
    ad, iban, banka = parts[0][:60], parts[1].replace(" ", "").upper(), parts[2][:40]
    DATA["saha"].update({"ad_soyad": ad, "iban": iban, "banka": banka, "aktif": True})
    ctx.user_data.pop("state", None)
    metin = T("iban_ok", iban=E("iban"), user=E("user"), ad=esc(ad), no=esc(iban),
              banka=esc(banka), kasa=E("kasa"), check=E("check"))
    await update.message.reply_text(metin, parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await announce(ctx, metin)
    await notify_users(ctx, metin)
    await save(ctx.bot)


async def state_iban_sil_sebep(update, ctx, txt):
    sebep = "" if txt in ("-", "yok", "sebep yok") else txt[:200]
    DATA["saha"].update({"iban": None, "ad_soyad": None, "banka": None, "aktif": False})
    ctx.user_data.pop("state", None)
    bildirim = _iban_kaldir_mesaji(sebep)
    await update.message.reply_text(bildirim, parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await announce(ctx, bildirim)
    await notify_users(ctx, bildirim)
    await save(ctx.bot)


async def state_oran(update, ctx, txt):
    try:
        v = int(txt.replace("%", "").strip())
        assert 0 <= v <= 100
    except Exception:
        await update.message.reply_text(f"{E('cross')} 0-100 arası bir sayı girin.", parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return
    DATA["saha"]["oran"] = v
    ctx.user_data.pop("state", None)
    await update.message.reply_text(f"{E('check')} Oran %{v} olarak ayarlandı.", parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await save(ctx.bot)


async def state_duyuru(update, ctx, txt):
    ctx.user_data.pop("state", None)
    duyuru_metni = T("duyuru", bell=E("bell"), metin=esc(txt))
    await announce(ctx, duyuru_metni)
    await notify_users(ctx, duyuru_metni)
    await update.message.reply_text(f"{E('check')} Duyuru gönderildi.", parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await save(ctx.bot)


async def state_emoji(update, ctx, key):
    msg = update.message
    prem = None
    for ent in (msg.entities or []):
        if ent.type == MessageEntity.CUSTOM_EMOJI:
            prem = ent.custom_emoji_id
            break
    if prem:
        kayit = {"c": msg.text.strip() or "⭐", "id": prem}
    else:
        ch = msg.text.strip()
        if len(ch) > 4:
            await update.message.reply_text(f"{E('cross')} Tek bir emoji gönder.", parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
            return
        kayit = {"c": ch, "id": None}
    DATA["emojis"][key] = kayit
    ctx.user_data.pop("state", None)
    await update.message.reply_text(f"{E('check')} {EMOJI_META.get(key, key)} emojisi güncellendi.",
                                    parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await save(ctx.bot)


async def state_buton(update, ctx, key):
    ch = (update.message.text or "").strip()
    if not ch:
        return
    if len(ch) > 4:
        await update.message.reply_text(f"{E('cross')} En fazla 4 karakter gönder.", parse_mode=ParseMode.HTML, reply_markup=iptal_kb(admin=True))
        return
    DATA["emojis"].setdefault(key, {"c": "⭐", "id": None})["btn"] = ch
    ctx.user_data.pop("state", None)
    await update.message.reply_text(f"{E('check')} Buton karakteri güncellendi.", parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await save(ctx.bot)


async def state_metin(update, ctx, key):
    DATA["texts"][key] = update.message.text
    ctx.user_data.pop("state", None)
    await update.message.reply_text(f"{E('check')} Metin güncellendi.", parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    await save(ctx.bot)

# ------------------------------------------------------------------ KURULUM
async def post_init(app):
    load_local()
    await restore_from_backup(app.bot)
    me = await app.bot.get_me()
    try:
        import PIL  # noqa: F401
        image_support = True
    except Exception:
        image_support = False
    log.info("MATADOR release=%s | bot=@%s | approval_image=%s",
             BOT_RELEASE, me.username, "enabled" if image_support else "text-fallback")


async def on_error(update, ctx):
    log.exception("hata", exc_info=ctx.error)


def main():
    log.info("MATADOR release=%s başlatılıyor", BOT_RELEASE)
    if not TOKEN:
        raise SystemExit("BOT_TOKEN tanımlı değil")
    if not ADMIN_IDS:
        log.warning("ADMIN_IDS boş — admin yok")
    if not BACKUP_CHAT_ID:
        log.warning("BACKUP_CHAT_ID boş — yedek alınmayacak")

    app = ApplicationBuilder().token(TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("giris", cmd_giris))
    app.add_handler(CommandHandler("izinver", cmd_izinver))
    app.add_handler(CommandHandler("izinkaldir", cmd_izinkaldir))
    app.add_handler(CommandHandler("kt", cmd_kt))
    app.add_handler(CommandHandler("iban", cmd_iban))
    app.add_handler(CommandHandler("kasa", cmd_kasa))
    app.add_handler(CommandHandler("kasacek", cmd_kasacek))
    app.add_handler(CommandHandler("adres", cmd_adres))
    app.add_handler(CommandHandler("atislar", cmd_atislar))
    app.add_handler(CommandHandler("cekimler", cmd_cekimler))
    app.add_handler(CommandHandler("rapor", cmd_rapor))
    app.add_handler(CommandHandler("iptal", cmd_iptal))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    app.job_queue.run_daily(gunluk_rapor, datetime.time(*RAPOR_SAAT, tzinfo=TZ),
                            job_kwargs={"misfire_grace_time": 900})
    app.job_queue.run_daily(gunluk_stop, datetime.time(*STOP_SAAT, tzinfo=TZ),
                            job_kwargs={"misfire_grace_time": 900})

    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
