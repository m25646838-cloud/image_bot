
import os
import asyncio
import base64

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import BufferedInputFile

from openai import AsyncOpenAI
from dotenv import load_dotenv


# Загружаем переменные окружения
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
PROXYAPI_KEY = os.getenv("PROXYAPI_KEY", "").strip()


# Проверяем наличие ключей
if not BOT_TOKEN:
    raise ValueError("Не найден BOT_TOKEN в файле .env")

if not PROXYAPI_KEY:
    raise ValueError("Не найден PROXYAPI_KEY в файле .env")


# Создаём Telegram-бота
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# Подключаем ProxyAPI
client = AsyncOpenAI(
    api_key=PROXYAPI_KEY,
    base_url="https://api.proxyapi.ru/openai/v1"
)


# Команда старт
@dp.message(Command("start"))
async def start(message: types.Message):
    await message.answer(
        "Привет! 👋\n"
        "Я бот для генерации изображений.\n\n"
        "Напиши, что хочешь нарисовать 🎨"
    )


# Генерация изображений
@dp.message()
async def generate_image(message: types.Message):

    if not message.text:
        await message.answer("Пожалуйста, отправь текстовое описание изображения.")
        return

    prompt = message.text.strip()

    await message.answer("🎨 Генерирую изображение, подожди...")

    try:
        response = await client.images.generate(
            model="dall-e-3",
            prompt=prompt,
            size="1024x1024",
            quality="standard",
            n=1,
            response_format="b64_json"
        )

        image_data = response.data[0].b64_json

        if not image_data:
            await message.answer("Не удалось получить изображение.")
            return

        image_bytes = base64.b64decode(image_data)

        photo = BufferedInputFile(
            image_bytes,
            filename="image.png"
        )

        await message.answer_photo(
            photo=photo,
            caption="✨ Готово!"
        )

    except Exception as e:
        print("Ошибка генерации:", repr(e))
        await message.answer(
            f"❌ Ошибка генерации изображения:\n{str(e)[:1000]}"
        )


# Запуск бота
async def main():

    try:
        # Проверяем Telegram-токен
        me = await bot.get_me()
        print(f"Бот запущен: @{me.username}")

        await dp.start_polling(bot)

    finally:
        await bot.session.close()
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
