import os
import asyncio
import base64
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from openai import AsyncOpenAI
from aiogram.types import BufferedInputFile

BOT_TOKEN = os.getenv("BOT_TOKEN")
PROXY_API_KEY = os.getenv("PROXYAPI_KEY")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

client = AsyncOpenAI(
    api_key=PROXY_API_KEY,
    base_url="https://api.proxyapi.ru/openai/v1"
)

@dp.message(Command("start"))
async def start(message: types.Message):
    await message.answer("Привет! Напиши мне, что нарисовать.")

@dp.message()
async def generate(message: types.Message):
    await message.answer("🎨 Рисую, подожди...")
    try:
        response = await client.images.generate(
            model="dall-e-3", 
            prompt=message.text,
            size="1024x1024",
            quality="standard",
            n=1,
            response_format="b64_json"
        )
        b64 = response.data[0].b64_json
        image = BufferedInputFile(base64.b64decode(b64), filename="pic.png")
        await message.answer_photo(image)
    except Exception as e:
        await message.answer(f"Ошибка: {e}")

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
