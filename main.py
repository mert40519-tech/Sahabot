#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Telegram Toplu Mesaj Botu
- Hesap ekleme (tuş takımıyla hane hane kod + 2FA, onay mesajları)
- Premium emoji destekli mesaj yayını
- Kara liste, süre ayarı, başlat/durdur
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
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


DATA_DIR = Path(os.getenv("DATA_DIR") or BASE)
ensure_dir(DATA_DIR)

CONFIG_PATH = DATA_DIR / "config.json"
ACC_PATH = DATA_DIR / "accounts.json"
SESSION_DIR = DATA_DIR / "sessions"
ensure_dir(SESSION_DIR)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("bulk")

DEFAULTS = {
    "api_id": 0,
    "api_hash": "",
    "bot_token": "",
    "owner_id": 0,
    "interval_minutes": 10,
    "min_interval": 5,
    "max_accounts": 5,
    "message": {"text": "", "entities": []},
    "blacklist": [],
}

CODE_LEN = 5


# ---------------------------------------------------------------- config

def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text("utf-8")))
        except Exception as e:
            log.warning("config okunamadı: %s", e)
    cfg.setdefault("message", {"text": "", "entities": []})
    cfg["message"].setdefault("entities", [])
    cfg.setdefault("blacklist", [])

    # ortam değişkenleri her zaman kazanır
    if os.getenv("API_ID"):
        cfg["api_id"] = int(os.getenv("API_ID"))
    if os.getenv("API_HASH"):
        cfg["api_hash"] = os.getenv("API_HASH")
    if os.getenv("BOT_TOKEN"):
        cfg["bot_token"] = os.getenv("BOT_TOKEN")
    if os.getenv("OWNER_ID"):
        cfg["owner_id"] = int(os.getenv("OWNER_ID"))
    return cfg


def save_cfg():
    CONFIG_PATH.write_text(json.dumps(CFG, ensure_ascii=False, indent=2), "utf-8")


CFG = load_cfg()


# ---------------------------------------------------------------- accounts

class Account:
    def __init__(self, name, phone, session, enabled=True):
        self.name = name
        self.phone = phone
        self.session = session
        self.enabled = enabled
        self.last_sent = 0.0
        self.client = None
        self.task = None

    def as_dict(self):
        return {
            "name": self.name,
            "phone": self.phone,
            "session": self.session,
            "enabled": self.enabled,
        }


ACCOUNTS = []


def load_accounts():
    if not ACC_PATH.exists():
        return
    try:
        rows = json.loads(ACC_PATH.read_text("utf-8"))
    except Exception as e:
        log.warning("hesaplar okunamadı: %s", e)
        return
    for row in rows:
        ACCOUNTS.append(Account(row["name"], row["phone"], row["session"], row.get("enabled", True)))


def save_accounts():
    ACC_PATH.write_text(
        json.dumps([a.as_dict() for a in ACCOUNTS], ensure_ascii=False, indent=2), "utf-8"
    )


RUNNING = False
STATE = {}
BOT = None


# ---------------------------------------------------------------- entities

def entity_to_dict(e):
    d = {"_": type(e).__name__}
    for k, v in e.__dict__.items():
        d[k] = v
    return d


def dict_to_entity(d):
    cls = getattr(tl_types, d.get("_", ""), None)
    if cls is None:
        return None
    kwargs = {k: v for k, v in d.items() if k != "_"}
    try:
        return cls(**kwargs)
    except Exception:
        return None


def build_entities():
    out = []
    for d in CFG["message"].get("entities", []):
        e = dict_to_entity(d)
        if e is not None:
            out.append(e)
    return out


# ---------------------------------------------------------------- broadcast

async def broadcast(acc):
    text = CFG["message"]["text"]
    if not text:
        return 0, 0, "Mesaj ayarlı değil"

    entities = build_entities()
    blacklist = set(int(x) for x in CFG["blacklist"])
    sent = 0
    failed = 0

    async for dialog in acc.client.iter_dialogs():
        if not dialog.is_group:
            continue
        if dialog.id in blacklist or getattr(dialog.entity, "id", None) in blacklist:
            continue
        try:
            await acc.client.send_message(
                dialog.entity, text, formatting_entities=entities, link_preview=True
            )
            sent += 1
        except FloodWaitError as e:
            log.warning("%s flood %ss", acc.name, e.seconds)
            await asyncio.sleep(e.seconds + 3)
            try:
                await acc.client.send_message(
                    dialog.entity, text, formatting_entities=entities, link_preview=True
                )
                sent += 1
            except Exception:
                failed += 1
        except (ChatWriteForbiddenError, SlowModeWaitError):
            failed += 1
        except Exception as e:
            failed += 1
            log.info("gönderilemedi %s: %s", dialog.name, e)
        await asyncio.sleep(random.uniform(1.5, 3.5))

    return sent, failed, ""


async def notify(msg):
    if CFG.get("owner_id"):
        try:
            await BOT.send_message(CFG["owner_id"], msg)
        except Exception:
            pass


async def worker(acc):
    while True:
        try:
            interval = max(CFG["min_interval"], CFG["interval_minutes"]) * 60
            if not RUNNING or not acc.enabled:
                await asyncio.sleep(5)
                continue
            wait = acc.last_sent + interval - time.time()
            if wait > 0:
                await asyncio.sleep(min(wait, 30))
                continue
            acc.last_sent = time.time()
            sent, failed, err = await broadcast(acc)
            await notify(
                "**{}** turu bitti.\nGönderildi: {} | Hata: {}".format(acc.name, sent, failed)
                + ("\n" + err if err else "")
            )
        except AuthKeyUnregisteredError:
            acc.enabled = False
            await notify("**{}** oturumu düştü, pasife alındı.".format(acc.name))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("worker hatası: %s", e)
            await asyncio.sleep(10)


# ---------------------------------------------------------------- yardımcı

async def is_owner(event):
    if not CFG["owner_id"]:
        CFG["owner_id"] = event.sender_id
        save_cfg()
        await event.respond("Sahip olarak kaydedildin.")
        return True
    return event.sender_id == CFG["owner_id"]


def panel_text():
    msg = CFG["message"]["text"]
    preview = (msg[:60] + "…") if msg else "—"
    emoji = sum(1 for e in CFG["message"]["entities"] if e["_"] == "MessageEntityCustomEmoji")
    return (
        "**Toplu Mesaj Paneli**\n\n"
        "Durum: {}\n"
        "Süre: {} dk (min {})\n"
        "Hesap: {}/{}\n"
        "Kara liste: {} grup\n"
        "Mesaj: {}\n"
        "Premium emoji: {}"
    ).format(
        "🟢 çalışıyor" if RUNNING else "🔴 durdu",
        CFG["interval_minutes"],
        CFG["min_interval"],
        len(ACCOUNTS),
        CFG["max_accounts"],
        len(CFG["blacklist"]),
        preview,
        emoji,
    )


def panel_buttons():
    return [
        [Button.inline("Hesap Ekle", b"add"), Button.inline("Hesaplar", b"list")],
        [Button.inline("Mesaj Ayarla", b"msg"), Button.inline("Süre", b"int")],
        [Button.inline("Kara Liste", b"bl")],
        [Button.inline("Durdur" if RUNNING else "Başlat", b"toggle")],
    ]


async def panel(event, edit=False):
    text = panel_text()
    btns = panel_buttons()
    if edit:
        await event.edit(text, buttons=btns)
    else:
        await event.respond(text, buttons=btns)


def code_prompt(digits):
    parts = list(digits) + ["_"] * (CODE_LEN - len(digits))
    return "Telegram'a gelen kodu tuşlayarak gir ({}/{}):\n\n**{}**".format(
        len(digits), CODE_LEN, " ".join(parts)
    )


def keypad():
    return [
        [Button.inline("1", b"d:1"), Button.inline("2", b"d:2"), Button.inline("3", b"d:3")],
        [Button.inline("4", b"d:4"), Button.inline("5", b"d:5"), Button.inline("6", b"d:6")],
        [Button.inline("7", b"d:7"), Button.inline("8", b"d:8"), Button.inline("9", b"d:9")],
        [Button.inline("⌫", b"d:back"), Button.inline("0", b"d:0"), Button.inline("✅", b"d:ok")],
        [Button.inline("İptal", b"d:cancel")],
    ]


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


# ---------------------------------------------------------------- handler'lar

def register_handlers(bot):
    @bot.on(events.NewMessage(pattern=r"^/start$"))
    async def start(event):
        if not await is_owner(event):
            return
        await panel(event)

    @bot.on(events.CallbackQuery())
    async def cb(event):
        global RUNNING
        if event.sender_id != CFG["owner_id"]:
            return
        data = event.data
        uid = event.sender_id

        # ---- kod tuş takımı
        if data.startswith(b"d:"):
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
                await event.answer("İptal edildi")
                await event.edit("İptal edildi.")
                return

            if action == "back":
                d["digits"] = d["digits"][:-1]
            elif action == "ok":
                if len(d["digits"]) < CODE_LEN:
                    await event.answer("Kod eksik", alert=True)
                    return
            else:
                if len(d["digits"]) < CODE_LEN:
                    d["digits"] += action

            if len(d["digits"]) >= CODE_LEN:
                await event.answer("Kontrol ediliyor")
                await event.edit(code_prompt(d["digits"]))
                await submit_code(event, uid, d, d["digits"], True)
                return

            await event.answer()
            await event.edit(code_prompt(d["digits"]), buttons=keypad())
            return

        if data == b"toggle":
            RUNNING = not RUNNING
            if RUNNING:
                for a in ACCOUNTS:
                    a.last_sent = 0
                await event.answer("Başlatıldı")
                await notify("Yayın başlatıldı.")
            else:
                await event.answer("Durduruldu")
                await notify("Yayın durduruldu.")
            await panel(event, edit=True)

        elif data == b"add":
            if len(ACCOUNTS) >= CFG["max_accounts"]:
                await event.answer("Sınır: {} hesap".format(CFG["max_accounts"]), alert=True)
                return
            STATE[uid] = ("phone", {})
            await event.respond("Telefon numarası (uluslararası, örn +905551112233):")

        elif data == b"list":
            if not ACCOUNTS:
                await event.answer("Hesap yok", alert=True)
                return
            rows = []
            for i, a in enumerate(ACCOUNTS):
                mark = "✅" if a.enabled else "⏸"
                rows.append(
                    [Button.inline("{} {}".format(mark, a.name), "acc:{}".format(i).encode())]
                )
            await event.respond("Hesabı seç:", buttons=rows)

        elif data == b"msg":
            STATE[uid] = ("message", {})
            await event.respond(
                "Yayınlanacak mesajı gönder.\nPremium emoji, kalın/italik, link — hepsi korunur."
            )

        elif data == b"int":
            STATE[uid] = ("interval", {})
            await event.respond("Yeni süre (dakika, min {}):".format(CFG["min_interval"]))

        elif data == b"bl":
            rows = [[Button.inline("Ekle", b"bl_add"), Button.inline("Temizle", b"bl_clear")]]
            for i, chat in enumerate(CFG["blacklist"]):
                rows.append([Button.inline("❌ {}".format(chat), "bl_del:{}".format(i).encode())])
            await event.respond("Kara liste ({}):".format(len(CFG["blacklist"])), buttons=rows)

        elif data == b"bl_add":
            STATE[uid] = ("blacklist", {})
            await event.respond("Grup ID'si / @kullanıcıadı gönder ya da gruptan mesaj forward'la.")

        elif data == b"bl_clear":
            CFG["blacklist"] = []
            save_cfg()
            await event.answer("Temizlendi")
            await panel(event, edit=True)

        elif data.startswith(b"bl_del:"):
            idx = int(data.split(b":")[1])
            if 0 <= idx < len(CFG["blacklist"]):
                CFG["blacklist"].pop(idx)
                save_cfg()
            await event.edit("Kara liste ({}):".format(len(CFG["blacklist"])))
            await panel(event)

        elif data.startswith(b"acc_t:"):
            idx = int(data.split(b":")[1])
            if 0 <= idx < len(ACCOUNTS):
                ACCOUNTS[idx].enabled = not ACCOUNTS[idx].enabled
                save_accounts()
            await event.answer("Değişti")

        elif data.startswith(b"acc_d:"):
            idx = int(data.split(b":")[1])
            if 0 <= idx < len(ACCOUNTS):
                a = ACCOUNTS.pop(idx)
                if a.task:
                    a.task.cancel()
                if a.client:
                    try:
                        await a.client.log_out()
                    except Exception:
                        pass
                save_accounts()
            await event.answer("Hesap silindi")
            await panel(event, edit=True)

        elif data.startswith(b"acc:"):
            idx = int(data.split(b":")[1])
            if not (0 <= idx < len(ACCOUNTS)):
                return
            a = ACCOUNTS[idx]
            rows = [
                [
                    Button.inline(
                        "Pasife al" if a.enabled else "Aktif et", "acc_t:{}".format(idx).encode()
                    )
                ],
                [Button.inline("Sil", "acc_d:{}".format(idx).encode())],
            ]
            await event.respond("{} — {}".format(a.name, a.phone), buttons=rows)

    @bot.on(events.NewMessage())
    async def router(event):
        if event.sender_id != CFG["owner_id"] or not event.text:
            return
        if event.text.startswith("/"):
            return
        state, data = STATE.get(event.sender_id, (None, {}))
        if not state:
            return
        uid = event.sender_id

        if state == "phone":
            phone = event.text.strip().replace(" ", "")
            client = TelegramClient(StringSession(), CFG["api_id"], CFG["api_hash"])
            await client.connect()
            try:
                sent = await client.send_code_request(phone)
            except Exception as e:
                await client.disconnect()
                STATE.pop(uid, None)
                await event.respond("Kod istenemedi: {}".format(e))
                return
            data = {"client": client, "phone": phone, "hash": sent.phone_code_hash, "digits": ""}
            STATE[uid] = ("code", data)
            await event.respond(code_prompt(""), buttons=keypad())

        elif state == "code":
            typed = "".join(ch for ch in event.text if ch.isdigit())
            if not typed:
                await event.respond("Rakam gir ya da tuş takımını kullan.")
                return
            await submit_code(event, uid, data, typed, False)

        elif state == "password":
            client = data["client"]
            try:
                await client.sign_in(password=event.text.strip())
            except PasswordHashInvalidError:
                await event.respond("Şifre yanlış, tekrar dene:")
                return
            await finalize(event, data)

        elif state == "message":
            ents = []
            for e in (event.message.entities or []):
                d = entity_to_dict(e)
                if d["_"] in ("MessageEntityTextUrl", "MessageEntityUrl"):
                    d.setdefault("url", "")
                ents.append(d)
            CFG["message"]["text"] = event.text
            CFG["message"]["entities"] = ents
            save_cfg()
            STATE.pop(uid, None)
            emoji = sum(1 for d in ents if d["_"] == "MessageEntityCustomEmoji")
            await event.respond("Mesaj kaydedildi. ({} premium emoji yakalandı)".format(emoji))
            await panel(event)

        elif state == "interval":
            try:
                val = int(event.text.strip())
            except ValueError:
                await event.respond("Sayı gir:")
                return
            if val < CFG["min_interval"]:
                await event.respond("En az {} dakika.".format(CFG["min_interval"]))
                return
            CFG["interval_minutes"] = val
            save_cfg()
            STATE.pop(uid, None)
            await event.respond("Süre {} dakika olarak ayarlandı.".format(val))
            await panel(event)

        elif state == "blacklist":
            chat_id = None
            if event.message.forward and getattr(event.message.forward, "chat_id", None):
                chat_id = event.message.forward.chat_id
            elif event.text.lstrip("-").isdigit():
                chat_id = int(event.text.strip())
            else:
                try:
                    ent = await event.client.get_entity(event.text.strip())
                    chat_id = ent.id
                except Exception:
                    await event.respond("Bulunamadı. ID gönder ya da mesaj forward'la.")
                    return
            if chat_id not in CFG["blacklist"]:
                CFG["blacklist"].append(chat_id)
                save_cfg()
            STATE.pop(uid, None)
            await event.respond("{} kara listeye eklendi.".format(chat_id))
            await panel(event)


async def finalize(event, data):
    uid = event.sender_id
    client = data["client"]
    me = await client.get_me()
    name = me.first_name or me.username or "hesap"
    acc = Account(name, data["phone"], client.session.save())
    acc.client = client
    ACCOUNTS.append(acc)
    save_accounts()
    acc.task = asyncio.create_task(worker(acc))
    STATE.pop(uid, None)
    await event.respond(
        "✅ **{}** eklendi.\nHesap {}/{}.\nPremium: {}".format(
            name,
            len(ACCOUNTS),
            CFG["max_accounts"],
            "var" if me.premium else "yok — premium emoji statik görünebilir",
        )
    )
    await notify("Yeni hesap bağlandı: {}".format(name))
    await panel(event)


# ---------------------------------------------------------------- main

async def main():
    global BOT
    if not CFG["api_id"] or not CFG["api_hash"] or not CFG["bot_token"]:
        raise SystemExit("api_id, api_hash ve bot_token gerekli (config.json veya ortam değişkeni).")

    BOT = TelegramClient(StringSession(), CFG["api_id"], CFG["api_hash"])
    await BOT.start(bot_token=CFG["bot_token"])
    register_handlers(BOT)

    load_accounts()
    for acc in ACCOUNTS:
        try:
            acc.client = TelegramClient(
                StringSession(acc.session), CFG["api_id"], CFG["api_hash"]
            )
            await acc.client.connect()
            if not await acc.client.is_user_authorized():
                acc.enabled = False
                continue
            acc.task = asyncio.create_task(worker(acc))
        except AuthKeyUnregisteredError:
            acc.enabled = False
    save_accounts()

    log.info("Bot hazır. %s hesap yüklendi.", len(ACCOUNTS))
    if CFG.get("owner_id"):
        await notify("Bot yeniden başladı.")
    await BOT.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
