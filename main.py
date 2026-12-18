#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import random
import shutil
import socket
import sys
import time
import uuid
import zipfile
from pathlib import Path

from telethon import Button, TelegramClient, events
from telethon.errors import (
    AuthKeyUnregisteredError,
    ChatWriteForbiddenError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
    SlowModeWaitError,
)
from telethon.sessions import StringSession
from telethon.tl import types as tl_types

# ------------------------------------------------------------------ paths

BASE = Path(__file__).resolve().parent


def ensure_dir(p: Path):
    try:
        p.mkdir(parents=True, exist_ok=True)
    except FileExistsError:
        if p.is_dir():
            return
        try:
            p.unlink()
        except Exception:
            pass
        p.mkdir(parents=True, exist_ok=True)


DATA_DIR = Path(os.getenv("DATA_DIR") or (BASE / "data"))
ensure_dir(DATA_DIR)
MEDIA_DIR = DATA_DIR / "media"
ensure_dir(MEDIA_DIR)
BACKUP_DIR = DATA_DIR / "backups"
ensure_dir(BACKUP_DIR)

CFG_PATH = DATA_DIR / "config.json"
ACC_PATH = DATA_DIR / "accounts.json"
MSG_PATH = DATA_DIR / "message.json"
LIC_PATH = DATA_DIR / "license.json"
LOG_PATH = DATA_DIR / "app.log"

API_ID = int(os.getenv("API_ID") or 35787838)
API_HASH = os.getenv("API_HASH") or "c97af0783f33486e167bb9954ff6ee8f"
BOT_TOKEN = os.getenv("BOT_TOKEN") or "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8"
OWNER_ID = int(os.getenv("OWNER_ID") or 9195108334)
LICENSE_SECRET = os.getenv("LICENSE_SECRET") or "VBULK-DEFAULT-SECRET-CHANGE-ME"
BIND_MODE = (os.getenv("BIND_MODE") or "soft").lower()
BACKUP_HOURS = float(os.getenv("BACKUP_INTERVAL_HOURS") or 1)
BACKUP_CHAT = int(os.getenv("BACKUP_CHAT_ID") or 0)

MIN_INTERVAL = 5
MAX_INTERVAL = 1440
CODE_LEN = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
log = logging.getLogger("bulk")


# ------------------------------------------------------------------ settings

DEFAULTS = {
    "owner_id": 0,
    "interval_minutes": 10,
    "delay_min": 1.5,
    "delay_max": 3.5,
    "blacklist": [],
    "running": False,
}
CFG = json.loads(json.dumps(DEFAULTS))


def load_cfg():
    if CFG_PATH.exists():
        try:
            CFG.update(json.loads(CFG_PATH.read_text("utf-8")))
        except Exception as e:
            log.warning("config: %s", e)
    CFG["blacklist"] = [int(x) for x in CFG.get("blacklist", [])]
    if OWNER_ID and not CFG.get("owner_id"):
        CFG["owner_id"] = OWNER_ID


def save_cfg():
    tmp = CFG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(CFG, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, CFG_PATH)


load_cfg()


def owner_id() -> int:
    return int(CFG.get("owner_id") or OWNER_ID or 0)


# ------------------------------------------------------------------ license

PREFIX = "VBULK."
PLANS = {"trial": 7, "pro": 30, "pro90": 90, "life": 0}
PLAN_SLOTS = {"trial": 1, "pro": 5, "pro90": 5, "life": 5}


class LicenseError(Exception):
    pass


def _b32(raw: bytes) -> str:
    return base64.b32encode(raw).decode().rstrip("=")


def _unb32(txt: str) -> bytes:
    return base64.b32decode(txt + "=" * (-len(txt) % 8))


def _sign(raw: bytes) -> bytes:
    return hmac.new(LICENSE_SECRET.encode(), raw, hashlib.sha256).digest()[:10]


def make_key(plan="pro", days=None, slots=None) -> str:
    plan = plan.lower()
    if plan not in PLANS:
        raise LicenseError("bilinmeyen plan: " + plan)
    exp = 0
    if plan != "life":
        days = days or PLANS[plan]
        exp = int(time.time()) + int(days) * 86400
    payload = {"p": plan, "e": exp, "s": slots or PLAN_SLOTS[plan], "n": uuid.uuid4().hex[:6]}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return PREFIX + _b32(raw) + "." + _b32(_sign(raw))


def verify_key(key: str) -> dict:
    key = (key or "").strip().replace(" ", "").upper()
    if not key.startswith(PREFIX):
        raise LicenseError("biçim hatalı")
    parts = key.split(".")
    if len(parts) != 3:
        raise LicenseError("biçim hatalı")
    try:
        raw = _unb32(parts[1])
        sig = _unb32(parts[2])
    except Exception:
        raise LicenseError("okunamadı")
    if not hmac.compare_digest(sig, _sign(raw)):
        raise LicenseError("geçersiz anahtar")
    data = json.loads(raw)
    if data.get("e") and time.time() > int(data["e"]):
        raise LicenseError("süresi dolmuş")
    if data.get("p") not in PLANS:
        raise LicenseError("bilinmeyen plan")
    return data


def fingerprint() -> str:
    return hashlib.sha256("{}|{}".format(socket.gethostname(), DATA_DIR.as_posix()).encode()).hexdigest()[:16]


def activate(key: str) -> dict:
    data = verify_key(key)
    rec = {
        "key": key.strip().upper(),
        "fp": fingerprint(),
        "plan": data["p"],
        "exp": data["e"],
        "slots": int(data["s"]),
        "activated_at": int(time.time()),
    }
    LIC_PATH.write_text(json.dumps(rec, indent=2), "utf-8")
    return rec


def license_now():
    if not LIC_PATH.exists():
        return None
    try:
        rec = json.loads(LIC_PATH.read_text("utf-8"))
        verify_key(rec["key"])
    except Exception:
        return None
    if BIND_MODE == "strict" and rec.get("fp") != fingerprint():
        return None
    return rec


def license_line(rec: dict) -> str:
    exp = rec.get("exp") or 0
    kalan = "ömür boyu" if not exp else "{} gün".format(max(0, (int(exp) - int(time.time())) // 86400))
    return "Plan: {} | Slot: {} | Kalan: {}".format(rec.get("plan"), rec.get("slots"), kalan)


def cli_genkey():
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--plan", default="pro")
    p.add_argument("--days", type=int)
    p.add_argument("--slots", type=int)
    p.add_argument("--count", type=int, default=1)
    a = p.parse_args()
    for _ in range(a.count):
        print(make_key(a.plan, a.days, a.slots))


# ------------------------------------------------------------------ entities

ALLOWED = {
    "MessageEntityBold",
    "MessageEntityItalic",
    "MessageEntityUnderline",
    "MessageEntityStrike",
    "MessageEntityCode",
    "MessageEntityPre",
    "MessageEntityBlockquote",
    "MessageEntitySpoiler",
    "MessageEntityTextUrl",
    "MessageEntityUrl",
    "MessageEntityMention",
    "MessageEntityMentionName",
    "MessageEntityHashtag",
    "MessageEntityCashtag",
    "MessageEntityBotCommand",
    "MessageEntityEmail",
    "MessageEntityPhone",
    "MessageEntityCustomEmoji",
}


def ents_to_dicts(ents) -> list:
    out = []
    for e in ents or []:
        name = type(e).__name__
        if name not in ALLOWED:
            continue
        d = {"_": name}
        for k, v in e.__dict__.items():
            d[k] = v
        if name in ("MessageEntityTextUrl", "MessageEntityUrl"):
            d.setdefault("url", "")
        out.append(d)
    return out


def dicts_to_ents(dicts) -> list:
    out = []
    for d in dicts or []:
        cls = getattr(tl_types, d.get("_", ""), None)
        if cls is None:
            continue
        try:
            out.append(cls(**{k: v for k, v in d.items() if k != "_"}))
        except Exception:
            continue
    return out


def count_premium(dicts) -> int:
    return sum(1 for d in dicts or [] if d.get("_") == "MessageEntityCustomEmoji")


# ------------------------------------------------------------------ store

class Account:
    def __init__(self, name, phone, session, enabled=True):
        self.name = name
        self.phone = phone
        self.session = session
        self.enabled = enabled
        self.sent = 0
        self.failed = 0
        self.last_run = 0.0
        self.client = None
        self.task = None

    def as_dict(self):
        return {
            "name": self.name,
            "phone": self.phone,
            "session": self.session,
            "enabled": self.enabled,
            "sent": self.sent,
            "failed": self.failed,
        }


ACCOUNTS = []


def load_accounts():
    if not ACC_PATH.exists():
        return
    try:
        rows = json.loads(ACC_PATH.read_text("utf-8"))
    except Exception as e:
        log.warning("hesaplar: %s", e)
        return
    for row in rows:
        try:
            a = Account(row["name"], row["phone"], row["session"], row.get("enabled", True))
            a.sent = int(row.get("sent", 0))
            a.failed = int(row.get("failed", 0))
            ACCOUNTS.append(a)
        except Exception:
            continue


def save_accounts():
    tmp = ACC_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps([a.as_dict() for a in ACCOUNTS], ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, ACC_PATH)


def get_message() -> dict:
    if not MSG_PATH.exists():
        return {"text": "", "entities": [], "media": None}
    try:
        return json.loads(MSG_PATH.read_text("utf-8"))
    except Exception:
        return {"text": "", "entities": [], "media": None}


def set_message(text, ents, media=None):
    old = get_message().get("media")
    if old and old != media:
        try:
            Path(old).unlink()
        except Exception:
            pass
    MSG_PATH.write_text(
        json.dumps({"text": text, "entities": ents, "media": media}, ensure_ascii=False), "utf-8"
    )


def has_message() -> bool:
    m = get_message()
    return bool(m.get("text") or m.get("media"))


RUNNING = False
STATE = {}
BOT = None


# ------------------------------------------------------------------ engine

def payload():
    m = get_message()
    return m.get("text") or "", dicts_to_ents(m.get("entities")), m.get("media")


async def deliver(client, entity, text, ents, media):
    if media:
        await client.send_file(entity, media, caption=text, formatting_entities=ents)
    else:
        await client.send_message(entity, text, formatting_entities=ents, link_preview=True)


async def run_cycle(acc):
    text, ents, media = payload()
    if not text and not media:
        return 0, 0
    blacklist = set(CFG.get("blacklist", []))
    dmin = float(CFG.get("delay_min", 1.5))
    dmax = max(dmin, float(CFG.get("delay_max", 3.5)))
    sent = failed = 0

    async for dialog in acc.client.iter_dialogs():
        if not dialog.is_group:
            continue
        if dialog.id in blacklist or getattr(dialog.entity, "id", None) in blacklist:
            continue
        for attempt in range(2):
            try:
                await deliver(acc.client, dialog.entity, text, ents, media)
                sent += 1
                break
            except FloodWaitError as e:
                log.warning("%s flood %ss", acc.name, e.seconds)
                await asyncio.sleep(e.seconds + 2)
            except (ChatWriteForbiddenError, SlowModeWaitError):
                failed += 1
                break
            except Exception as e:
                if attempt:
                    failed += 1
                    log.info("hata %s: %s", acc.name, e)
                else:
                    await asyncio.sleep(2)
        await asyncio.sleep(random.uniform(dmin, dmax))

    acc.sent += sent
    acc.failed += failed
    save_accounts()
    await notify("**{}** tur bitti. ✅ {} | ❌ {}".format(acc.name, sent, failed))
    return sent, failed


async def worker(acc):
    while True:
        try:
            if not RUNNING or not acc.enabled:
                await asyncio.sleep(5)
                continue
            interval = max(MIN_INTERVAL, int(CFG.get("interval_minutes", 10))) * 60
            wait = acc.last_run + interval - time.time()
            if wait > 0:
                await asyncio.sleep(min(wait, 30))
                continue
            acc.last_run = time.time()
            await run_cycle(acc)
        except asyncio.CancelledError:
            raise
        except AuthKeyUnregisteredError:
            acc.enabled = False
            save_accounts()
            await notify("**{}** oturumu düştü, pasife alındı.".format(acc.name))
        except Exception as e:
            log.exception("worker: %s", e)
            await asyncio.sleep(10)


def start_account(acc):
    if acc.task:
        acc.task.cancel()
    acc.task = asyncio.create_task(worker(acc))


def stop_account(acc):
    if acc.task:
        acc.task.cancel()
        acc.task = None


async def connect_account(acc) -> bool:
    try:
        acc.client = TelegramClient(StringSession(acc.session), API_ID, API_HASH)
        await acc.client.connect()
        if not await acc.client.is_user_authorized():
            acc.enabled = False
            return False
        start_account(acc)
        return True
    except AuthKeyUnregisteredError:
        acc.enabled = False
        return False
    except Exception as e:
        log.warning("bağlanamadı %s: %s", acc.name, e)
        return False


async def notify(msg):
    if not owner_id():
        return
    try:
        await BOT.send_message(owner_id(), msg)
    except Exception:
        pass


# ------------------------------------------------------------------ backup

def backup_target() -> int:
    return BACKUP_CHAT or owner_id()


def make_backup() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / "backup-{}.zip".format(stamp)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in (CFG_PATH, ACC_PATH, MSG_PATH, LIC_PATH):
            if f.exists():
                z.write(f, f.name)
        for f in MEDIA_DIR.glob("*"):
            if f.is_file():
                z.write(f, "media/" + f.name)
    keep = sorted(BACKUP_DIR.glob("backup-*.zip"))[:-10]
    for old in keep:
        try:
            old.unlink()
        except Exception:
            pass
    return path


async def send_backup(reason="otomatik"):
    if not backup_target():
        return
    try:
        path = make_backup()
        await BOT.send_file(
            backup_target(),
            str(path),
            caption="Yedek ({}) — {}. Geri yüklemek için bu dosyaya `/geri_yukle` yaz.".format(
                reason, time.strftime("%d.%m.%Y %H:%M")
            ),
        )
    except Exception as e:
        log.warning("yedek: %s", e)


async def backup_loop():
    while True:
        await asyncio.sleep(max(1, BACKUP_HOURS) * 3600)
        if license_now():
            await send_backup()


async def restore_zip(zip_path: Path):
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if name.startswith("/") or ".." in name:
                continue
            z.extract(name, DATA_DIR)


async def reload_all():
    for a in ACCOUNTS:
        stop_account(a)
        if a.client:
            try:
                await a.client.disconnect()
            except Exception:
                pass
    ACCOUNTS.clear()
    CFG.clear()
    CFG.update(json.loads(json.dumps(DEFAULTS)))
    load_cfg()
    load_accounts()
    for a in ACCOUNTS:
        if a.enabled:
            await connect_account(a)


# ------------------------------------------------------------------ ui

def panel_text() -> str:
    lic = license_now() or {"plan": "-", "slots": 5}
    m = get_message()
    preview = (m.get("text") or "").replace("\n", " ")[:70] or ("[medya]" if m.get("media") else "—")
    return (
        "**Panel**\n\nDurum: {}\nSüre: {} dk\nHesap: {}/{}\nKara liste: {}\n"
        "Mesaj: {}\nPremium emoji: {}\nLisans: {}"
    ).format(
        "🟢 çalışıyor" if RUNNING else "🔴 durdu",
        CFG.get("interval_minutes"),
        len(ACCOUNTS),
        lic.get("slots", 5),
        len(CFG.get("blacklist", [])),
        preview,
        count_premium(m.get("entities")),
        lic.get("plan", "-"),
    )


def panel_buttons():
    return [
        [Button.inline("Hesap Ekle", b"a:add"), Button.inline("Hesaplar", b"a:list")],
        [Button.inline("Mesaj Ayarla", b"m:set"), Button.inline("Önizle", b"m:prev")],
        [Button.inline("Süre", b"s:int"), Button.inline("Gecikme", b"s:delay")],
        [Button.inline("Kara Liste", b"b:list")],
        [Button.inline("Durdur" if RUNNING else "Başlat", b"x:toggle")],
        [Button.inline("Yedek Al", b"y:now"), Button.inline("Log", b"i:log")],
    ]


async def show_panel(event, edit=False):
    if edit:
        await event.edit(panel_text(), buttons=panel_buttons())
    else:
        await event.respond(panel_text(), buttons=panel_buttons())


def keypad():
    return [
        [Button.inline("1", b"k:1"), Button.inline("2", b"k:2"), Button.inline("3", b"k:3")],
        [Button.inline("4", b"k:4"), Button.inline("5", b"k:5"), Button.inline("6", b"k:6")],
        [Button.inline("7", b"k:7"), Button.inline("8", b"k:8"), Button.inline("9", b"k:9")],
        [Button.inline("⌫", b"k:back"), Button.inline("0", b"k:0"), Button.inline("✅", b"k:ok")],
        [Button.inline("İptal", b"k:cancel")],
    ]


def code_prompt(digits):
    parts = list(digits) + ["_"] * (CODE_LEN - len(digits))
    return "Kodu tuşla ({}/{}):\n\n**{}**".format(len(digits), CODE_LEN, " ".join(parts))


# ------------------------------------------------------------------ helpers

async def guard(event) -> bool:
    if not owner_id():
        CFG["owner_id"] = event.sender_id
        save_cfg()
        await event.respond("Sahip olarak kaydedildin.")
        return True
    return event.sender_id == owner_id()


async def need_license(event) -> bool:
    lic = license_now()
    if lic:
        return True
    STATE[event.sender_id] = ("license", {})
    await event.respond("Lisans anahtarı gerekli. Anahtarı gönder:")
    return False


async def capture(msg) -> bool:
    text = msg.text or ""
    ents = ents_to_dicts(msg.entities)
    media = None
    if msg.media:
        ext = (getattr(msg.file, "ext", None) if msg.file else None) or ".bin"
        path = MEDIA_DIR / "msg_{}{}".format(int(time.time()), ext)
        got = await msg.download_media(file=str(path))
        if got:
            media = str(path)
    if not text and not media:
        return False
    set_message(text, ents, media)
    return True


async def submit_code(event, uid, data, code, via_cb):
    client = data["client"]

    async def say(text, buttons=None):
        if via_cb:
            await event.edit(text, buttons=buttons)
        else:
            await event.respond(text, buttons=buttons)

    try:
        await client.sign_in(phone=data["phone"], code=code, phone_code_hash=data["hash"])
    except SessionPasswordNeededError:
        STATE[uid] = ("password", data)
        await say("Hesapta 2FA açık. Şifreyi yaz:")
    except PhoneCodeInvalidError:
        data["digits"] = ""
        await say("Kod yanlış. Tekrar gir:\n\n" + code_prompt(""), keypad())
    except PhoneCodeExpiredError:
        STATE.pop(uid, None)
        await client.disconnect()
        await say("Kodun süresi doldu, tekrar ekle.")
    else:
        await finalize(event, data)


async def finalize(event, data):
    uid = event.sender_id
    client = data["client"]
    me = await client.get_me()
    name = me.first_name or me.username or "hesap"
    acc = Account(name, data["phone"], client.session.save())
    acc.client = client
    ACCOUNTS.append(acc)
    save_accounts()
    start_account(acc)
    STATE.pop(uid, None)
    await event.respond(
        "✅ **{}** eklendi. Hesap {}/{}.\nPremium: {}".format(
            name, len(ACCOUNTS), (license_now() or {}).get("slots", 5),
            "var" if me.premium else "yok — premium emoji statik görünebilir",
        )
    )
    await notify("Yeni hesap: " + name)
    await show_panel(event)


# ------------------------------------------------------------------ handlers

def register(bot):
    @bot.on(events.NewMessage(pattern=r"^/start$"))
    async def start(event):
        if not await guard(event):
            return
        if not await need_license(event):
            return
        await show_panel(event)

    @bot.on(events.NewMessage(pattern=r"^/lisanskontrol$"))
    async def lic_check(event):
        if not await guard(event):
            return
        lic = license_now()
        await event.respond(license_line(lic) if lic else "Lisans yok.")

    @bot.on(events.NewMessage(pattern=r"^/yedek$"))
    async def backup_now(event):
        if not await guard(event):
            return
        await send_backup("manuel")
        await event.respond("Yedek gönderildi.")

    @bot.on(events.NewMessage(pattern=r"^/geri_yukle$"))
    async def restore(event):
        if not await guard(event):
            return
        replied = await event.get_reply_message()
        if not replied or not replied.document:
            await event.respond("Yedek zip dosyasına reply atarak yaz.")
            return
        if not (replied.file and (replied.file.name or "").endswith(".zip")):
            await event.respond("Bu bir zip değil.")
            return
        tmp = DATA_DIR / "restore.zip"
        await replied.download_media(file=str(tmp))
        try:
            await restore_zip(tmp)
        except Exception as e:
            await event.respond("Geri yüklenemedi: {}".format(e))
            return
        await reload_all()
        await event.respond("Geri yüklendi. {} hesap aktif.".format(len(ACCOUNTS)))

    @bot.on(events.NewMessage(pattern=r"^/log$"))
    async def log_cmd(event):
        if not await guard(event):
            return
        await event.respond(await tail_log())

    @bot.on(events.CallbackQuery())
    async def cb(event):
        global RUNNING
        if event.sender_id != owner_id():
            return
        data = event.data
        uid = event.sender_id

        if data.startswith(b"k:"):
            state, d = STATE.get(uid, (None, {}))
            if state != "code" or "client" not in d:
                await event.answer("Kod adımı yok", alert=True)
                return
            action = data.split(b":", 1)[1].decode()
            if action == "cancel":
                STATE.pop(uid, None)
                try:
                    await d["client"].disconnect()
                except Exception:
                    pass
                await event.answer("İptal")
                await event.edit("İptal edildi.")
                return
            if action == "back":
                d["digits"] = d["digits"][:-1]
            elif action == "ok":
                if len(d["digits"]) < CODE_LEN:
                    await event.answer("Kod eksik", alert=True)
                    return
            elif len(d["digits"]) < CODE_LEN:
                d["digits"] += action
            if len(d["digits"]) >= CODE_LEN:
                await event.answer("Kontrol ediliyor")
                await event.edit(code_prompt(d["digits"]))
                await submit_code(event, uid, d, d["digits"], True)
                return
            await event.answer()
            await event.edit(code_prompt(d["digits"]), buttons=keypad())
            return

        if data == b"home":
            await event.answer()
            await show_panel(event, edit=True)

        elif data == b"x:toggle":
            if not license_now():
                await event.answer("Lisans yok", alert=True)
                return
            if not has_message():
                await event.answer("Önce mesaj ayarla", alert=True)
                return
            RUNNING = not RUNNING
            if RUNNING:
                for a in ACCOUNTS:
                    a.last_run = 0
            await event.answer("Başlatıldı" if RUNNING else "Durduruldu")
            await show_panel(event, edit=True)

        elif data == b"y:now":
            await event.answer("Hazırlanıyor")
            await send_backup("manuel")

        elif data == b"i:log":
            await event.answer()
            await event.respond(await tail_log())

        elif data == b"a:add":
            lic = license_now()
            if not lic:
                await event.answer("Lisans yok", alert=True)
                return
            if len(ACCOUNTS) >= lic.get("slots", 5):
                await event.answer("Slot doldu ({})".format(lic.get("slots")), alert=True)
                return
            STATE[uid] = ("phone", {})
            await event.respond("Telefon numarası (uluslararası, örn +905551112233):")

        elif data == b"a:list":
            if not ACCOUNTS:
                await event.answer("Hesap yok", alert=True)
                return
            rows = []
            for i, a in enumerate(ACCOUNTS):
                rows.append([
                    Button.inline("{} {}".format("✅" if a.enabled else "⏸", a.name), "acc:{}".format(i).encode())
                ])
            await event.respond("Hesabı seç:", buttons=rows)

        elif data == b"m:set":
            STATE[uid] = ("message", {})
            await event.respond(
                "Yayınlanacak mesajı gönder.\nMetin, caption, foto/video, forward, premium emoji — hepsi alınır."
            )

        elif data == b"m:prev":
            if not has_message():
                await event.answer("Mesaj yok", alert=True)
                return
            await event.answer("Gönderiliyor")
            text, ents, media = payload()
            try:
                if media:
                    await BOT.send_file(uid, media, caption=text, formatting_entities=ents)
                else:
                    await BOT.send_message(uid, text, formatting_entities=ents, link_preview=True)
            except Exception as e:
                await event.respond("Önizleme hatası: {}".format(e))

        elif data == b"s:int":
            STATE[uid] = ("interval", {})
            await event.respond("Yeni süre (dakika, min {}):".format(MIN_INTERVAL))

        elif data == b"s:delay":
            STATE[uid] = ("delay", {})
            await event.respond("Grup arası gecikme saniye, örn `2-4`:")

        elif data == b"b:list":
            rows = [[Button.inline("Ekle", b"b:add"), Button.inline("Temizle", b"b:clear")]]
            for i, chat in enumerate(CFG.get("blacklist", [])):
                rows.append([Button.inline("❌ {}".format(chat), "b:del:{}".format(i).encode())])
            await event.respond("Kara liste ({}):".format(len(CFG.get("blacklist", []))), buttons=rows)

        elif data == b"b:add":
            STATE[uid] = ("blacklist", {})
            await event.respond("Grup ID'si / @kullanıcıadı gönder ya da gruptan mesaj forward'la.")

        elif data == b"b:clear":
            CFG["blacklist"] = []
            save_cfg()
            await event.answer("Temizlendi")
            await show_panel(event, edit=True)

        elif data.startswith(b"b:del:"):
            idx = int(data.split(b":")[2])
            if 0 <= idx < len(CFG.get("blacklist", [])):
                CFG["blacklist"].pop(idx)
                save_cfg()
            await event.answer("Silindi")
            await event.edit("Kara liste ({}):".format(len(CFG.get("blacklist", []))))

        elif data.startswith(b"acc:t:"):
            idx = int(data.split(b":")[2])
            if 0 <= idx < len(ACCOUNTS):
                ACCOUNTS[idx].enabled = not ACCOUNTS[idx].enabled
                save_accounts()
            await event.answer("Değişti")

        elif data.startswith(b"acc:d:"):
            idx = int(data.split(b":")[2])
            if 0 <= idx < len(ACCOUNTS):
                a = ACCOUNTS.pop(idx)
                stop_account(a)
                if a.client:
                    try:
                        await a.client.log_out()
                    except Exception:
                        pass
                save_accounts()
            await event.answer("Silindi")
            await show_panel(event, edit=True)

        elif data.startswith(b"acc:"):
            idx = int(data.split(b":")[1])
            if not (0 <= idx < len(ACCOUNTS)):
                return
            a = ACCOUNTS[idx]
            rows = [
                [Button.inline("Pasife al" if a.enabled else "Aktif et", "acc:t:{}".format(idx).encode())],
                [Button.inline("Sil", "acc:d:{}".format(idx).encode())],
                [Button.inline("Panele dön", b"home")],
            ]
            await event.respond(
                "{}\n{}\n✅ {} | ❌ {}".format(a.name, a.phone, a.sent, a.failed), buttons=rows
            )

    @bot.on(events.NewMessage())
    async def router(event):
        if event.sender_id != owner_id():
            return
        state, data = STATE.get(event.sender_id, (None, {}))
        uid = event.sender_id
        text = (event.text or "").strip()

        if state == "license":
            try:
                rec = activate(text)
            except Exception as e:
                await event.respond("Geçersiz: {}".format(e))
                return
            STATE.pop(uid, None)
            await event.respond("Lisans aktif.\n" + license_line(rec))
            await show_panel(event)
            return

        if state is None:
            if text == "/set":
                replied = await event.get_reply_message()
                if not replied:
                    await event.respond("Bir mesaja reply atarak `/set` yaz.")
                    return
                ok = await capture(replied)
                await event.respond("Mesaj alındı." if ok else "Mesajda içerik yok.")
                if ok:
                    await show_panel(event)
            return

        if state == "phone":
            phone = text.replace(" ", "")
            client = TelegramClient(StringSession(), API_ID, API_HASH)
            await client.connect()
            try:
                sent = await client.send_code_request(phone)
            except Exception as e:
                await client.disconnect()
                STATE.pop(uid, None)
                await event.respond("Kod istenemedi: {}".format(e))
                return
            d = {"client": client, "phone": phone, "hash": sent.phone_code_hash, "digits": ""}
            STATE[uid] = ("code", d)
            await event.respond(code_prompt(""), buttons=keypad())

        elif state == "code":
            digits = "".join(ch for ch in text if ch.isdigit())
            if not digits:
                await event.respond("Rakam gir ya da tuş takımını kullan.")
                return
            await submit_code(event, uid, data, digits, False)

        elif state == "password":
            try:
                await data["client"].sign_in(password=text)
            except PasswordHashInvalidError:
                await event.respond("Şifre yanlış, tekrar dene:")
                return
            await finalize(event, data)

        elif state == "message":
            ok = await capture(event.message)
            STATE.pop(uid, None)
            if not ok:
                await event.respond("İçerik bulunamadı, tekrar dene.")
                return
            m = get_message()
            await event.respond(
                "Mesaj kaydedildi. ({} premium emoji{})".format(
                    count_premium(m.get("entities")), ", medya var" if m.get("media") else ""
                )
            )
            await show_panel(event)

        elif state == "interval":
            try:
                val = int(text)
            except ValueError:
                await event.respond("Sayı gir:")
                return
            if not (MIN_INTERVAL <= val <= MAX_INTERVAL):
                await event.respond("{}-{} arası olmalı.".format(MIN_INTERVAL, MAX_INTERVAL))
                return
            CFG["interval_minutes"] = val
            save_cfg()
            STATE.pop(uid, None)
            await event.respond("Süre {} dakika.".format(val))
            await show_panel(event)

        elif state == "delay":
            try:
                lo, hi = [float(x) for x in text.replace(",", "-").split("-")]
            except Exception:
                await event.respond("Örnek: `2-4`")
                return
            if lo <= 0 or hi < lo:
                await event.respond("Geçersiz aralık.")
                return
            CFG["delay_min"] = lo
            CFG["delay_max"] = hi
            save_cfg()
            STATE.pop(uid, None)
            await event.respond("Gecikme {}-{} sn.".format(lo, hi))
            await show_panel(event)

        elif state == "blacklist":
            chat_id = None
            if event.message.forward and getattr(event.message.forward, "chat_id", None):
                chat_id = event.message.forward.chat_id
            elif text.lstrip("-").isdigit():
                chat_id = int(text)
            else:
                try:
                    chat_id = (await event.client.get_entity(text)).id
                except Exception:
                    await event.respond("Bulunamadı. ID gönder ya da forward'la.")
                    return
            if chat_id not in CFG["blacklist"]:
                CFG["blacklist"].append(chat_id)
                save_cfg()
            STATE.pop(uid, None)
            await event.respond("{} eklendi.".format(chat_id))
            await show_panel(event)


async def tail_log(n=40) -> str:
    try:
        lines = LOG_PATH.read_text("utf-8", errors="replace").splitlines()[-n:]
        return "```\n{}\n```".format("\n".join(lines) or "boş")
    except Exception:
        return "Log okunamadı."


# ------------------------------------------------------------------ main

async def main():
    global BOT
    if not API_ID or not API_HASH or not BOT_TOKEN:
        raise SystemExit("API_ID, API_HASH, BOT_TOKEN gerekli.")

    BOT = TelegramClient(StringSession(), API_ID, API_HASH)
    await BOT.start(bot_token=BOT_TOKEN)
    register(BOT)

    load_accounts()
    for acc in ACCOUNTS:
        if acc.enabled:
            await connect_account(acc)
    save_accounts()

    if BACKUP_HOURS > 0:
        asyncio.create_task(backup_loop())

    log.info("hazır | %s hesap | lisans: %s", len(ACCOUNTS), "var" if license_now() else "yok")
    if owner_id():
        await notify("Bot açıldı. Lisans: " + ("aktif" if license_now() else "YOK"))
    await BOT.run_until_disconnected()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "genkey":
        cli_genkey()
    else:
        asyncio.run(main())
