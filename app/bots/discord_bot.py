
import asyncio
import io
import aiohttp
import discord
from discord.ext import commands
from ..bridge_manager import manager
from ..models import Log
from ..db import SessionLocal

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True

def create_bot(telegram_send_fn):
    bot = commands.Bot(command_prefix="!", intents=intents)

    @bot.event
    async def on_ready():
        print(f"[Discord] Logged in as {bot.user}")

    @bot.event
    async def on_message(message: discord.Message):
        if message.author.bot:
            return
        bridge = manager.find_by_discord_channel(message.channel.id)
        if not bridge:
            return

        sender = message.author.display_name
        text = message.content

        files = []
        async with aiohttp.ClientSession() as session:
            for att in message.attachments:
                try:
                    data = await att.read()
                    files.append((att.filename, data, att.content_type or "application/octet-stream"))
                except Exception as e:
                    print("[Discord] attachment error:", e)

        await telegram_send_fn(bridge, sender, text, files)

        await bot.process_commands(message)

    # ⬇️ New: a helper that Telegram side can call
    async def send_to_discord(channel_id: int, sender: str, text: str):
        channel = bot.get_channel(channel_id)
        if not channel:
            print(f"[Discord] No channel found for {channel_id}")
            return
        await channel.send(f"**{sender}:** {text}")

    # return both the bot and the helper
    return bot, send_to_discord
