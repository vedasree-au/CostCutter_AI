from sqlalchemy import Column, Integer, String, Float, Date, ForeignKey, Boolean, DateTime, UniqueConstraint
from sqlalchemy.orm import relationship
from .database import Base
from datetime import datetime
class User(Base):
    __tablename__='users'
    id=Column(Integer, primary_key=True, index=True)
    name=Column(String, nullable=False)
    email=Column(String, unique=True, index=True, nullable=False)
    password_hash=Column(String, nullable=False)
    budget=Column(Float, default=50000)
    phone=Column(String, default='')
    designation=Column(String, default='')
    department=Column(String, default='')
    company_name=Column(String, default='')
    company_email=Column(String, default='')
    company_phone=Column(String, default='')
    company_website=Column(String, default='')
    industry=Column(String, default='')
    company_size=Column(String, default='')
    company_country=Column(String, default='India')
    company_id=Column(String, unique=True, index=True, nullable=True)
    role=Column(String, default='user')
    created_at=Column(DateTime, default=datetime.utcnow)
    records=relationship('BillingRecord', back_populates='owner')
class BillingRecord(Base):
    __tablename__='billing_records'
    id=Column(Integer, primary_key=True, index=True)
    user_id=Column(Integer, ForeignKey('users.id'), index=True)
    date=Column(Date, nullable=False)
    provider=Column(String, default='Other')
    service=Column(String, nullable=False)
    usage=Column(Float, default=0)
    cost=Column(Float, nullable=False)
    currency=Column(String, default='INR')
    owner=relationship('User', back_populates='records')
class BillingUpload(Base):
    __tablename__='billing_uploads'
    __table_args__=(UniqueConstraint('user_id', 'fingerprint', name='uq_billing_upload_user_fingerprint'),)
    id=Column(Integer, primary_key=True, index=True)
    user_id=Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    fingerprint=Column(String(64), nullable=False)
    filename=Column(String, nullable=False)
    rows_imported=Column(Integer, nullable=False)
    created_at=Column(DateTime, default=datetime.utcnow, nullable=False)
class Alert(Base):
    __tablename__='alerts'
    id=Column(Integer, primary_key=True)
    user_id=Column(Integer, ForeignKey('users.id'), index=True)
    title=Column(String)
    message=Column(String)
    severity=Column(String, default='info')
    is_read=Column(Boolean, default=False)
