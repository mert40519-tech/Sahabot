
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

# AYARLAR
TOKEN = "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8"
ADMIN_ID = 9195108334
CHANNEL_ID = "@ozelmakam"

logging.basicConfig(level=logging.INFO)

# Kullanıcıların işlem aşamaları
users = {}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    await update.message.reply_text(
        "KAİZEN MESAJ PANELİ\n\n"
        "/panel - Yeni kanal mesajı hazırla\n"
        "/iptal - İşlemi iptal et"
    )


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    users[ADMIN_ID] = {"step": 1}

    await update.message.reply_text(
        "1/3 - Kanalda paylaşılacak mesajı gönder.\n\n"
        "Premium emojilerini doğrudan Telegram'dan ekleyebilirsin."
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    users.pop(ADMIN_ID, None)
    await update.message.reply_text("İşlem iptal edildi.")


async def receive(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if ADMIN_ID not in users:
        return

    state = users[ADMIN_ID]
    message = update.effective_message

    if state["step"] == 1:
        if not message.text:
            await message.reply_text("Lütfen metin mesajı gönder.")
            return

        state["text"] = message.text

        # Gelen mesajdaki biçimlendirme ve özel emoji bilgileri
        state["entities"] = [
            MessageEntity(
                type=e.type,
                offset=e.offset,
                length=e.length,
                url=e.url,
                user=e.user,
                language=e.language,
                custom_emoji_id=e.custom_emoji_id
            )
            for e in (message.entities or [])
        ]

        state["step"] = 2

        await message.reply_text(
            "2/3 - Buton üzerinde yazacak metni gönder."
        )

    elif state["step"] == 2:
        if not message.text:
            await message.reply_text("Buton yazısı metin olmalı.")
            return

        state["button"] = message.text
        state["step"] = 3

        await message.reply_text(
            "3/3 - Butona tıklanınca açılacak bağlantıyı gönder.\n\n"
            "Örnek: https://t.me/pythonuzmani"
        )

    elif state["step"] == 3:
        link = message.text.strip() if message.text else ""

        if not link.startswith(("https://", "http://")):
            await message.reply_text(
                "Geçerli bir bağlantı gönder. Örnek: https://t.me/pythonuzmani"
            )
            return

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(
                state["button"],
                url=link
            )]
        ])

        try:
            sent = await context.bot.send_message(
                chat_id=CHANNEL_ID,
                text=state["text"],
                entities=state["entities"],
                reply_markup=keyboard
            )

            await message.reply_text(
                "✅ Mesaj kanala gönderildi!\n"
                f"Mesaj ID: {sent.message_id}"
            )

        except Exception as e:
            logging.exception("Gönderim hatası")
            await message.reply_text(
                f"❌ Gönderim başarısız:\n{e}"
            )

        users.pop(ADMIN_ID, None)


def main():
    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("panel", panel))
    app.add_handler(CommandHandler("iptal", cancel))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, receive)
    )

    print("KAİZEN panel aktif!")
    app.run_polling()


if __name__ == "__main__":
    main()
