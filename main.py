import os
import json
import asyncio
import base64
import aiohttp
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile, 
    InlineKeyboardMarkup, 
    InlineKeyboardButton, 
    LabeledPrice
)

from openai import AsyncOpenAI
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
PROXYAPI_KEY = os.getenv("PROXYAPI_KEY", "").strip()

if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN")
if not PROXYAPI_KEY:
    raise ValueError("Не найден PROXYAPI_KEY")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

client = AsyncOpenAI(
    api_key=PROXYAPI_KEY,
    base_url="https://api.proxyapi.ru/v1"
)

# ---------- Настройки ----------
TIMEZONE = ZoneInfo("Europe/Moscow")
LIMITS_FILE = "limits.json"
BALANCE_FILE = "balance.json"

last_generation = {}   # user_id: "YYYY-MM-DD"
user_balances = {}     # user_id: количество платных генераций
limits_lock = asyncio.Lock()
balance_lock = asyncio.Lock()

# ---------- Загрузка/Сохранение ----------

def load_data():
    global last_generation, user_balances
    if os.path.exists(LIMITS_FILE):
        try:
            with open(LIMITS_FILE, "r", encoding="utf-8") as f:
                last_generation = json.load(f)
        except Exception as e:
            print("Ошибка чтения limits.json:", repr(e))
            
    if os.path.exists(BALANCE_FILE):
        try:
            with open(BALANCE_FILE, "r", encoding="utf-8") as f:
                user_balances = json.load(f)
        except Exception as e:
            print("Ошибка чтения balance.json:", repr(e))

async def save_limits():
    async with limits_lock:
        try:
            with open(LIMITS_FILE, "w", encoding="utf-8") as f:
                json.dump(last_generation, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("Ошибка сохранения limits.json:", repr(e))

async def save_balances():
    async with balance_lock:
        try:
            with open(BALANCE_FILE, "w", encoding="utf-8") as f:
                json.dump(user_balances, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("Ошибка сохранения balance.json:", repr(e))

# ---------- Логика лимитов ----------

def today_str() -> str:
    return datetime.now(TIMEZONE).strftime("%Y-%m-%d")

def time_until_reset() -> str:
    now = datetime.now(TIMEZONE)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    delta = tomorrow - now
    hours = delta.seconds // 3600
    minutes = (delta.seconds % 3600) // 60
    if hours > 0:
        return f"{hours} ч {minutes} мин"
    return f"{minutes} мин"

def check_user_limit(user_id: int) -> bool:
    last_date = last_generation.get(str(user_id))
    if last_date is None:
        return True
    return last_date != today_str()

# ---------- Клавиатуры ----------

keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="🎨 Создать изображение", callback_data="create_image")
        ],
        [
            InlineKeyboardButton(text="💰 Пополнить баланс", callback_data="top_up")
        ]
    ]
)
admin_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🎨 Создать изображение", callback_data="create_image")],
        [InlineKeyboardButton(text="💰 Пополнить баланс", callback_data="top_up")],
        [InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="admin_panel")]
    ]
)
topup_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⭐ 9 Stars (≈ 25 ₽) — 1 генерация", callback_data="buy_1")],
        [InlineKeyboardButton(text="⭐ 60 Stars (≈ 109 ₽) — 5 генераций", callback_data="buy_5")],
        [InlineKeyboardButton(text="⭐ 152 Stars (≈ 289 ₽) — 15 генераций", callback_data="buy_15")],
        [InlineKeyboardButton(text="⭐ 304 Stars (≈ 499 ₽) — 30 генераций", callback_data="buy_30")],
    ]
)

waiting_for_prompt = set()

# ---------- Хендлеры ----------

@dp.message(Command("start"))
async def start(message: types.Message):
    waiting_for_prompt.discard(message.from_user.id)

    # Если пишет админ — кнопки с админкой, иначе обычные
    current_keyboard = admin_keyboard if message.from_user.id == ADMIN_ID else keyboard

    await message.answer(
        "🪄 Привет! Добро пожаловать в GenImage!\n\n"
        "Я создаю изображения по твоим текстовым описаниям.\n\n"
        "👇 Просто напиши, что хочешь увидеть, "
        "и я превращу твою идею в изображение!\n\n"
        "🌌 Пример: «Космический кот в неоновом городе»\n\n"
        "ℹ️ Лимит: 1 изображение в сутки. Сброс — в 00:00 МСК.",
        reply_markup=current_keyboard
    )
@dp.callback_query(lambda c: c.data == "admin_panel")
async def admin_panel(callback: types.CallbackQuery):
    # Проверяем, что нажал именно админ
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Нет доступа", show_alert=True)
        return
        
    await callback.message.answer(
        f"⚙️ **Админ-панель**\n\n"
        f"👥 Пользователей: {len(last_generation)}\n"
        f"💳 Куплено генераций: {sum(user_balances.values())}\n"
        f"📅 Сегодня: {today_str()}"
    )
    await callback.answer()
@dp.callback_query(lambda c: c.data == "create_image")
async def create_image_callback(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    is_free = check_user_limit(user_id)
    user_paid = user_balances.get(str(user_id), 0)

    if not is_free and user_paid <= 0:
        await callback.message.answer(
            f"⏳ Бесплатный лимит исчерпан.\n"
            f"Сброс через {time_until_reset()} (в 00:00 МСК).\n\n"
            f"Или нажми 💰 Пополнить баланс.",
            reply_markup=keyboard
        )
        await callback.answer()
        return

    waiting_for_prompt.add(user_id)
    await callback.message.answer("🎨 Напиши, какое изображение хочешь создать.")
    await callback.answer()

@dp.callback_query(lambda c: c.data == "top_up")
async def top_up_menu(callback: types.CallbackQuery):
    await callback.message.answer(
        "Выбери пакет генераций. Оплата проходит через Telegram Stars (⭐).\n"
        "Рублёвый эквивалент указан справочно.",
        reply_markup=topup_keyboard
    )
    await callback.answer()

@dp.callback_query(lambda c: c.data.startswith("buy_"))
async def process_buy(callback: types.CallbackQuery):
    amount = int(callback.data.split("_")[1])
    stars_map = {1: 9, 5: 60, 15: 152, 30: 304}
    stars = stars_map.get(amount, 9)

    await callback.message.answer_invoice(
        title=f"Покупка {amount} генераций",
        description=f"Пакет на {amount} изображений. Оплата в Telegram Stars.",
        payload=f"topup_{amount}",
        provider_token="",  # Для Stars пустая строка
        currency="XTR",     # XTR — Telegram Stars
        prices=[LabeledPrice(label=f"{amount} генераций", amount=stars)],
    )
    await callback.answer()

@dp.pre_checkout_query()
async def pre_checkout(query: types.PreCheckoutQuery):
    await query.answer(ok=True)

@dp.message(lambda m: m.successful_payment is not None)
async def on_payment(message: types.Message):
    payload = message.successful_payment.invoice_payload
    amount = int(payload.split("_")[1])
    user_id = str(message.from_user.id)

    current = user_balances.get(user_id, 0)
    user_balances[user_id] = current + amount
    await save_balances()

    await message.answer(
        f"✅ Оплата прошла успешно!\n"
        f"Твой баланс пополнен на {amount} генераций.\n"
        f"Всего доступно: {user_balances[user_id]} шт."
    )

@dp.message()
async def generate_image(message: types.Message):
    user_id = message.from_user.id

    if user_id not in waiting_for_prompt:
        await message.answer(
            "Чтобы создать изображение, нажми кнопку 🎨 Создаю...Подожди примерно 1мин.",
            reply_markup=keyboard
        )
        return

    if not message.text:
        await message.answer("Отправь текстовое описание изображения.")
        return

    is_free = check_user_limit(user_id)
    user_paid = user_balances.get(str(user_id), 0)

    if not is_free and user_paid <= 0:
        waiting_for_prompt.discard(user_id)
        await message.answer(
            f"⏳ Бесплатный лимит исчерпан.\n"
            f"Сброс через {time_until_reset()} (в 00:00 МСК).",
            reply_markup=keyboard
        )
        return

    prompt = message.text.strip()
    waiting_for_prompt.discard(user_id)

    status = await message.answer("🎨 Создаю изображение...Подожди примерно 1 мин.Не убегай🥹")

    try:
        response = await client.images.generate(
            model="qwen/qwen-image-3",
            prompt=prompt
        )

        item = response.data[0]

        if getattr(item, "b64_json", None):
            image_bytes = base64.b64decode(item.b64_json)
        elif getattr(item, "url", None):
            async with aiohttp.ClientSession() as session:
                async with session.get(item.url) as resp:
                    resp.raise_for_status()
                    image_bytes = await resp.read()
        else:
            raise RuntimeError("API не вернул изображение")

        photo = BufferedInputFile(image_bytes, filename="genimage.png")

        await message.answer_photo(
            photo=photo,
            caption="✨ Готово!",
            reply_markup=keyboard
        )

        # Списание: сначала бесплатный, потом платный
        if is_free:
            last_generation[str(user_id)] = today_str()
            await save_limits()
        else:
            user_balances[str(user_id)] -= 1
            await save_balances()

        try:
            await status.delete()
        except Exception:
            pass

    except Exception as e:
        print("Ошибка генерации:", repr(e))
        await status.edit_text(
            "❌ Не удалось создать изображение.\n"
            "Попробуй ещё раз позже."
        )

# ---------- Запуск ----------

async def main():
    load_data()

    try:
        me = await bot.get_me()
        print(f"GenImage запущен: @{me.username}")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await client.close()

if __name__ == "__main__":
    asyncio.run(main())
