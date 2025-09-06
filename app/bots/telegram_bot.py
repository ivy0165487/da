import io
import asyncio
from telegram import Update, InputFile
from telegram.ext import Application, MessageHandler, filters, ContextTypes
from ..bridge_manager import manager
from ..models import Log
from ..db import SessionLocal
import discord
def create_app(token: str, discord_bot: discord.Client):
    app = Application.builder().token(token).build()

    async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message:
            return
        chat = update.effective_chat
        bridge = manager.find_by_telegram_chat(chat.id)
        if not bridge:
            return

        sender = update.message.from_user.full_name if update.message.from_user else "Unknown"
        text = update.message.text or update.message.caption or ""

        # collect files
        files = []
        if update.message.photo:
            photo = update.message.photo[-1]
            file = await photo.get_file()
            data = await file.download_as_bytearray()
            files.append(("photo.jpg", bytes(data), "image/jpeg"))

        if update.message.document:
            doc = update.message.document
            tgfile = await doc.get_file()
            data = await tgfile.download_as_bytearray()
            files.append((doc.file_name or "file.bin", bytes(data), doc.mime_type or "application/octet-stream"))

        # 🔗 actually send into Discord channel
        channel = discord_bot.get_channel(bridge.discord_channel_id)
        if not channel:
            print(f"[Telegram] ❌ Could not find Discord channel {bridge.discord_channel_id}")
            return

        content = f"**{sender}:** {text}" if text else f"**{sender}** sent a file"
        if files:
            discord_files = [discord.File(io.BytesIO(data), filename=fname) for fname, data, mime in files]
            await channel.send(content, files=discord_files)
        else:
            await channel.send(content)

        # optional DB log
        try:
            with SessionLocal() as db:
                lg = Log(direction="T2D", bridge_id=bridge.id, content=text or "[media]")
                db.add(lg); db.commit()
        except Exception as e:
            print("[Telegram] Log error", e)

    app.add_handler(MessageHandler(filters.ALL, handle))
    return app
