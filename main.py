from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from typing import Optional
import resend
import os
import logging
from dotenv import load_dotenv
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("contact_api")

# Load environment variables
load_dotenv()

app = FastAPI(title="DCS Contact API")

# ---------- Rate Limiting ----------
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ---------- CORS ----------
raw_origins = os.getenv("ALLOWED_ORIGINS")
if raw_origins:
    ALLOWED_ORIGINS = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
else:
    ALLOWED_ORIGINS = ["http://localhost:3000", "http://localhost:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["POST", "GET", "OPTIONS"],
    allow_headers=["*"],
)

# ---------- Config & Validation ----------
resend.api_key = os.getenv("RESEND_API_KEY")
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL")
FROM_EMAIL = os.getenv("FROM_EMAIL")

# Validate required variables on startup
missing_vars = []
if not resend.api_key:
    missing_vars.append("RESEND_API_KEY")
if not RECEIVER_EMAIL:
    missing_vars.append("RECEIVER_EMAIL")
if not FROM_EMAIL:
    missing_vars.append("FROM_EMAIL")

if missing_vars:
    logger.error(f"Missing configuration: {', '.join(missing_vars)}")
    raise RuntimeError(f"Missing required environment variable(s): {', '.join(missing_vars)}")

# ---------- Schema ----------
class ContactForm(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    company: Optional[str] = None
    service: Optional[str] = None
    message: str

# ---------- Helpers ----------
def escape_html(text: Optional[str]) -> str:
    if not text:
        return ""
    return (
        text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#x27;")
    )

# ---------- Routes ----------
@app.get("/")
def root():
    return {"status": "healthy", "message": "Server is running"}

@app.post("/api/contact")
@limiter.limit("5/minute")
async def contact(request: Request, form: ContactForm):
    try:
        # Build premium HTML template for the email
        html_content = f"""
        <div style="font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; max-width: 600px; margin: 0 auto; padding: 25px; border: 1px solid #e2e8f0; border-radius: 12px; background-color: #ffffff; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);">
            <h2 style="color: #1e3a8a; border-bottom: 2px solid #3b82f6; padding-bottom: 12px; margin-top: 0; font-weight: 600;">New Contact Form Submission</h2>
            
            <table style="width: 100%; border-collapse: collapse; margin: 20px 0;">
                <tr style="background-color: #f8fafc;">
                    <td style="padding: 12px; font-weight: bold; color: #475569; border-bottom: 1px solid #f1f5f9; width: 30%;">Name</td>
                    <td style="padding: 12px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{escape_html(form.name)}</td>
                </tr>
                <tr>
                    <td style="padding: 12px; font-weight: bold; color: #475569; border-bottom: 1px solid #f1f5f9;">Email</td>
                    <td style="padding: 12px; border-bottom: 1px solid #f1f5f9;"><a href="mailto:{form.email}" style="color: #2563eb; text-decoration: none; font-weight: 500;">{escape_html(form.email)}</a></td>
                </tr>
                <tr style="background-color: #f8fafc;">
                    <td style="padding: 12px; font-weight: bold; color: #475569; border-bottom: 1px solid #f1f5f9;">Phone</td>
                    <td style="padding: 12px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{escape_html(form.phone) or '<em>N/A</em>'}</td>
                </tr>
                <tr>
                    <td style="padding: 12px; font-weight: bold; color: #475569; border-bottom: 1px solid #f1f5f9;">Company</td>
                    <td style="padding: 12px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{escape_html(form.company) or '<em>N/A</em>'}</td>
                </tr>
                <tr style="background-color: #f8fafc;">
                    <td style="padding: 12px; font-weight: bold; color: #475569; border-bottom: 1px solid #f1f5f9;">Service</td>
                    <td style="padding: 12px; color: #0f172a; border-bottom: 1px solid #f1f5f9;">{escape_html(form.service) or '<em>N/A</em>'}</td>
                </tr>
            </table>
            
            <div style="margin-top: 24px; padding: 20px; background-color: #f8fafc; border-left: 4px solid #3b82f6; border-radius: 6px;">
                <h4 style="margin-top: 0; margin-bottom: 10px; color: #1e3a8a; font-size: 15px; font-weight: 600;">Message Details</h4>
                <p style="white-space: pre-wrap; color: #334155; line-height: 1.6; margin: 0; font-size: 14px;">{escape_html(form.message)}</p>
            </div>
            
            <div style="margin-top: 30px; font-size: 12px; color: #94a3b8; text-align: center; border-top: 1px solid #e2e8f0; padding-top: 15px;">
                This email was sent automatically from your website's contact form.
            </div>
        </div>
        """

        params = {
            "from": FROM_EMAIL,
            "to": [RECEIVER_EMAIL],
            "reply_to": form.email,
            "subject": f"New inquiry from {form.name}" + (f" ({form.company})" if form.company else ""),
            "html": html_content,
        }

        email_response = resend.Emails.send(params)
        logger.info(f"Email sent successfully. ID: {email_response.get('id')}")
        return {"success": "Email sent successfully", "id": email_response.get("id")}

    except Exception as e:
        logger.error(f"Error occurred while sending email: {e}", exc_info=True)
        raise HTTPException(
            status_code=500, 
            detail="Failed to send email. Please try again later."
        ) from e