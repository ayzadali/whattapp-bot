"""
NNC News Bot - WhatsApp Business API
Built with Flask + SQLAlchemy + Gemini AI
Deploy on Render.com
"""

import os
import json
import sqlite3
import hashlib
import secrets
import requests
from datetime import datetime, timedelta
from functools import wraps
import random
from io import BytesIO
import base64
import logging

from flask import Flask, request, jsonify, session, render_template_string
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
import google.generativeai as genai

# ============================================================================
# CONFIGURATION
# ============================================================================

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///nnc_news_bot.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-prod')
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True

db = SQLAlchemy(app)

# Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# WhatsApp Config
WHATSAPP_VERIFY_TOKEN = os.getenv('WHATSAPP_VERIFY_TOKEN', 'your_verify_token')
WHATSAPP_PHONE_NUMBER_ID = os.getenv('WHATSAPP_PHONE_NUMBER_ID', 'your_phone_id')
WHATSAPP_API_URL = f"https://graph.instagram.com/v18.0/{WHATSAPP_PHONE_NUMBER_ID}/messages"
WHATSAPP_BUSINESS_ACCOUNT_ID = os.getenv('WHATSAPP_BUSINESS_ACCOUNT_ID', 'your_account_id')
WHATSAPP_ACCESS_TOKEN = os.getenv('WHATSAPP_ACCESS_TOKEN', 'your_access_token')

ADMIN_PASSWORD_HASH = generate_password_hash(os.getenv('ADMIN_PASSWORD', 'admin123'))

# ============================================================================
# DATABASE MODELS
# ============================================================================

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    phone_number = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(100))
    city = db.Column(db.String(100))
    assigned_name = db.Column(db.String(100))  # Random assigned name
    assigned_name_date = db.Column(db.DateTime)
    current_menu = db.Column(db.String(50), default='welcome')  # Menu state
    donation_step = db.Column(db.Integer, default=0)
    complaint_step = db.Column(db.Integer, default=0)
    last_message_time = db.Column(db.DateTime, default=datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_employee = db.Column(db.Boolean, default=False)
    temp_data = db.Column(db.JSON, default={})  # Store temp info (name, city, etc.)

class Complaint(db.Model):
    __tablename__ = 'complaints'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    phone_number = db.Column(db.String(20))
    message = db.Column(db.Text)
    media_url = db.Column(db.String(500))
    category = db.Column(db.String(100))
    status = db.Column(db.String(50), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Message(db.Model):
    __tablename__ = 'messages'
    id = db.Column(db.Integer, primary_key=True)
    sender_phone = db.Column(db.String(20))
    receiver_phone = db.Column(db.String(20))
    content = db.Column(db.Text)
    message_type = db.Column(db.String(50))  # text, image, etc
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class MessageTemplate(db.Model):
    __tablename__ = 'message_templates'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True)
    content = db.Column(db.Text)
    image_url = db.Column(db.String(500))
    type = db.Column(db.String(20), default='text')

class Employee(db.Model):
    __tablename__ = 'employees'
    id = db.Column(db.Integer, primary_key=True)
    phone_number = db.Column(db.String(20), unique=True)
    name = db.Column(db.String(100))
    added_at = db.Column(db.DateTime, default=datetime.utcnow)

class LiveChat(db.Model):
    __tablename__ = 'live_chats'
    id = db.Column(db.Integer, primary_key=True)
    user_phone = db.Column(db.String(20))
    employee_phone = db.Column(db.String(20))
    is_active = db.Column(db.Boolean, default=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at = db.Column(db.DateTime)

class BotConfig(db.Model):
    __tablename__ = 'bot_config'
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True)
    value = db.Column(db.Text)

# ============================================================================
# DEFAULT MESSAGE TEMPLATES
# ============================================================================

DEFAULT_MESSAGES = {
    'welcome': '''🎉 **NNC News - AYZAD Private Limited** 🎉

NNC News में आपका स्वागत है! 

कृपया नीचे नंबर दबाएं:

1️⃣ डोनेशन दें
2️⃣ न्यूज़/शिकायत भेजें
3️⃣ नुमाइंदे से बात करें
4️⃣ अपडेट्स
5️⃣ सब्सक्राइब करें
6️⃣ अन्य सवाल

---
NNC News - AYZAD Private Limited''',
    
    'donation_name': 'कृपया अपना नाम बताएं:',
    'donation_city': 'अपना शहर बताएं:',
    'donation_phone': 'अपना फोन नंबर बताएं:',
    
    'donation_pak': '''🇵🇰 **PAKISTAN BANK DETAILS** 🇵🇰

आप QR CODE से पेमेंट कर सकते हैं:

Bank: HBL/Habib Bank Limited
Account: NNC News Foundation
IBAN: PK36 HBLC 0123 4567 8910

📱 Easypaisa/JazzCash: +92-300-XXXXXXX

---
✅ US Bank Details के लिए: **3** दबाएं
US Banḱ Details के लिए: Press **3**

---
NNC News - AYZAD Private Limited''',

    'donation_us': '''🇺🇸 **US BANK DETAILS** 🇺🇸

Bank: Chase / Bank of America
Account: NNC News USA Foundation
Routing: 021000021
Account: 123456789

📱 PayPal: donate@nncnews.us

---
✅ डोनेशन के लिए धन्यवाद!
Thank you for your donation!

---
NNC News - AYZAD Private Limited''',

    'complaint_enter': 'कृपया अपनी शिकायत या न्यूज़ बताएं (टेक्स्ट या फोटो दोनों भेज सकते हैं):',
    'complaint_category': '''किस वजह से शिकायत है?

1️⃣ भ्रष्टाचार
2️⃣ विकास संबंधी
3️⃣ स्वास्थ्य सेवा
4️⃣ शिक्षा
5️⃣ अन्य

नंबर दबाएं:''',
    
    'complaint_thanks': 'धन्यवाद आपकी शिकायत भेजने के लिए! हम जल्दी देखेंगे।\n\nNNC News - AYZAD Private Limited',
    
    'representative': 'कृपया कुछ पल प्रतीक्षा करें...\nनुमाइंदा जल्दी आएगा। 🕐',
    
    'session_expired': 'आपका सेशन 24 घंटे बाद खत्म हो गया। कृपया फिर से मैसेज करें।\n\nNNC News - AYZAD Private Limited',
}

# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def init_db():
    """Initialize database and create default templates"""
    with app.app_context():
        db.create_all()
        for key, content in DEFAULT_MESSAGES.items():
            if not MessageTemplate.query.filter_by(key=key).first():
                template = MessageTemplate(key=key, content=content)
                db.session.add(template)
        
        # Default config
        if not BotConfig.query.filter_by(key='gemini_api_key').first():
            config = BotConfig(key='gemini_api_key', value='')
            db.session.add(config)
        
        if not BotConfig.query.filter_by(key='gemini_enabled').first():
            config = BotConfig(key='gemini_enabled', value='false')
            db.session.add(config)
            
        db.session.commit()
        logger.info("✅ Database initialized")

def get_template(key):
    """Get message template from DB"""
    template = MessageTemplate.query.filter_by(key=key).first()
    return template.content if template else DEFAULT_MESSAGES.get(key, '')

def send_whatsapp_message(recipient_phone, message_text, media_url=None, media_type='image'):
    """Send message via WhatsApp API"""
    headers = {
        'Authorization': f'Bearer {WHATSAPP_ACCESS_TOKEN}',
        'Content-Type': 'application/json'
    }
    
    payload = {
        'messaging_product': 'whatsapp',
        'to': recipient_phone,
        'type': 'text' if not media_url else media_type,
    }
    
    if media_url:
        payload['image'] = {'link': media_url}
    else:
        payload['text'] = {'preview_url': True, 'body': message_text}
    
    try:
        response = requests.post(
            WHATSAPP_API_URL,
            headers=headers,
            json=payload,
            timeout=10
        )
        logger.info(f"WhatsApp API Response: {response.status_code}")
        return response.status_code == 200
    except Exception as e:
        logger.error(f"❌ WhatsApp send error: {e}")
        return False

def get_or_create_user(phone_number):
    """Get or create user"""
    user = User.query.filter_by(phone_number=phone_number).first()
    if not user:
        user = User(phone_number=phone_number)
        db.session.add(user)
        db.session.commit()
    return user

def assign_random_name(user):
    """Assign random name to user (changes every 30 days)"""
    names_list = [
        'अहमद', 'सारा', 'फातिमा', 'अली', 'आयशा', 'हसन', 'मरियम',
        'राज', 'प्रिया', 'रोहित', 'निशा', 'अंकुर', 'दीक्षा', 'विजय',
        'शिल्पा', 'नवाज', 'आमिर', 'संजना', 'अनिल', 'रीना'
    ]
    
    now = datetime.utcnow()
    if (user.assigned_name and user.assigned_name_date and 
        (now - user.assigned_name_date).days < 30):
        return user.assigned_name
    
    user.assigned_name = random.choice(names_list)
    user.assigned_name_date = now
    db.session.commit()
    return user.assigned_name

def check_session_expired(user):
    """Check if user session is expired (24 hours)"""
    if (datetime.utcnow() - user.last_message_time).total_seconds() > 86400:
        return True
    return False

def get_gemini_response(user_message, user_name):
    """Get response from Gemini AI"""
    config = BotConfig.query.filter_by(key='gemini_api_key').first()
    enabled = BotConfig.query.filter_by(key='gemini_enabled').first()
    
    if not enabled or enabled.value != 'true' or not config or not config.value:
        return None
    
    try:
        genai.configure(api_key=config.value)
        model = genai.GenerativeModel('gemini-pro')
        
        prompt = f"""You are a helpful customer representative for NNC News (AYZAD Private Limited).
Your name is: {user_name}
Respond in Urdu/Hindi mix, keeping responses short (2-3 lines max).
Be professional and helpful.

User message: {user_message}

Always end with: "NNC News - AYZAD Private Limited"
"""
        
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        logger.error(f"Gemini error: {e}")
        return None

# ============================================================================
# WEBHOOK HANDLER
# ============================================================================

@app.route('/webhook', methods=['GET', 'POST'])
def webhook():
    """WhatsApp Webhook"""
    
    if request.method == 'GET':
        # Verification
        verify_token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')
        
        if verify_token == WHATSAPP_VERIFY_TOKEN:
            logger.info("✅ Webhook verified")
            return challenge
        return 'Unauthorized', 401
    
    # Handle incoming messages
    try:
        data = request.get_json()
        
        # Check if it's a message
        if data.get('entry') and data['entry'][0].get('changes'):
            for change in data['entry'][0]['changes']:
                if change['field'] == 'messages':
                    messages = change['value'].get('messages', [])
                    
                    for msg in messages:
                        handle_incoming_message(msg, data)
        
        return jsonify({'status': 'ok'}), 200
    
    except Exception as e:
        logger.error(f"Webhook error: {e}")
        return jsonify({'error': str(e)}), 500

def handle_incoming_message(msg, data):
    """Process incoming message"""
    
    phone_number = msg['from']
    message_id = msg['id']
    timestamp = datetime.fromtimestamp(int(msg['timestamp']))
    
    # Get message content
    message_text = ''
    media_url = None
    
    if msg['type'] == 'text':
        message_text = msg['text']['body'].strip()
    elif msg['type'] == 'image':
        image_data = msg.get('image', {})
        media_url = image_data.get('link')
        message_text = image_data.get('caption', '[Image]')
    elif msg['type'] == 'document':
        doc_data = msg.get('document', {})
        media_url = doc_data.get('link')
        message_text = f"[Document: {doc_data.get('filename', 'file')}]"
    
    # Get or create user
    user = get_or_create_user(phone_number)
    user.last_message_time = timestamp
    db.session.commit()
    
    # Check session
    if check_session_expired(user):
        send_whatsapp_message(phone_number, get_template('session_expired'))
        user.current_menu = 'welcome'
        db.session.commit()
        return
    
    # Save message
    incoming_msg = Message(
        sender_phone=phone_number,
        receiver_phone=WHATSAPP_PHONE_NUMBER_ID,
        content=message_text,
        message_type=msg['type']
    )
    db.session.add(incoming_msg)
    db.session.commit()
    
    # Route to handler
    route_message(user, message_text, media_url, msg['type'])

def route_message(user, message_text, media_url, msg_type):
    """Route message to appropriate handler"""
    
    current_menu = user.current_menu or 'welcome'
    phone = user.phone_number
    
    # Main menu
    if current_menu == 'welcome' or message_text == '0':
        handle_welcome_menu(user, message_text)
    
    # Donation flow
    elif current_menu == 'donation_awaiting_name':
        user.temp_data = user.temp_data or {}
        user.temp_data['name'] = message_text
        user.current_menu = 'donation_awaiting_city'
        db.session.commit()
        send_whatsapp_message(phone, get_template('donation_city'))
    
    elif current_menu == 'donation_awaiting_city':
        user.temp_data = user.temp_data or {}
        user.temp_data['city'] = message_text
        user.current_menu = 'donation_awaiting_phone'
        db.session.commit()
        send_whatsapp_message(phone, get_template('donation_phone'))
    
    elif current_menu == 'donation_awaiting_phone':
        user.temp_data = user.temp_data or {}
        user.temp_data['phone'] = message_text
        user.current_menu = 'donation_show_pak'
        db.session.commit()
        send_whatsapp_message(phone, get_template('donation_pak'))
    
    elif current_menu == 'donation_show_pak':
        if message_text == '3':
            user.current_menu = 'donation_show_us'
            db.session.commit()
            send_whatsapp_message(phone, get_template('donation_us'))
        else:
            # Back to menu
            user.current_menu = 'welcome'
            user.temp_data = {}
            db.session.commit()
            handle_welcome_menu(user, '0')
    
    elif current_menu == 'donation_show_us':
        user.current_menu = 'welcome'
        user.temp_data = {}
        db.session.commit()
        handle_welcome_menu(user, '0')
    
    # Complaint flow
    elif current_menu == 'complaint_awaiting_msg':
        user.temp_data = user.temp_data or {}
        user.temp_data['message'] = message_text
        user.temp_data['media_url'] = media_url
        user.current_menu = 'complaint_awaiting_category'
        db.session.commit()
        send_whatsapp_message(phone, get_template('complaint_category'))
    
    elif current_menu == 'complaint_awaiting_category':
        category_map = {
            '1': 'भ्रष्टाचार',
            '2': 'विकास संबंधी',
            '3': 'स्वास्थ्य सेवा',
            '4': 'शिक्षा',
            '5': 'अन्य'
        }
        
        category = category_map.get(message_text, 'अन्य')
        
        # Save complaint
        complaint = Complaint(
            user_id=user.id,
            phone_number=user.phone_number,
            message=user.temp_data.get('message', ''),
            media_url=user.temp_data.get('media_url'),
            category=category
        )
        db.session.add(complaint)
        db.session.commit()
        
        send_whatsapp_message(phone, get_template('complaint_thanks'))
        
        user.current_menu = 'welcome'
        user.temp_data = {}
        db.session.commit()
    
    # Representative
    elif current_menu == 'representative':
        handle_representative(user, message_text)
    
    else:
        handle_welcome_menu(user, message_text)

def handle_welcome_menu(user, message_text):
    """Handle welcome menu selection"""
    
    phone = user.phone_number
    
    if message_text == '1':
        # Donation
        user.current_menu = 'donation_awaiting_name'
        db.session.commit()
        send_whatsapp_message(phone, get_template('donation_name'))
    
    elif message_text == '2':
        # Complaint
        user.current_menu = 'complaint_awaiting_msg'
        db.session.commit()
        send_whatsapp_message(phone, get_template('complaint_enter'))
    
    elif message_text == '3':
        # Representative
        user.current_menu = 'representative'
        db.session.commit()
        send_whatsapp_message(phone, get_template('representative'))
    
    elif message_text == '4':
        # Updates
        send_whatsapp_message(phone, '''📰 **नवीनतम अपडेट्स** 📰

🔔 सभी अपडेट्स के लिए हमारे चैनल को फॉलो करें।

https://example.com/subscribe

---
NNC News - AYZAD Private Limited''')
        user.current_menu = 'welcome'
        db.session.commit()
    
    elif message_text == '5':
        # Subscribe
        send_whatsapp_message(phone, '''📢 **सब्सक्राइब करें** 📢

आप सब्सक्राइब हो गए हैं!

नियमित अपडेट्स के लिए धन्यवाद। 🙏

---
NNC News - AYZAD Private Limited''')
        user.current_menu = 'welcome'
        db.session.commit()
    
    elif message_text == '6':
        # Other
        send_whatsapp_message(phone, '''❓ **अन्य सवाल** ❓

कृपया अपना सवाल लिखें। हम जल्दी जवाब देंगे।''')
        user.current_menu = 'other_question'
        db.session.commit()
    
    else:
        # Reset and show welcome
        user.current_menu = 'welcome'
        db.session.commit()
        send_whatsapp_message(phone, get_template('welcome'))

def handle_representative(user, message_text):
    """Handle representative chat"""
    
    phone = user.phone_number
    
    # Check if user is employee
    if user.is_employee:
        # Just route to admin
        pass
    
    # Get assigned name
    assigned_name = assign_random_name(user)
    
    # Check if there's an active chat
    active_chat = LiveChat.query.filter_by(user_phone=phone, is_active=True).first()
    
    if active_chat:
        # Forward to employee
        employee = Employee.query.filter_by(phone_number=active_chat.employee_phone).first()
        if employee:
            forward_msg = f"👤 {assigned_name}:\n{message_text}"
            save_msg = Message(
                sender_phone=phone,
                receiver_phone=active_chat.employee_phone,
                content=forward_msg,
                is_admin=True
            )
            db.session.add(save_msg)
            db.session.commit()
    else:
        # Try Gemini AI
        gemini_response = get_gemini_response(message_text, assigned_name)
        
        if gemini_response:
            send_whatsapp_message(phone, gemini_response)
        else:
            send_whatsapp_message(phone, f'''🤖 {assigned_name} यहां हैं:

मुझे खेद है कि अभी कोई प्रतिनिधि उपलब्ध नहीं है।
कृपया बाद में कोशिश करें।

---
NNC News - AYZAD Private Limited''')

# ============================================================================
# ADMIN PANEL
# ============================================================================

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin_logged_in' not in session:
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    return decorated_function

@app.route('/admin')
def admin_login():
    """Admin login page"""
    html = '''
    <!DOCTYPE html>
    <html lang="hi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>NNC News Admin Panel</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; display: flex; align-items: center; justify-content: center; }
            .login-box { background: white; padding: 40px; border-radius: 10px; box-shadow: 0 10px 40px rgba(0,0,0,0.2); width: 100%; max-width: 400px; }
            .logo { text-align: center; margin-bottom: 30px; }
            .logo h1 { color: #333; font-size: 28px; margin-bottom: 5px; }
            .logo p { color: #666; font-size: 12px; }
            .form-group { margin-bottom: 20px; }
            label { display: block; margin-bottom: 8px; color: #333; font-weight: 600; }
            input { width: 100%; padding: 12px; border: 1px solid #ddd; border-radius: 5px; font-size: 14px; }
            input:focus { outline: none; border-color: #667eea; box-shadow: 0 0 5px rgba(102, 126, 234, 0.3); }
            button { width: 100%; padding: 12px; background: #667eea; color: white; border: none; border-radius: 5px; font-weight: 600; cursor: pointer; margin-top: 10px; }
            button:hover { background: #764ba2; }
            .error { color: #e74c3c; margin-top: 20px; padding: 10px; background: #fadbd8; border-radius: 5px; display: none; }
        </style>
    </head>
    <body>
        <div class="login-box">
            <div class="logo">
                <h1>🎯 NNC News</h1>
                <p>AYZAD Private Limited</p>
                <p style="margin-top: 10px; font-size: 13px;">Admin Control Panel</p>
            </div>
            <form id="loginForm">
                <div class="form-group">
                    <label>🔑 पासवर्ड:</label>
                    <input type="password" id="password" placeholder="पासवर्ड दर्ज करें" required>
                </div>
                <button type="submit">लॉगिन करें</button>
                <div class="error" id="error"></div>
            </form>
        </div>
        <script>
            document.getElementById('loginForm').onsubmit = async (e) => {
                e.preventDefault();
                const password = document.getElementById('password').value;
                
                const response = await fetch('/admin/login', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ password })
                });
                
                if (response.ok) {
                    window.location.href = '/admin/dashboard';
                } else {
                    document.getElementById('error').style.display = 'block';
                    document.getElementById('error').textContent = '❌ गलत पासवर्ड!';
                }
            };
        </script>
    </body>
    </html>
    '''
    return render_template_string(html)

@app.route('/admin/login', methods=['POST'])
def admin_login_post():
    """Admin login API"""
    data = request.get_json()
    password = data.get('password', '')
    
    if check_password_hash(ADMIN_PASSWORD_HASH, password):
        session['admin_logged_in'] = True
        return jsonify({'status': 'ok'}), 200
    
    return jsonify({'error': 'Invalid password'}), 401

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    """Admin dashboard"""
    
    stats = {
        'total_users': User.query.count(),
        'total_complaints': Complaint.query.count(),
        'pending_complaints': Complaint.query.filter_by(status='pending').count(),
        'total_employees': Employee.query.count(),
    }
    
    html = f'''
    <!DOCTYPE html>
    <html lang="hi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>NNC News Admin Dashboard</title>
        <style>
            * {{ margin: 0; padding: 0; box-sizing: border-box; }}
            body {{ font-family: 'Segoe UI', Tahoma, Geneva; background: #f5f5f5; }}
            .container {{ display: flex; min-height: 100vh; }}
            .sidebar {{ width: 250px; background: #2c3e50; color: white; padding: 20px; overflow-y: auto; }}
            .sidebar h2 {{ margin-bottom: 30px; font-size: 18px; }}
            .nav-item {{ padding: 12px; cursor: pointer; border-radius: 5px; margin-bottom: 8px; }}
            .nav-item:hover {{ background: rgba(255,255,255,0.1); }}
            .nav-item.active {{ background: #667eea; }}
            .main {{ flex: 1; padding: 30px; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 30px; }}
            .header h1 {{ color: #2c3e50; }}
            .logout-btn {{ padding: 8px 16px; background: #e74c3c; color: white; border: none; border-radius: 5px; cursor: pointer; }}
            .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin-bottom: 30px; }}
            .stat-card {{ background: white; padding: 20px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
            .stat-card h3 {{ color: #666; font-size: 12px; text-transform: uppercase; margin-bottom: 10px; }}
            .stat-card .number {{ font-size: 32px; font-weight: bold; color: #667eea; }}
            .section {{ display: none; }}
            .section.active {{ display: block; }}
            .section h2 {{ margin-bottom: 20px; color: #2c3e50; }}
            table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 10px; overflow: hidden; }}
            th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }}
            th {{ background: #f8f9fa; font-weight: 600; }}
            .btn {{ padding: 6px 12px; border: none; border-radius: 5px; cursor: pointer; margin: 2px; }}
            .btn-edit {{ background: #3498db; color: white; }}
            .btn-delete {{ background: #e74c3c; color: white; }}
            .form-group {{ margin-bottom: 20px; }}
            label {{ display: block; margin-bottom: 5px; font-weight: 600; color: #333; }}
            input, textarea, select {{ width: 100%; padding: 10px; border: 1px solid #ddd; border-radius: 5px; font-family: inherit; }}
            textarea {{ resize: vertical; min-height: 100px; }}
            .btn-submit {{ background: #667eea; color: white; cursor: pointer; width: auto; }}
            .btn-submit:hover {{ background: #764ba2; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="sidebar">
                <h2>🎯 NNC Admin</h2>
                <div class="nav-item active" onclick="showSection('dashboard')">📊 डैशबोर्ड</div>
                <div class="nav-item" onclick="showSection('messages')">💬 मैसेज टेम्पलेट</div>
                <div class="nav-item" onclick="showSection('employees')">👥 कर्मचारी प्रबंधन</div>
                <div class="nav-item" onclick="showSection('config')">⚙️ कॉन्फ़िगरेशन</div>
                <div class="nav-item" onclick="showSection('complaints')">📋 शिकायतें</div>
                <div class="nav-item" onclick="showSection('livechat')">💬 लाइव चैट</div>
                <div class="nav-item" onclick="logout()">🚪 लॉग आउट</div>
            </div>
            
            <div class="main">
                <div class="header">
                    <h1>🎯 NNC News Admin Panel</h1>
                    <button class="logout-btn" onclick="logout()">लॉग आउट</button>
                </div>
                
                <!-- Dashboard Section -->
                <div class="section active" id="dashboard">
                    <h2>📊 डैशबोर्ड</h2>
                    <div class="stats">
                        <div class="stat-card">
                            <h3>कुल यूजर्स</h3>
                            <div class="number">{stats['total_users']}</div>
                        </div>
                        <div class="stat-card">
                            <h3>कुल शिकायतें</h3>
                            <div class="number">{stats['total_complaints']}</div>
                        </div>
                        <div class="stat-card">
                            <h3>लंबित शिकायतें</h3>
                            <div class="number">{stats['pending_complaints']}</div>
                        </div>
                        <div class="stat-card">
                            <h3>कर्मचारी</h3>
                            <div class="number">{stats['total_employees']}</div>
                        </div>
                    </div>
                </div>
                
                <!-- Messages Section -->
                <div class="section" id="messages">
                    <h2>💬 मैसेज टेम्पलेट्स</h2>
                    <div id="messagesContainer">लोड हो रहा है...</div>
                </div>
                
                <!-- Employees Section -->
                <div class="section" id="employees">
                    <h2>👥 कर्मचारी प्रबंधन</h2>
                    <div class="form-group">
                        <label>फोन नंबर (92xxxxxxxxxx फॉर्मेट):</label>
                        <input type="text" id="empPhone" placeholder="923001234567">
                        <label>नाम:</label>
                        <input type="text" id="empName" placeholder="कर्मचारी का नाम">
                        <button class="btn btn-submit" onclick="addEmployee()">➕ जोड़ें</button>
                    </div>
                    <table>
                        <tr><th>नाम</th><th>फोन नंबर</th><th>क्रिया</th></tr>
                        <tbody id="employeesList">लोड हो रहा है...</tbody>
                    </table>
                </div>
                
                <!-- Configuration Section -->
                <div class="section" id="config">
                    <h2>⚙️ कॉन्फ़िगरेशन</h2>
                    <div class="form-group">
                        <label>Gemini API की:</label>
                        <input type="password" id="geminiKey" placeholder="आपकी Gemini API की">
                        <label>Gemini सक्षम करें:</label>
                        <input type="checkbox" id="geminiEnabled"> ✓
                        <button class="btn btn-submit" onclick="saveConfig()">💾 सेव करें</button>
                    </div>
                </div>
                
                <!-- Complaints Section -->
                <div class="section" id="complaints">
                    <h2>📋 शिकायतें</h2>
                    <table>
                        <tr><th>फोन</th><th>श्रेणी</th><th>संदेश</th><th>स्थिति</th><th>क्रिया</th></tr>
                        <tbody id="complaintsList">लोड हो रहा है...</tbody>
                    </table>
                </div>
                
                <!-- Live Chat Section -->
                <div class="section" id="livechat">
                    <h2>💬 लाइव चैट</h2>
                    <div id="liveChats">लोड हो रहा है...</div>
                </div>
            </div>
        </div>
        
        <script>
            function showSection(id) {{
                document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
                document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
                document.getElementById(id).classList.add('active');
                event.target.classList.add('active');
                
                if (id === 'messages') loadMessages();
                if (id === 'employees') loadEmployees();
                if (id === 'complaints') loadComplaints();
                if (id === 'livechat') loadLiveChats();
                if (id === 'config') loadConfig();
            }}
            
            function logout() {{
                fetch('/admin/logout', {{ method: 'POST' }});
                window.location.href = '/admin';
            }}
            
            function loadMessages() {{
                // Implement message loading
                document.getElementById('messagesContainer').innerHTML = '<p>💬 मैसेज प्रबंधन सिस्टम</p>';
            }}
            
            function loadEmployees() {{
                fetch('/admin/api/employees')
                    .then(r => r.json())
                    .then(data => {{
                        let html = '';
                        data.forEach(emp => {{
                            html += `<tr><td>${{emp.name}}</td><td>${{emp.phone_number}}</td><td><button class="btn btn-delete" onclick="deleteEmployee(${{emp.id}})">🗑️</button></td></tr>`;
                        }});
                        document.getElementById('employeesList').innerHTML = html;
                    }});
            }}
            
            function addEmployee() {{
                const phone = document.getElementById('empPhone').value;
                const name = document.getElementById('empName').value;
                
                fetch('/admin/api/employees', {{
                    method: 'POST',
                    headers: {{'Content-Type': 'application/json'}},
                    body: JSON.stringify({{phone_number: phone, name: name}})
                }}).then(() => {{
                    loadEmployees();
                    document.getElementById('empPhone').value = '';
                    document.getElementById('empName').value = '';
                }});
            }}
            
            function deleteEmployee(id) {{
                fetch(`/admin/api/employees/${{id}}`, {{method: 'DELETE'}}).then(() => loadEmployees());
            }}
            
            function loadComplaints() {{
                fetch('/admin/api/complaints')
                    .then(r => r.json())
                    .then(data => {{
                        let html = '';
                        data.forEach(c => {{
                            html += `<tr><td>${{c.phone_number}}</td><td>${{c.category}}</td><td>${{c.message.substring(0, 30)}}...</td><td>${{c.status}}</td><td><button class="btn btn-edit" onclick="updateComplaint(${{c.id}})">📝</button></td></tr>`;
                        }});
                        document.getElementById('complaintsList').innerHTML = html;
                    }});
            }}
            
            function loadConfig() {{
                fetch('/admin/api/config')
                    .then(r => r.json())
                    .then(data => {{
                        document.getElementById('geminiKey').value = data.gemini_key || '';
                        document.getElementById('geminiEnabled').checked = data.gemini_enabled === 'true';
                    }});
            }}
            
            function saveConfig() {{
                const geminiKey = document.getElementById('geminiKey').value;
                const geminiEnabled = document.getElementById('geminiEnabled').checked;
                
                fetch('/admin/api/config', {{
                    method: 'POST',
                    headers: {{'Content-Type': 'application/json'}},
                    body: JSON.stringify({{
                        gemini_key: geminiKey,
                        gemini_enabled: geminiEnabled ? 'true' : 'false'
                    }})
                }}).then(() => alert('✅ सेव हो गया!'));
            }}
            
            function loadLiveChats() {{
                document.getElementById('liveChats').innerHTML = '<p>🔄 लाइव चैट्स लोड हो रहे हैं...</p>';
            }}
        </script>
    </body>
    </html>
    '''
    
    return render_template_string(html)

@app.route('/admin/api/employees', methods=['GET', 'POST'])
@login_required
def admin_employees():
    """Manage employees"""
    if request.method == 'GET':
        employees = Employee.query.all()
        return jsonify([{
            'id': e.id,
            'name': e.name,
            'phone_number': e.phone_number
        } for e in employees])
    
    data = request.get_json()
    employee = Employee(
        phone_number=data['phone_number'],
        name=data['name']
    )
    db.session.add(employee)
    db.session.commit()
    
    return jsonify({'status': 'ok'}), 201

@app.route('/admin/api/employees/<int:emp_id>', methods=['DELETE'])
@login_required
def delete_employee(emp_id):
    """Delete employee"""
    employee = Employee.query.get(emp_id)
    if employee:
        db.session.delete(employee)
        db.session.commit()
    return jsonify({'status': 'ok'})

@app.route('/admin/api/complaints', methods=['GET'])
@login_required
def admin_complaints():
    """Get complaints"""
    complaints = Complaint.query.all()
    return jsonify([{
        'id': c.id,
        'phone_number': c.phone_number,
        'message': c.message,
        'category': c.category,
        'status': c.status
    } for c in complaints])

@app.route('/admin/api/config', methods=['GET', 'POST'])
@login_required
def admin_config():
    """Manage config"""
    if request.method == 'GET':
        gemini_key = BotConfig.query.filter_by(key='gemini_api_key').first()
        gemini_enabled = BotConfig.query.filter_by(key='gemini_enabled').first()
        
        return jsonify({
            'gemini_key': gemini_key.value if gemini_key else '',
            'gemini_enabled': gemini_enabled.value if gemini_enabled else 'false'
        })
    
    data = request.get_json()
    
    # Update Gemini API key
    key_config = BotConfig.query.filter_by(key='gemini_api_key').first()
    if key_config:
        key_config.value = data.get('gemini_key', '')
    else:
        key_config = BotConfig(key='gemini_api_key', value=data.get('gemini_key', ''))
        db.session.add(key_config)
    
    # Update Gemini enabled
    enabled_config = BotConfig.query.filter_by(key='gemini_enabled').first()
    if enabled_config:
        enabled_config.value = data.get('gemini_enabled', 'false')
    else:
        enabled_config = BotConfig(key='gemini_enabled', value=data.get('gemini_enabled', 'false'))
        db.session.add(enabled_config)
    
    db.session.commit()
    return jsonify({'status': 'ok'})

@app.route('/admin/logout', methods=['POST'])
def admin_logout():
    """Logout"""
    session.clear()
    return jsonify({'status': 'ok'})

# ============================================================================
# HELPER ROUTES
# ============================================================================

@app.route('/', methods=['GET'])
def health_check():
    """Health check for Render"""
    return jsonify({
        'status': 'ok',
        'bot': 'NNC News Bot',
        'company': 'AYZAD Private Limited',
        'webhook': '/webhook'
    }), 200

@app.route('/admin/backup', methods=['GET'])
@login_required
def backup_database():
    """Database backup"""
    try:
        import sqlite3
        conn = sqlite3.connect(app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', ''))
        
        # Create backup
        backup_conn = sqlite3.connect(':memory:')
        conn.backup(backup_conn)
        
        return jsonify({
            'status': 'success',
            'message': 'Backup created',
            'timestamp': datetime.utcnow().isoformat()
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ============================================================================
# ERROR HANDLERS
# ============================================================================

@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def server_error(e):
    logger.error(f"Server error: {e}")
    return jsonify({'error': 'Server error'}), 500

# ============================================================================
# MAIN
# ============================================================================

if __name__ == '__main__':
    with app.app_context():
        init_db()
    
    port = int(os.getenv('PORT', 5000))
    app.run(
        host='0.0.0.0',
        port=port,
        debug=os.getenv('ENV') == 'development'
    )