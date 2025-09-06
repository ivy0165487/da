
from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey, Text
from sqlalchemy.orm import relationship
from datetime import datetime
from .db import Base

class Bridge(Base):
    __tablename__ = "bridges"
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    telegram_chat_id = Column(String(64), nullable=False)
    discord_channel_id = Column(String(64), nullable=False)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class Log(Base):
    __tablename__ = "logs"
    id = Column(Integer, primary_key=True)
    direction = Column(String(10))  # D2T or T2D
    bridge_id = Column(Integer, ForeignKey("bridges.id"))
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    bridge = relationship("Bridge")

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    is_active = Column(Boolean, default=True)
    plan = Column(String(50), default="free")  # free|premium
    created_at = Column(DateTime, default=datetime.utcnow)
