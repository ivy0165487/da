
import asyncio
from fastapi import FastAPI, Request, Depends, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from .config import settings
from .db import engine, SessionLocal
from .models import Base, Bridge, Log, User
from .schemas import BridgeIn
from .bridge_manager import manager
from .billing import router as billing_router, router2 as stripe_router
from .bots.discord_bot import create_bot as create_discord_bot
from .bots.telegram_bot import create_app as create_telegram_app
from datetime import datetime, timedelta

Base.metadata.create_all(bind=engine)

app = FastAPI(title="BridgeBot")
templates = Jinja2Templates(directory="app/templates")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(billing_router)
app.include_router(stripe_router)

# --- Very simple session / user (email stored in cookie) ---
def get_user_email(request: Request) -> str:
    return request.cookies.get("email") or settings.admin_emails[0]

@app.middleware("http")
async def auth_mw(request: Request, call_next):
    # In a real app you'd enforce login. Here we auto-set email cookie if missing.
    resp = await call_next(request)
    if not request.cookies.get("email"):
        resp.set_cookie("email", settings.admin_emails[0])
    return resp

# ---- Discord/Telegram glue functions ----
async def telegram_send_fn(bridge: Bridge, sender: str, text: str, files):
    # Send to Telegram
    from .main import tg_app  # lazy import
    msg = f"{sender}: {text}" if text else f"{sender}"
    try:
        await tg_app.bot.send_message(chat_id=int(bridge.telegram_chat_id), text=msg)
        # send files
        for fname, data, mime in files:
            from telegram import InputFile
            await tg_app.bot.send_document(
                chat_id=int(bridge.telegram_chat_id),
                document=InputFile(data, filename=fname)
            )
        print(f"[T->T] Sent to Telegram chat {bridge.telegram_chat_id}")
    except Exception as e:
        print(f"[T->T] ERROR sending to Telegram chat {bridge.telegram_chat_id}: {e}")

async def discord_send_fn(bridge: Bridge, sender: str, text: str, files):
    # Send to Discord
    # ⬇️ Import here so we never hit NameError if startup import order changes
    import io as _io
    import discord as _discord

    if dc_bot is None:
        print("[T->D] ❌ dc_bot is None (Discord bot not started yet)")
        return

    try:
        channel_id = int(bridge.discord_channel_id)
    except Exception:
        print(f"[T->D] ❌ Invalid discord_channel_id on bridge: {bridge.discord_channel_id!r}")
        return

    ch = dc_bot.get_channel(channel_id)
    if not ch:
        print(f"[T->D] ❌ No access to Discord channel {channel_id} (wrong ID or missing permissions)")
        return

    content = f"{sender}: {text}" if text else f"{sender}"
    try:
        # Text (trim to Discord limit headroom)
        await ch.send(content[:1900] if content else " ")

        # Files
        for fname, data, mime in files:
            await ch.send(file=_discord.File(fp=_io.BytesIO(data), filename=fname))

        print(f"[T->D] ✅ Forwarded from Telegram to Discord channel {channel_id}")
    except _discord.errors.Forbidden:
        print(f"[T->D] ❌ Forbidden (missing Send Messages) in channel {channel_id}")
    except _discord.errors.HTTPException as e:
        print(f"[T->D] ❌ Discord HTTPException: {e}")
    except Exception as e:
        print(f"[T->D] ❌ Unexpected error sending to Discord: {e}")

# Create bots (globals initialized in startup)
dc_bot = None
tg_app = None

@app.on_event("startup")
async def startup_event():
    global dc_bot, tg_app
    # Load bridges
    with SessionLocal() as db:
        manager.load_from_db(db)

    # Create bots
    # (Keep your existing import to avoid touching your module structure)
    from .bots.discord_bot import discord, io
    dc_bot = create_discord_bot(telegram_send_fn)
    tg_app = create_telegram_app(settings.telegram_token, discord_send_fn)

    async def run_discord():
        print("[Startup] Discord bot starting…")
        await dc_bot.start(settings.discord_token)

    async def run_telegram():
        print("[Startup] Telegram bot starting polling…")
        # Run without installing signal handlers (safer under FastAPI)
        await tg_app.run_polling(stop_signals=None)
        # NOTE: If your PTB version complains, fall back to:
        # await tg_app.initialize(); await tg_app.start()
        # from telegram.ext import Application
        # await Application.builder().build().update_queue.join()

    # Launch in background
    app.state.tasks = []
    app.state.tasks.append(asyncio.create_task(run_discord()))
    app.state.tasks.append(asyncio.create_task(run_telegram()))
    print("Bots started")

@app.on_event("shutdown")
async def shutdown_event():
    global dc_bot, tg_app
    for t in getattr(app.state, "tasks", []):
        t.cancel()

# ---- UI Routes ----
async def discord_send_fn(bridge: Bridge, sender: str, text: str, files):
    ch = dc_bot.get_channel(int(bridge.discord_channel_id))
    if not ch:
        print("[Discord] ❌ No channel found for ID", bridge.discord_channel_id)
        return

    print("[Discord] ✅ Sending to channel", bridge.discord_channel_id, ":", text)
    await ch.send(f"{sender}: {text}" if text else f"{sender}")

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, email: str = Depends(get_user_email)):
    with SessionLocal() as db:
        total = db.query(Bridge).count()
        active = db.query(Bridge).filter_by(active=True).count()
        since = datetime.utcnow() - timedelta(hours=24)
        last24 = db.query(Log).filter(Log.created_at >= since).count()
        bridges = db.query(Bridge).order_by(Bridge.created_at.desc()).all()
    return templates.TemplateResponse("dashboard.html", {"request": request, "tab": "dash", "title": "Dashboard",
        "totals": {"total": total, "active": active, "last24": last24}, "bridges": bridges, "user_email": email})

@app.get("/Create", response_class=HTMLResponse)
def create_form(request: Request, email: str = Depends(get_user_email)):
    return templates.TemplateResponse("create.html", {"request": request, "tab": "dash", "user_email": email})

@app.post("/Create")
async def create_bridge(name: str = Form(...), telegram_chat_id: str = Form(...), discord_channel_id: str = Form(...)):
    with SessionLocal() as db:
        b = Bridge(name=name.strip(), telegram_chat_id=telegram_chat_id.strip(), discord_channel_id=discord_channel_id.strip(), active=True)
        db.add(b); db.commit(); db.refresh(b)
        await manager.add(b)
    return RedirectResponse("/", status_code=303)

@app.post("/toggle/{bridge_id}")
async def toggle_bridge(bridge_id: int):
    with SessionLocal() as db:
        b = db.get(Bridge, bridge_id)
        if not b: return RedirectResponse("/", 303)
        b.active = not b.active
        db.commit()
        if b.active: await manager.add(b)
        else: await manager.remove(b.id)
    return RedirectResponse("/", 303)

@app.post("/delete/{bridge_id}")
async def delete_bridge(bridge_id: int):
    with SessionLocal() as db:
        b = db.get(Bridge, bridge_id)
        if b:
            db.delete(b); db.commit()
            await manager.remove(bridge_id)
    return RedirectResponse("/", 303)

@app.get("/Billing", response_class=HTMLResponse)
def billing_page(request: Request, email: str = Depends(get_user_email)):
    return templates.TemplateResponse("billing.html", {"request": request, "tab": "billing", "user_email": email})

def create_app():
    return app

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.host, port=settings.port, reload=False)
