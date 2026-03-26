# ============================================================
# FASTAPI BACKEND — ISO AUDIT AGENT
# File: main.py
# ============================================================
# WHAT THIS FILE DOES:
#   - Handles user login and registration
#   - Checks license keys (6-month expiry)
#   - Handles chat messages (with re-questioning engine)
#   - Generates documents
#   - All routes are explained with simple comments
# ============================================================
# HOW TO RUN:
#   pip install fastapi uvicorn sqlalchemy python-jose passlib stripe anthropic
#   uvicorn main:app --reload
#   Then open: http://localhost:8000/docs  ← interactive API tester!
# ============================================================

from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel           # For defining input/output shapes
from datetime import datetime, timedelta
from typing import Optional
import uuid
import hashlib
import os

# We will import our custom files
# from re_question_engine import check_and_rephrase
# from database import get_db, User, License, ChatHistory

app = FastAPI(
    title="ISO Audit Agent API",
    description="Backend for ISO 17025 / 17020 AI documentation agent",
    version="1.0.0"
)

# Allow the React frontend to talk to this backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "https://yourapp.com"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================
# DATA MODELS (Pydantic) — shapes of data we send/receive
# ============================================================

class RegisterRequest(BaseModel):
    name: str
    email: str
    password: str
    organization: str

class LoginRequest(BaseModel):
    email: str
    password: str

class QuizResultRequest(BaseModel):
    score: int           # e.g. 7
    total: int           # e.g. 10
    passed: bool

class ChatRequest(BaseModel):
    message: str
    standard: str        # "17025" or "17020"
    session_id: str      # unique ID for this conversation

class DocGenerateRequest(BaseModel):
    doc_type: str        # e.g. "quality_manual", "calibration_sop"
    standard: str        # "17025" or "17020"
    fields: dict         # {"org_name": "XYZ Lab", "scope": "water testing"}
    output_format: str   # "docx", "pdf", "xlsx", "pptx"

class PaymentRequest(BaseModel):
    plan: str            # "single_17025", "single_17020", "both"
    email: str

# ============================================================
# HELPER: Verify license token from request header
# ============================================================

def verify_license(authorization: str = Header(...)):
    """
    Every protected endpoint calls this function.
    The frontend sends: Authorization: Bearer <license_key>
    We check:
      1. Is the key valid?
      2. Has it expired? (6 months)
      3. Has the user passed the quiz?
    """
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing license key")

    key = authorization.replace("Bearer ", "")

    # TODO: Look up key in database
    # license = db.query(License).filter(License.key == key).first()
    # if not license:
    #     raise HTTPException(status_code=401, detail="Invalid license key")
    # if license.expires_at < datetime.utcnow():
    #     raise HTTPException(status_code=403, detail="License expired. Please renew.")
    # if not license.quiz_passed:
    #     raise HTTPException(status_code=403, detail="Please complete the onboarding quiz first.")
    # return license

    # For now (development) — accept any key
    return {"user_id": "dev_user", "standard": "17025", "valid": True}

# ============================================================
# ROUTE 1: Health check — just to confirm server is running
# ============================================================

@app.get("/")
def health_check():
    return {"status": "running", "version": "1.0.0"}

# ============================================================
# ROUTE 2: Register new user
# POST /auth/register
# ============================================================

@app.post("/auth/register")
def register(data: RegisterRequest):
    """
    Creates a new user account.
    Steps:
      1. Check email not already used
      2. Hash the password (never store plain text!)
      3. Save user to database
      4. Send welcome email
      5. Return user ID
    """
    # Hash password — NEVER store plain text passwords
    hashed_pw = hashlib.sha256(data.password.encode()).hexdigest()

    # TODO: Save to database
    # new_user = User(
    #     id=str(uuid.uuid4()),
    #     name=data.name,
    #     email=data.email,
    #     password_hash=hashed_pw,
    #     organization=data.organization,
    #     quiz_passed=False,
    #     created_at=datetime.utcnow()
    # )
    # db.add(new_user); db.commit()

    return {
        "message": "Account created. Please complete the onboarding quiz to access the agent.",
        "user_id": str(uuid.uuid4()),   # temporary placeholder
        "next_step": "complete_quiz"
    }

# ============================================================
# ROUTE 3: Login
# POST /auth/login
# ============================================================

@app.post("/auth/login")
def login(data: LoginRequest):
    """
    Logs in existing user.
    Returns a license_key (like a session token) if valid.
    """
    # TODO: Check email + password against database
    # user = db.query(User).filter(User.email == data.email).first()
    # if not user or user.password_hash != hash(data.password):
    #     raise HTTPException(status_code=401, detail="Wrong email or password")

    # Generate session token (in production use JWT)
    token = str(uuid.uuid4())

    return {
        "token": token,
        "user_name": "Demo User",
        "quiz_passed": True,
        "license_valid": True,
        "license_expires": (datetime.utcnow() + timedelta(days=180)).isoformat(),
        "standard": "17025"   # the standard they subscribed to
    }

# ============================================================
# ROUTE 4: Submit quiz result
# POST /quiz/submit
# ============================================================

@app.post("/quiz/submit")
def submit_quiz(data: QuizResultRequest, license=Depends(verify_license)):
    """
    After the user completes the onboarding quiz, we record the result.
    If they pass (6/10), we mark their account as quiz_passed = True.
    This unlocks the agent.
    """
    if data.passed and data.score >= 6:
        # TODO: Update database
        # db.query(User).filter(User.id == license["user_id"]).update({"quiz_passed": True})
        return {
            "status": "passed",
            "message": "Quiz passed! Full agent access is now unlocked.",
            "score": data.score,
            "access_granted": True
        }
    else:
        return {
            "status": "failed",
            "message": f"Score {data.score}/{data.total}. You need 6 to pass. Please retry after 1 hour.",
            "score": data.score,
            "access_granted": False,
            "retry_after_hours": 1
        }

# ============================================================
# ROUTE 5: MAIN CHAT — talk to the AI agent
# POST /chat
# ============================================================

@app.post("/chat")
def chat(data: ChatRequest, license=Depends(verify_license)):
    """
    This is the main route the frontend uses when user sends a message.

    Steps:
      1. Check the re-questioning engine — is the question clear?
      2. If not clear — return a clarification question (do NOT call AI)
      3. If clear — call the AI (Claude or Ollama) with the right context
      4. Save the conversation to history
      5. Return the reply
    """

    # STEP 1: Check if we need to ask the user to clarify
    # from re_question_engine import check_and_rephrase
    # check = check_and_rephrase(data.message, data.standard)

    # Simulated check for now:
    check = {"needs_clarification": False}

    if check["needs_clarification"]:
        # Return the clarifying question — don't call AI, saves money!
        return {
            "reply": check["clarification_question"],
            "type": "clarification",
            "session_id": data.session_id
        }

    # STEP 2: Build the system prompt for the AI
    system_prompt = f"""
You are an expert ISO accreditation documentation consultant.
The user is working with {data.standard} standard.
Standard context:
  - ISO 17025 = Testing and Calibration Laboratories
  - ISO 17020 = Inspection Bodies (NDT, electrical, structural inspection)

Rules:
  1. Only answer questions relevant to {data.standard}
  2. If asked about the other standard, politely redirect
  3. Always cite the specific clause number when answering
  4. If generating a document, produce a complete professional draft
  5. Keep answers practical and audit-ready for NABL accreditation in India
"""

    # STEP 3: Call the AI (Claude API)
    # In Phase 1 we use Claude. In Phase 2 we add Ollama for offline.
    #
    # import anthropic
    # client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    # response = client.messages.create(
    #     model="claude-sonnet-4-20250514",
    #     max_tokens=1500,
    #     system=system_prompt,
    #     messages=[{"role": "user", "content": data.message}]
    # )
    # reply = response.content[0].text

    # Placeholder for development:
    reply = f"[AI response for '{data.message}' in {data.standard} mode — connect API key to activate]"

    # STEP 4: Save to chat history (for context in next message)
    # db.add(ChatHistory(session_id=data.session_id, role="user", content=data.message))
    # db.add(ChatHistory(session_id=data.session_id, role="assistant", content=reply))

    return {
        "reply": reply,
        "type": "answer",
        "session_id": data.session_id
    }

# ============================================================
# ROUTE 6: Generate a document
# POST /document/generate
# ============================================================

@app.post("/document/generate")
def generate_document(data: DocGenerateRequest, license=Depends(verify_license)):
    """
    Takes the form fields from the frontend and generates a full document.
    Uses the AI to write the content, then converts to the requested format.

    Output formats: docx, pdf, xlsx, pptx
    """
    # Build a detailed prompt from the form fields
    fields_text = "\n".join([f"  - {k}: {v}" for k, v in data.fields.items()])

    prompt = f"""
Generate a complete, professional, audit-ready "{data.doc_type}" document
for {data.standard} standard.

Organization details:
{fields_text}

Requirements:
  - Include all mandatory sections per {data.standard}
  - Use proper document numbering and revision control
  - Include clause references throughout
  - Make it ready for NABL audit submission
  - Professional language, no placeholders left blank
"""

    # TODO: Call AI, then convert to requested format
    # content = call_ai(prompt)
    # file_path = convert_to_format(content, data.output_format)
    # return FileResponse(file_path)

    return {
        "status": "generated",
        "doc_type": data.doc_type,
        "standard": data.standard,
        "format": data.output_format,
        "message": "Document generation endpoint ready. Connect AI API key to activate."
    }

# ============================================================
# ROUTE 7: License status check
# GET /license/status
# ============================================================

@app.get("/license/status")
def license_status(license=Depends(verify_license)):
    """
    Frontend calls this on every login to check:
      - Is the license still valid?
      - How many days are left?
      - Should we show a renewal warning?
    """
    # TODO: Get from database
    expires = datetime.utcnow() + timedelta(days=143)   # example
    days_left = (expires - datetime.utcnow()).days

    return {
        "valid": True,
        "expires_at": expires.isoformat(),
        "days_left": days_left,
        "warn_renewal": days_left <= 30,   # Show warning if ≤ 30 days left
        "standard": license.get("standard", "17025"),
        "quiz_passed": True
    }

# ============================================================
# ROUTE 8: Create payment / subscription
# POST /payment/create
# ============================================================

@app.post("/payment/create")
def create_payment(data: PaymentRequest):
    """
    Creates a Stripe payment session.
    After payment, Stripe calls our webhook (/payment/webhook)
    which generates the license key and emails it to the user.

    Pricing:
      single_17025  = ₹4,999 / 6 months
      single_17020  = ₹4,999 / 6 months
      both          = ₹7,999 / 6 months
    """
    PRICES = {
        "single_17025": 499900,   # Amount in paise (₹4,999)
        "single_17020": 499900,
        "both": 799900
    }

    amount = PRICES.get(data.plan)
    if not amount:
        raise HTTPException(status_code=400, detail="Invalid plan")

    # TODO: Use Stripe SDK
    # import stripe
    # stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
    # session = stripe.checkout.Session.create(
    #     payment_method_types=["card"],
    #     line_items=[{"price_data": {"currency": "inr", "unit_amount": amount,
    #                  "product_data": {"name": f"ISO Agent — {data.plan}"}},
    #                  "quantity": 1}],
    #     mode="payment",
    #     success_url="https://yourapp.com/success",
    #     cancel_url="https://yourapp.com/cancel",
    #     customer_email=data.email,
    # )
    # return {"checkout_url": session.url}

    return {
        "message": "Payment route ready. Add Stripe API key to activate.",
        "plan": data.plan,
        "amount_inr": amount / 100
    }

# ============================================================
# ROUTE 9: Stripe webhook — called by Stripe after payment
# POST /payment/webhook
# ============================================================

@app.post("/payment/webhook")
async def payment_webhook(request):
    """
    Stripe calls this automatically after a successful payment.
    We:
      1. Verify the request is genuinely from Stripe
      2. Generate a unique license key
      3. Set expiry = today + 180 days
      4. Email the key to the user
    """
    # TODO: Verify Stripe signature and process
    # payload = await request.body()
    # sig = request.headers.get("stripe-signature")
    # event = stripe.Webhook.construct_event(payload, sig, os.getenv("STRIPE_WEBHOOK_SECRET"))
    # if event["type"] == "checkout.session.completed":
    #     session = event["data"]["object"]
    #     license_key = str(uuid.uuid4())
    #     expiry = datetime.utcnow() + timedelta(days=180)
    #     # Save to DB, send email
    return {"received": True}

# ============================================================
# ROUTE 10: Audit readiness score
# POST /audit/score
# ============================================================

@app.post("/audit/score")
def audit_score(answers: dict, license=Depends(verify_license)):
    """
    User answers 30 Yes/No questions about their lab.
    We calculate a percentage score and identify gaps.

    Example questions:
      - Do you have a signed Quality Manual? (yes/no)
      - Is your IMTE register up to date? (yes/no)
      - Has an internal audit been done in the last 12 months? (yes/no)
    """
    yes_count = sum(1 for v in answers.values() if v is True)
    total = len(answers)
    score_pct = round((yes_count / total) * 100) if total > 0 else 0

    gaps = [q for q, v in answers.items() if v is False]

    return {
        "score_percent": score_pct,
        "ready": score_pct >= 80,
        "gaps": gaps,
        "message": f"Your lab is {score_pct}% audit-ready. {len(gaps)} areas need attention."
    }

# ============================================================
# TO START THE SERVER:
#   uvicorn main:app --reload --port 8000
#
# TO TEST IN BROWSER:
#   http://localhost:8000/docs   ← Swagger UI, test all routes!
# ============================================================
