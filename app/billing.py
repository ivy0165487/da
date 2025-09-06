
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from .config import settings
import stripe

router = APIRouter(prefix="/billing", tags=["billing"])

if settings.stripe_secret:
    stripe.api_key = settings.stripe_secret

@router.post("/checkout")
async def checkout(request: Request):
    if not (settings.stripe_secret and settings.stripe_price_id):
        return JSONResponse({"ok": True, "message": "Stripe not configured (demo mode)."}, status_code=200)

    data = await request.json()
    email = data.get("email")
    if not email:
        raise HTTPException(400, "email required")
    session = stripe.checkout.Session.create(
        mode="subscription",
        line_items=[{"price": settings.stripe_price_id, "quantity": 1}],
        success_url=f"{settings.public_base_url}/Billing?success=true",
        cancel_url=f"{settings.public_base_url}/Billing?canceled=true",
        customer_email=email,
    )
    return {"url": session.url}

from fastapi import Header
from .db import SessionLocal
from .models import User

router2 = APIRouter(prefix="/stripe", tags=["stripe"])

@router2.post("/webhook")
async def stripe_webhook(request: Request, stripe_signature: str | None = Header(None)):
    if not (settings.stripe_secret and settings.stripe_webhook_secret):
        return JSONResponse({"ok": True, "message": "Stripe not configured (demo mode)."})
    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(
            payload=payload, sig_header=stripe_signature, secret=settings.stripe_webhook_secret
        )
    except Exception as e:
        raise HTTPException(400, f"Webhook error: {e}")

    if event["type"] in ("checkout.session.completed", "customer.subscription.created", "customer.subscription.updated"):
        email = event["data"]["object"].get("customer_details", {}).get("email") or event["data"]["object"].get("customer_email")
        if email:
            with SessionLocal() as db:
                user = db.query(User).filter_by(email=email).one_or_none()
                if not user:
                    user = User(email=email, plan="premium")
                    db.add(user)
                else:
                    user.plan = "premium"
                db.commit()
    return {"received": True}
