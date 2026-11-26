from fastapi import FastAPI, Depends, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, EmailStr
import base64, hashlib, hmac, json, secrets
from datetime import date, datetime, timedelta
from math import isfinite
import pandas as pd, io, os
from .database import Base, engine, get_db
from .models import User, BillingRecord, BillingUpload

Base.metadata.create_all(bind=engine)
app=FastAPI(title='CostCutter AI API', version='1.0.0', description='Cloud cost analytics and advisory platform')
app.add_middleware(CORSMiddleware, allow_origin_regex=r'https?://(localhost|127\.0\.0\.1)(:\d+)?', allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
SECRET=os.getenv('JWT_SECRET','local-development-secret-change-before-deployment')

class Register(BaseModel): name:str; email:EmailStr; password:str
class Login(BaseModel): email:EmailStr; password:str
class Budget(BaseModel): amount:float
class Chat(BaseModel): question:str

# Password hashing and signed session tokens use Python's standard library.
# This avoids platform-specific bcrypt/passlib installation failures on Windows/Python 3.13+.
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 310_000)
    return 'pbkdf2_sha256$310000$' + base64.urlsafe_b64encode(salt).decode() + '$' + base64.urlsafe_b64encode(digest).decode()

def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt_text, digest_text = stored.split('$', 3)
        if scheme != 'pbkdf2_sha256':
            # Optional legacy verification for accounts created by the previous bcrypt build.
            try:
                from passlib.context import CryptContext
                return CryptContext(schemes=['bcrypt'], deprecated='auto').verify(password, stored)
            except Exception:
                return False
        salt = base64.urlsafe_b64decode(salt_text.encode())
        expected = base64.urlsafe_b64decode(digest_text.encode())
        actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, int(rounds))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')

def token(user):
    now = int(datetime.utcnow().timestamp())
    header = _b64(json.dumps({'alg':'HS256','typ':'JWT'}, separators=(',',':')).encode())
    payload = _b64(json.dumps({'sub':str(user.id),'iat':now,'exp':now+43200}, separators=(',',':')).encode())
    body = header + '.' + payload
    signature = _b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
    return body + '.' + signature

from fastapi import Header
def auth(authorization:str=Header(default=''), db:Session=Depends(get_db)):
    if not authorization.startswith('Bearer '):
        raise HTTPException(401,'Missing bearer token. Please sign in again.')
    try:
        parts = authorization[7:].split('.')
        if len(parts) != 3: raise ValueError('Malformed token')
        body = parts[0] + '.' + parts[1]
        expected = _b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, parts[2]): raise ValueError('Invalid signature')
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
        if int(payload['exp']) < int(datetime.utcnow().timestamp()): raise ValueError('Expired token')
        uid = int(payload['sub'])
    except Exception:
        raise HTTPException(401,'Invalid or expired session. Please sign in again.')
    user=db.query(User).filter(User.id==uid).first()
    if not user: raise HTTPException(401,'Account not found. Please create an account.')
    return user
@app.get('/api/health')
def health(): return {'status':'ok','service':'CostCutter AI'}
@app.post('/api/auth/register')
def register(data:Register,db:Session=Depends(get_db)):
    if len(data.password)<8: raise HTTPException(400,'Password must contain at least 8 characters')
    if db.query(User).filter(User.email==data.email).first(): raise HTTPException(409,'Email already registered')
    u=User(name=data.name,email=data.email,password_hash=hash_password(data.password)); db.add(u); db.commit(); db.refresh(u)
    return {'token':token(u),'user':{'id':u.id,'name':u.name,'email':u.email,'budget':u.budget}}
@app.post('/api/auth/login')
def login(data:Login,db:Session=Depends(get_db)):
    u=db.query(User).filter(User.email==data.email).first()
    if not u or not verify_password(data.password,u.password_hash): raise HTTPException(401,'Incorrect email or password')
    return {'token':token(u),'user':{'id':u.id,'name':u.name,'email':u.email,'budget':u.budget}}
@app.get('/api/me')
def me(u:User=Depends(auth)): return {'id':u.id,'name':u.name,'email':u.email,'budget':u.budget}

def records(db,u):
    return db.query(BillingRecord).filter(BillingRecord.user_id==u.id).order_by(BillingRecord.date, BillingRecord.id).all()

def current_month_spend(db, u, today=None):
    current = today or date.today()
    return sum(
        row.cost for row in records(db, u)
        if row.date.year == current.year and row.date.month == current.month
    )

@app.post('/api/billing/upload')
async def upload(file:UploadFile=File(...),u:User=Depends(auth),db:Session=Depends(get_db)):
    if not (file.filename or '').lower().endswith('.csv'): raise HTTPException(400,'Upload a CSV file')
    raw=await file.read()
    if len(raw)>10*1024*1024: raise HTTPException(413,'File exceeds 10 MB limit')
    try:
        df=pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
        df.columns=[str(c).strip().lower().replace(' ','_') for c in df.columns]
    except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as e:
        raise HTTPException(400,f'Could not read CSV: {e}')
    if df.empty: raise HTTPException(400,'CSV contains no billing rows')
    aliases={'date':['date','usage_date','billing_date'],'service':['service','service_name','product','product_name'],'cost':['cost','amount','unblended_cost','total_cost'],'provider':['provider','cloud','cloud_provider'],'usage':['usage','usage_quantity']}
    mapped={}
    for target,opts in aliases.items():
        for opt in opts:
            if opt in df.columns: mapped[target]=opt; break
    missing=[x for x in ['date','service','cost'] if x not in mapped]
    if missing: raise HTTPException(400,{'message':'Missing required columns','required':['date','service','cost'],'missing':missing,'found':list(df.columns)})
    parsed=[]
    errors=[]
    missing_values={'','na','n/a','nan','null','none'}
    dates=pd.to_datetime(df[mapped['date']].str.strip(),errors='coerce')
    costs=pd.to_numeric(df[mapped['cost']].str.strip(),errors='coerce')
    usages=pd.to_numeric(
        df[mapped['usage']].str.strip().map(lambda value:'0' if value.casefold() in missing_values else value),
        errors='coerce'
    ) if 'usage' in mapped else None
    for index,(_,row) in enumerate(df.iterrows()):
        line=index+2
        service=row[mapped['service']].strip()
        cost=costs.iloc[index]
        billing_date=dates.iloc[index]
        issues=[]
        if row[mapped['date']].strip().casefold() in missing_values or pd.isna(billing_date): issues.append('invalid or missing date')
        if service.casefold() in missing_values: issues.append('missing service')
        if row[mapped['cost']].strip().casefold() in missing_values or pd.isna(cost) or not isfinite(float(cost)) or float(cost)<0: issues.append('invalid or missing cost')
        usage=0.0 if usages is None else usages.iloc[index]
        if pd.isna(usage) or not isfinite(float(usage)): issues.append('invalid usage')
        if issues:
            errors.append(f"row {line}: {', '.join(issues)}")
            continue
        provider=row[mapped['provider']].strip() if 'provider' in mapped else ''
        if provider.casefold() in missing_values: provider=''
        parsed.append({
            'date':billing_date.date(),
            'provider':provider or 'Other',
            'service':service,
            'usage':float(usage),
            'cost':float(cost),
        })
    if errors:
        shown='; '.join(errors[:10])
        more=f'; and {len(errors)-10} more invalid row(s)' if len(errors)>10 else ''
        raise HTTPException(400,f'CSV validation failed: {shown}{more}')
    if not parsed: raise HTTPException(400,'No valid billing rows found after validation')

    canonical=sorted((r['date'].isoformat(),r['provider'],r['service'],r['usage'],r['cost']) for r in parsed)
    fingerprint=hashlib.sha256(json.dumps(canonical,separators=(',',':'),ensure_ascii=False).encode('utf-8')).hexdigest()
    if db.query(BillingUpload).filter_by(user_id=u.id,fingerprint=fingerprint).first():
        return {'message':'This billing file was already imported','imported_rows':0,'rows_in_file':len(parsed),'duplicate_upload':True,'columns_mapped':mapped}

    existing_counts={}
    for existing in records(db,u):
        signature=(existing.date.isoformat(),existing.provider or 'Other',existing.service.strip(),float(existing.usage or 0),float(existing.cost))
        existing_counts[signature]=existing_counts.get(signature,0)+1
    new_records=[]
    for row in parsed:
        signature=(row['date'].isoformat(),row['provider'],row['service'],row['usage'],row['cost'])
        if existing_counts.get(signature,0):
            existing_counts[signature]-=1
        else:
            new_records.append(row)

    skipped_rows=len(parsed)-len(new_records)
    db.add(BillingUpload(user_id=u.id,fingerprint=fingerprint,filename=(file.filename or 'billing.csv')[:255],rows_imported=len(new_records)))
    db.add_all(BillingRecord(user_id=u.id,date=r['date'],provider=r['provider'],service=r['service'],usage=r['usage'],cost=r['cost'],currency='INR') for r in new_records)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.query(BillingUpload).filter_by(user_id=u.id,fingerprint=fingerprint).first():
            return {'message':'This billing file was already imported','imported_rows':0,'rows_in_file':len(parsed),'duplicate_upload':True,'columns_mapped':mapped}
        raise
    message='Billing data imported' if new_records else 'No new billing rows found; existing records were kept'
    return {'message':message,'imported_rows':len(new_records),'skipped_rows':skipped_rows,'duplicate_upload':False,'columns_mapped':mapped}
@app.get('/api/dashboard')
def dashboard(u:User=Depends(auth),db:Session=Depends(get_db)):
    rs=records(db,u); total=sum(x.cost for x in rs); by={}
    for r in rs: by[r.service]=by.get(r.service,0)+r.cost
    months={}
    for r in rs:
        k=r.date.strftime('%Y-%m'); months[k]=months.get(k,0)+r.cost
    ordered=sorted(months.items())[-6:]
    current=date.today()
    current_key=current.strftime('%Y-%m')
    previous_key=(current.replace(day=1)-timedelta(days=1)).strftime('%Y-%m')
    current_total=months.get(current_key,0)
    previous_total=months.get(previous_key,0)
    return {'total_spend':round(total,2),'current_month':current_key,'current_month_spend':round(current_total,2),'record_count':len(rs),'service_count':len(by),'budget':u.budget,'budget_used_pct':round(current_total/u.budget*100,1) if u.budget else 0,'month_change_pct':round((current_total-previous_total)/previous_total*100,1) if previous_total else 0,'services':[{'service':k,'cost':round(v,2)} for k,v in sorted(by.items(),key=lambda x:-x[1])],'monthly':[{'month':k,'cost':round(v,2)} for k,v in ordered]}
@app.get('/api/billing/records')
def billing_records(u:User=Depends(auth),db:Session=Depends(get_db)):
    return [{'id':r.id,'date':r.date.isoformat(),'provider':r.provider,'service':r.service,'usage':r.usage,'cost':r.cost,'currency':r.currency} for r in reversed(records(db,u))]
@app.put('/api/budget')
def set_budget(data:Budget,u:User=Depends(auth),db:Session=Depends(get_db)):
    if not isfinite(data.amount) or data.amount<=0: raise HTTPException(400,'Budget must be a finite amount greater than zero')
    u.budget=data.amount; db.commit()
    current_total=current_month_spend(db,u)
    return {'budget':u.budget,'current_month_spend':round(current_total,2),'budget_used_pct':round(current_total/u.budget*100,1)}
@app.get('/api/insights')
def insights(u:User=Depends(auth),db:Session=Depends(get_db)):
    rs=records(db,u); services={}
    for r in rs: services[r.service]=services.get(r.service,0)+r.cost
    anomalies=[]; recs=[]
    for name,total in services.items():
        vals=[r.cost for r in rs if r.service==name]
        if len(vals)>=4:
            avg=sum(vals)/len(vals); latest=vals[-1]
            if latest>avg*1.8: anomalies.append({'service':name,'latest_charge':round(latest,2),'average_charge':round(avg,2),'message':'Latest charge is more than 80% above this service average.'})
        share=total/sum(services.values())*100 if sum(services.values()) else 0
        if share>=25: recs.append({'title':f'Review {name} spending','priority':'high','potential_saving_pct':'5–15% (indicative)','detail':f'{name} represents {share:.1f}% of imported spend. Review usage patterns, commitments and idle resources in your cloud console.'})
    if not recs: recs=[{'title':'Start with your top cost drivers','priority':'medium','potential_saving_pct':'Not estimated','detail':'Import at least one month of detailed billing data to identify meaningful optimization opportunities.'}]
    return {'anomalies':anomalies,'recommendations':recs,'note':'Anomaly flags are indicators, not proof of billing errors. Savings ranges are indicative, not guaranteed.'}
@app.get('/api/forecast')
def forecast(u:User=Depends(auth),db:Session=Depends(get_db)):
    rs=records(db,u); months={}
    for r in rs:
        k=r.date.strftime('%Y-%m'); months[k]=months.get(k,0)+r.cost
    vals=[v for _,v in sorted(months.items())]
    if len(vals)<2: return {'available':False,'message':'Import at least two different billing months to generate a simple forecast.'}
    # Linear trend; deliberately labeled indicative.
    import numpy as np
    x=np.arange(len(vals)); slope,intercept=np.polyfit(x,vals,1); pred=max(0,float(slope*len(vals)+intercept))
    return {'available':True,'next_month_estimate':round(pred,2),'history':[{'month':k,'cost':round(v,2)} for k,v in sorted(months.items())],'method':'Linear trend on monthly totals','disclaimer':'Indicative estimate based on imported history; not a guaranteed cloud bill.'}
@app.get('/api/alerts')
def alerts(u:User=Depends(auth),db:Session=Depends(get_db)):
    total=current_month_spend(db,u); out=[]
    if total>=u.budget: out.append({'severity':'critical','title':'Budget exceeded','message':f'Imported spend ₹{total:,.2f} is at or above your ₹{u.budget:,.2f} budget.'})
    elif total>=u.budget*.8: out.append({'severity':'warning','title':'Approaching budget','message':f'You have used {total/u.budget*100:.1f}% of your configured budget.'})
    return out
@app.get('/api/reports/summary')
def report(u:User=Depends(auth),db:Session=Depends(get_db)):
    d=dashboard(u,db); i=insights(u,db); f=forecast(u,db)
    return {'generated_at':datetime.utcnow().isoformat()+'Z','dashboard':d,'insights':i,'forecast':f}


# --- CostCutter AI workspace features: profile, company, history, comparison, alerts, admin ---
from sqlalchemy import text

with engine.begin() as conn:
    cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)"))}
    additions = {
        "phone": "VARCHAR DEFAULT ''", "designation": "VARCHAR DEFAULT ''",
        "department": "VARCHAR DEFAULT ''", "company_name": "VARCHAR DEFAULT ''",
        "company_email": "VARCHAR DEFAULT ''", "company_phone": "VARCHAR DEFAULT ''",
        "company_website": "VARCHAR DEFAULT ''", "industry": "VARCHAR DEFAULT ''",
        "company_size": "VARCHAR DEFAULT ''", "company_country": "VARCHAR DEFAULT 'India'",
        "company_id": "VARCHAR", "role": "VARCHAR DEFAULT 'user'",
        "created_at": "DATETIME"
    }
    for col, sql_type in additions.items():
        if col not in cols:
            conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {sql_type}"))

class ProfilePayload(BaseModel):
    name: str
    phone: str = ""
    designation: str = ""
    department: str = ""

class CompanyPayload(BaseModel):
    company_name: str = ""
    company_email: str = ""
    company_phone: str = ""
    company_website: str = ""
    industry: str = ""
    company_size: str = ""
    company_country: str = "India"

def _profile(u):
    if not u.company_id:
        u.company_id = f"CCA-{u.id:06d}"
    return {
        "id": u.id, "name": u.name, "email": u.email, "budget": u.budget,
        "phone": getattr(u, "phone", "") or "",
        "designation": getattr(u, "designation", "") or "",
        "department": getattr(u, "department", "") or "",
        "company_name": getattr(u, "company_name", "") or "",
        "company_email": getattr(u, "company_email", "") or "",
        "company_phone": getattr(u, "company_phone", "") or "",
        "company_website": getattr(u, "company_website", "") or "",
        "industry": getattr(u, "industry", "") or "",
        "company_size": getattr(u, "company_size", "") or "",
        "company_country": getattr(u, "company_country", "India") or "India",
        "company_id": u.company_id,
        "role": getattr(u, "role", "user") or "user",
        "created_at": str(getattr(u, "created_at", "") or "")
    }

@app.get("/api/profile")
def read_profile(u: User = Depends(auth), db: Session = Depends(get_db)):
    if not u.company_id:
        u.company_id = f"CCA-{u.id:06d}"
        db.commit()
    return _profile(u)

@app.put("/api/profile")
def write_profile(data: ProfilePayload, u: User = Depends(auth), db: Session = Depends(get_db)):
    u.name = data.name.strip()
    u.phone = data.phone.strip()
    u.designation = data.designation.strip()
    u.department = data.department.strip()
    db.commit()
    return _profile(u)

@app.get("/api/company")
def read_company(u: User = Depends(auth), db: Session = Depends(get_db)):
    return _profile(u)

@app.put("/api/company")
def write_company(data: CompanyPayload, u: User = Depends(auth), db: Session = Depends(get_db)):
    for key, value in data.model_dump().items():
        setattr(u, key, value.strip())
    if not u.company_id:
        u.company_id = f"CCA-{u.id:06d}"
    db.commit()
    return _profile(u)

@app.get("/api/history")
def billing_history(u: User = Depends(auth), db: Session = Depends(get_db)):
    rows = records(db, u)
    groups = {}
    for r in rows:
        key = r.date.strftime("%Y-%m")
        g = groups.setdefault(key, {"month": key, "records": 0, "total": 0.0, "providers": set()})
        g["records"] += 1
        g["total"] += r.cost
        g["providers"].add(r.provider or "Other")
    return [{"month": k, "records": v["records"], "total": round(v["total"], 2),
             "providers": sorted(v["providers"])} for k, v in sorted(groups.items(), reverse=True)]

@app.get("/api/providers")
def provider_comparison(u: User = Depends(auth), db: Session = Depends(get_db)):
    totals = {}
    for r in records(db, u):
        provider = r.provider or "Other"
        g = totals.setdefault(provider, {"provider": provider, "total": 0.0, "records": 0, "services": set()})
        g["total"] += r.cost
        g["records"] += 1
        g["services"].add(r.service)
    return [{"provider": k, "total": round(v["total"], 2), "records": v["records"], "services": len(v["services"])}
            for k, v in sorted(totals.items())]

@app.get("/api/notifications")
def get_notifications(u: User = Depends(auth), db: Session = Depends(get_db)):
    total = current_month_spend(db, u)
    items = []
    if total >= u.budget:
        items.append({"id": "budget-critical", "severity": "critical", "title": "Budget exceeded",
                      "message": f"Imported spend ₹{total:,.2f} is at or above budget ₹{u.budget:,.2f}."})
    elif u.budget and total >= u.budget * .8:
        items.append({"id": "budget-warning", "severity": "warning", "title": "Approaching budget",
                      "message": f"You have used {total/u.budget*100:.1f}% of your configured budget."})
    if not items:
        items.append({"id": "welcome", "severity": "info", "title": "Workspace ready",
                      "message": "Upload billing data to activate budget and cost insight notifications."})
    return items

@app.get("/api/admin/overview")
def admin_overview(u: User = Depends(auth), db: Session = Depends(get_db)):
    if getattr(u, "role", "user") != "admin":
        raise HTTPException(403, "Admin access is restricted to administrator accounts.")
    return {"users": db.query(User).count(), "billing_records": db.query(BillingRecord).count(),
            "companies": db.query(User.company_id).filter(User.company_name != "").distinct().count(),
            "role": u.role}

@app.post("/api/advisor/chat")
def advisor_chat(data: Chat, u: User = Depends(auth), db: Session = Depends(get_db)):
    q = data.question.strip().lower()
    rs = records(db, u)
    total = sum(r.cost for r in rs)
    services = {}
    providers = {}
    for r in rs:
        services[r.service] = services.get(r.service, 0) + r.cost
        providers[r.provider or "Other"] = providers.get(r.provider or "Other", 0) + r.cost
    top = sorted(services.items(), key=lambda x: x[1], reverse=True)[:3]
    greetings = {
        "hi": "Hello! 👋 I’m your CostCutter AI advisor. Ask me about cloud costs, budgets, providers or savings.",
        "hello": "Hey! Welcome to CostCutter AI. How can I help with your cloud costs today?",
        "hey": "Hey there! What would you like to explore in your cloud spending?",
        "how are you": "I’m doing well, thanks! Ready to help you understand your cloud costs. 😊",
        "thank you": "You’re very welcome! I’m here whenever you need a hand.",
        "thanks": "Happy to help! Would you like to explore your budget or top cost drivers?"
    }
    if q in greetings:
        answer = greetings[q]
    elif not rs:
        answer = "I don’t have billing data for your workspace yet. Upload a CSV with date, service and cost columns, then ask me about your spending."
    elif any(k in q for k in ["highest", "top service", "expensive", "costliest", "most spend"]):
        answer = "Your top cost drivers are " + "; ".join(f"{name}: ₹{value:,.2f}" for name, value in top) + ". Start by reviewing utilization and idle resources with their owners."
    elif "budget" in q:
        month_total = current_month_spend(db, u)
        pct = month_total / u.budget * 100 if u.budget else 0
        answer = f"Your monthly budget is ₹{u.budget:,.2f}. Current-month spend is ₹{month_total:,.2f} ({pct:.1f}% of budget)."
    elif any(k in q for k in ["provider", "aws", "azure", "google", "gcp", "compare"]):
        answer = "Provider totals: " + "; ".join(f"{name}: ₹{value:,.2f}" for name, value in sorted(providers.items(), key=lambda x:x[1], reverse=True)) + ". These are based only on the records you uploaded."
    elif any(k in q for k in ["save", "saving", "optim", "reduce", "recommend"]):
        answer = "Prioritize these cost drivers: " + ", ".join(n for n, _ in top) + ". Check rightsizing, idle resources, storage lifecycle policies and commitment discounts. Validate changes with your cloud administrator."
    elif any(k in q for k in ["total", "spend", "bill", "cost"]):
        answer = f"Your imported billing total is ₹{total:,.2f} across {len(rs)} records and {len(services)} services."
    elif any(k in q for k in ["forecast", "next month", "predict"]):
        answer = "Use the Forecast section on your Overview/Reports page. The estimate is a simple trend based on your uploaded monthly totals."
    elif any(k in q for k in ["hello", "hi ", "hey"]):
        answer = "Hello! I can answer general questions and help explain your uploaded billing data. What would you like to know?"
    else:
        answer = f"I can help with your imported billing data. Your current total is ₹{total:,.2f}. Try asking: “What is my total spend?”, “Which service costs the most?”, “How much budget have I used?” or “How can I save?”"
    return {"answer": answer, "mode": "rule-based advisor using your uploaded data",
            "disclaimer": "This assistant is not an external LLM and does not connect to or modify cloud accounts."}
