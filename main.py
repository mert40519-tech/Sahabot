# pip install aiogram
import asyncio
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, MessageEntity, InlineKeyboardMarkup,
    InlineKeyboardButton, LinkPreviewOptions,
)

BOT_TOKEN = "9168047551:AAEkdh1tgCjGBEchA_DYhOs6Ix6EtVzn7n8"        # @BotFather'dan
CHANNEL_ID = "@ozelmakam"             # veya -100xxxxxxxxxx
ADMIN_IDS = {9195108334}               # botu kullanabilecek kişilerin ID'leri

bot = Bot(BOT_TOKEN)                  # parse_mode kullanmıyoruz, entity kullanıyoruz
dp = Dispatcher()


class Post(StatesGroup):
    text = State()
    button_text = State()
    button_url = State()


def is_admin(m: Message) -> bool:
    return m.from_user.id in ADMIN_IDS


@dp.message(CommandStart(), is_admin)
@dp.message(Command("yeni"), is_admin)
async def start(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Post.text)
    await m.answer(
        "1/3 – Mesajını gönder.\n"
        "Premium emoji, kalın, italik vb. biçimler korunur."
    )


@dp.message(Post.text, F.text)
async def get_text(m: Message, state: FSMContext):
    entities = [e.model_dump(mode="json", exclude_none=True) for e in (m.entities or [])]
    await state.update_data(text=m.text, entities=entities)
    await state.set_state(Post.button_text)
    await m.answer("2/3 – Buton yazısını gönder.")


@dp.message(Post.button_text, F.text)
async def get_btn_text(m: Message, state: FSMContext):
    await state.update_data(button_text=m.text)
    await state.set_state(Post.button_url)
    await m.answer("3/3 – Buton linkini gönder (https://t.me/kanaladi).")


@dp.message(Post.button_url, F.text)
async def get_url(m: Message, state: FSMContext):
    url = m.text.strip()
    if url.startswith("@"):
        url = "https://t.me/" + url[1:]
    if not url.startswith(("https://", "http://", "tg://")):
        await m.answer("Link https:// ile başlamalı. Tekrar gönder.")
        return

    data = await state.get_data()
    entities = [MessageEntity.model_validate(e) for e in data["entities"]]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=data["button_text"], url=url)]
    ])

    try:
        await bot.send_message(
            CHANNEL_ID,
            data["text"],
            entities=entities or None,
            reply_markup=kb,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
        await m.answer("Kanala gönderildi ✅  Yeni gönderi için /yeni")
    except Exception as e:
        await m.answer(f"Gönderilemedi: {e}")
    await state.clear()


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
