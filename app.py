# app.py - NNC News WhatsApp Bot
# Company: AYZAD Private Limited

from flask import Flask, request, jsonify, render_template_string, redirect, url_for, session, flash
import requests
import os
import sqlite3
from datetime import datetime, timedelta
import json
import hashlib
import google.generativeai as genai
from werkzeug.utils import secure_filename
import base64
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'your-secret-key-change-in-production')
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Environment Variables
WHATSAPP_TOKEN = os.environ.get('WHATSAPP_TOKEN')
WHATSAPP_PHONE_ID = os.environ.get('WHATSAPP_PHONE_ID')
VERIFY_TOKEN = os.environ.get('VERIFY_TOKEN', 'your_verify_token')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'admin123')
MASTER_CODE = os.environ.get('MASTER_CODE', 'MASTER2026')
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')

# Configure Gemini AI
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel('gemini-pro')

# Create uploads folder
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# Database setup
def init_db():
    conn = sqlite3.connect('nncbot.db')
    c = conn.cursor()
    
    # Users table
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (phone TEXT PRIMARY KEY, name TEXT, city TEXT, 
                  current_step TEXT, last_message_time TEXT, created_at TEXT)''')
    
    # News/Complaints table
    c.execute('''CREATE TABLE IF NOT EXISTS news_complaints
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, 
                  description TEXT, category TEXT, media_url TEXT, 
                  created_at TEXT)''')
    
    # Employees table
    c.execute('''CREATE TABLE IF NOT EXISTS employees
                 (phone TEXT PRIMARY KEY, name TEXT, added_at TEXT)''')
    
    # Messages table
    c.execute('''CREATE TABLE IF NOT EXISTS custom_messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, step TEXT UNIQUE, 
                  message TEXT, media_path TEXT, media_type TEXT)''')
    
    # Bank details table
    c.execute('''CREATE TABLE IF NOT EXISTS bank_details
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, country TEXT, 
                  details TEXT, qr_path TEXT)''')
    
    # Bulk messaging history
    c.execute('''CREATE TABLE IF NOT EXISTS bulk_history
                 (phone TEXT, sent_at TEXT, 
                  PRIMARY KEY (phone, sent_at))''')
    
    # Donation data
    c.execute('''CREATE TABLE IF NOT EXISTS donations
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, 
                  name TEXT, city TEXT, user_phone TEXT, created_at TEXT)''')
    
    # Insert default messages
    default_messages = [
        ('welcome', '''Welcome to NNC News! Please press a number:

1. Donate
2. Send News/Complaint
3. Talk to Representative
4. Updates
5. Subscribe
6. Other

*NNC News - AYZAD Private Limited*''', None, None),
        ('donate_name', 'Please enter your name:\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('donate_city', 'Please enter your city:\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('donate_phone', 'Please enter your phone number:\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('news_description', 'Please describe your complaint or news (you can also send media):\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('news_category', 'What is the category of your news/complaint?\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('news_thank', 'Thank you! We will review it shortly.\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('rep_employee', 'A representative will contact you shortly.\n\n*NNC News - AYZAD Private Limited*', None, None),
        ('session_expired', 'Session expired. Please send a message to start again.\n\n*NNC News - AYZAD Private Limited*', None, None),
    ]
    
    for step, msg, media, mtype in default_messages:
        c.execute('INSERT OR IGNORE INTO custom_messages (step, message, media_path, media_type) VALUES (?, ?, ?, ?)',
                  (step, msg, media, mtype))
    
    conn.commit()
    conn.close()

init_db()

# Helper functions
def get_db():
    conn = sqlite3.connect('nncbot.db')
    conn.row_factory = sqlite3.Row
    return conn

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function

def send_whatsapp_message(phone, message, media_url=None, media_type=None):
    """Send WhatsApp message via API"""
    url = f"https://graph.facebook.com/v18.0/{WHATSAPP_PHONE_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json"
    }
    
    if media_url and media_type:
        data = {
            "messaging_product": "whatsapp",
            "to": phone,
            "type": media_type,
            media_type: {
                "link": media_url,
                "caption": message
            }
        }
    else:
        data = {
            "messaging_product": "whatsapp",
            "to": phone,
            "type": "text",
            "text": {"body": message}
        }
    
    try:
        response = requests.post(url, headers=headers, json=data)
        return response.json()
    except Exception as e:
        print(f"Error sending message: {e}")
        return None

def get_custom_message(step):
    """Get custom message from database"""
    db = get_db()
    msg = db.execute('SELECT * FROM custom_messages WHERE step = ?', (step,)).fetchone()
    db.close()
    return msg

def update_user_step(phone, step, name=None, city=None):
    """Update user's current step"""
    db = get_db()
    current_time = datetime.now().isoformat()
    
    user = db.execute('SELECT * FROM users WHERE phone = ?', (phone,)).fetchone()
    if user:
        if name:
            db.execute('UPDATE users SET current_step = ?, last_message_time = ?, name = ? WHERE phone = ?',
                      (step, current_time, name, phone))
        elif city:
            db.execute('UPDATE users SET current_step = ?, last_message_time = ?, city = ? WHERE phone = ?',
                      (step, current_time, city, phone))
        else:
            db.execute('UPDATE users SET current_step = ?, last_message_time = ? WHERE phone = ?',
                      (step, current_time, phone))
    else:
        db.execute('INSERT INTO users (phone, current_step, last_message_time, created_at, name, city) VALUES (?, ?, ?, ?, ?, ?)',
                  (phone, step, current_time, current_time, name or '', city or ''))
    
    db.commit()
    db.close()

def check_session_expired(phone):
    """Check if user session has expired (23 hours)"""
    db = get_db()
    user = db.execute('SELECT last_message_time FROM users WHERE phone = ?', (phone,)).fetchone()
    db.close()
    
    if not user or not user['last_message_time']:
        return False
    
    last_time = datetime.fromisoformat(user['last_message_time'])
    time_diff = datetime.now() - last_time
    return time_diff > timedelta(hours=23)

def is_employee(phone):
    """Check if user is an employee"""
    db = get_db()
    employee = db.execute('SELECT * FROM employees WHERE phone = ?', (phone,)).fetchone()
    db.close()
    return employee is not None

def get_gemini_response(user_message, phone):
    """Get AI response from Gemini"""
    if not GEMINI_API_KEY:
        return "AI service is not configured. Please contact support.\n\n*NNC News - AYZAD Private Limited*"
    
    try:
        prompt = f"""You are a helpful customer service representative for NNC News - AYZAD Private Limited. 
        Respond to the user's message professionally and helpfully. 
        Always end your response with "NNC News - AYZAD Private Limited".
        
        User message: {user_message}"""
        
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        print(f"Gemini error: {e}")
        return "I'm here to help! A representative will contact you soon.\n\n*NNC News - AYZAD Private Limited*"

def handle_message(phone, message, media_url=None):
    """Main message handling logic"""
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE phone = ?', (phone,)).fetchone()
    
    # Check session expiration
    if user and check_session_expired(phone):
        update_user_step(phone, 'welcome')
        msg_data = get_custom_message('session_expired')
        send_whatsapp_message(phone, msg_data['message'])
        db.close()
        return
    
    current_step = user['current_step'] if user else 'welcome'
    
    # Welcome / Main Menu
    if current_step == 'welcome' or message == '0':
        update_user_step(phone, 'menu')
        msg_data = get_custom_message('welcome')
        send_whatsapp_message(phone, msg_data['message'], msg_data['media_path'], msg_data['media_type'])
    
    # Menu selection
    elif current_step == 'menu':
        if message == '1':  # Donate
            update_user_step(phone, 'donate_name')
            msg_data = get_custom_message('donate_name')
            send_whatsapp_message(phone, msg_data['message'])
        
        elif message == '2':  # Send News/Complaint
            update_user_step(phone, 'news_description')
            msg_data = get_custom_message('news_description')
            send_whatsapp_message(phone, msg_data['message'])
        
        elif message == '3':  # Talk to Representative
            if is_employee(phone):
                msg_data = get_custom_message('rep_employee')
                send_whatsapp_message(phone, msg_data['message'])
                update_user_step(phone, 'rep_chat')
            else:
                # Use Gemini AI
                update_user_step(phone, 'ai_chat')
                ai_response = get_gemini_response(message, phone)
                send_whatsapp_message(phone, ai_response)
        
        elif message == '4':  # Updates
            update_user_step(phone, 'updates')
            updates_msg = get_custom_message('updates')
            if updates_msg:
                send_whatsapp_message(phone, updates_msg['message'], updates_msg['media_path'], updates_msg['media_type'])
            else:
                send_whatsapp_message(phone, "No updates available at this time.\n\n*NNC News - AYZAD Private Limited*")
        
        elif message == '5':  # Subscribe
            update_user_step(phone, 'subscribed')
            send_whatsapp_message(phone, "You are now subscribed to NNC News updates!\n\n*NNC News - AYZAD Private Limited*")
        
        elif message == '6':  # Other
            update_user_step(phone, 'other')
            send_whatsapp_message(phone, "Please describe your query:\n\n*NNC News - AYZAD Private Limited*")
        
        else:
            msg_data = get_custom_message('welcome')
            send_whatsapp_message(phone, msg_data['message'])
    
    # Donation Flow
    elif current_step == 'donate_name':
        update_user_step(phone, 'donate_city', name=message)
        msg_data = get_custom_message('donate_city')
        send_whatsapp_message(phone, msg_data['message'])
    
    elif current_step == 'donate_city':
        update_user_step(phone, 'donate_phone', city=message)
        msg_data = get_custom_message('donate_phone')
        send_whatsapp_message(phone, msg_data['message'])
    
    elif current_step == 'donate_phone':
        # Save donation info
        user_data = db.execute('SELECT * FROM users WHERE phone = ?', (phone,)).fetchone()
        db.execute('INSERT INTO donations (phone, name, city, user_phone, created_at) VALUES (?, ?, ?, ?, ?)',
                  (phone, user_data['name'], user_data['city'], message, datetime.now().isoformat()))
        db.commit()
        
        # Show Pakistani bank details
        pak_bank = db.execute('SELECT * FROM bank_details WHERE country = ?', ('Pakistan',)).fetchone()
        if pak_bank:
            bank_msg = f"{pak_bank['details']}\n\nPress 3 if you need US bank details\nاگر آپ کو امریکی بینک کی تفصیلات چاہیے تو 3 دبائیں\n\n*NNC News - AYZAD Private Limited*"
            send_whatsapp_message(phone, bank_msg, pak_bank['qr_path'], 'image' if pak_bank['qr_path'] else None)
        else:
            send_whatsapp_message(phone, "Bank details not configured. Please contact admin.\n\n*NNC News - AYZAD Private Limited*")
        
        update_user_step(phone, 'donate_bank_select')
    
    elif current_step == 'donate_bank_select':
        if message == '3':
            us_bank = db.execute('SELECT * FROM bank_details WHERE country = ?', ('USA',)).fetchone()
            if us_bank:
                send_whatsapp_message(phone, us_bank['details'], us_bank['qr_path'], 'image' if us_bank['qr_path'] else None)
            else:
                send_whatsapp_message(phone, "US bank details not available.\n\n*NNC News - AYZAD Private Limited*")
        
        send_whatsapp_message(phone, "Thank you for your interest in donating!\n\n*NNC News - AYZAD Private Limited*")
        update_user_step(phone, 'menu')
    
    # News/Complaint Flow
    elif current_step == 'news_description':
        # Save description temporarily in user record
        db.execute('UPDATE users SET city = ? WHERE phone = ?', (message, phone))
        db.commit()
        update_user_step(phone, 'news_category')
        msg_data = get_custom_message('news_category')
        send_whatsapp_message(phone, msg_data['message'])
    
    elif current_step == 'news_category':
        user_data = db.execute('SELECT * FROM users WHERE phone = ?', (phone,)).fetchone()
        db.execute('INSERT INTO news_complaints (phone, description, category, media_url, created_at) VALUES (?, ?, ?, ?, ?)',
                  (phone, user_data['city'], message, media_url or '', datetime.now().isoformat()))
        db.commit()
        
        msg_data = get_custom_message('news_thank')
        send_whatsapp_message(phone, msg_data['message'])
        update_user_step(phone, 'menu')
    
    # AI Chat
    elif current_step == 'ai_chat':
        if not check_session_expired(phone):
            ai_response = get_gemini_response(message, phone)
            send_whatsapp_message(phone, ai_response)
            update_user_step(phone, 'ai_chat')
        else:
            msg_data = get_custom_message('session_expired')
            send_whatsapp_message(phone, msg_data['message'])
            update_user_step(phone, 'welcome')
    
    # Other queries
    elif current_step == 'other':
        send_whatsapp_message(phone, "Thank you for your message. Our team will review it.\n\n*NNC News - AYZAD Private Limited*")
        update_user_step(phone, 'menu')
    
    db.close()

# Routes
@app.route('/webhook', methods=['GET', 'POST'])
def webhook():
    """WhatsApp webhook endpoint"""
    if request.method == 'GET':
        # Verification
        mode = request.args.get('hub.mode')
        token = request.args.get('hub.verify_token')
        challenge = request.args.get('hub.challenge')
        
        if mode == 'subscribe' and token == VERIFY_TOKEN:
            return challenge, 200
        return 'Forbidden', 403
    
    elif request.method == 'POST':
        # Handle incoming messages
        data = request.get_json()
        
        try:
            entry = data['entry'][0]
            changes = entry['changes'][0]
            value = changes['value']
            
            if 'messages' in value:
                message = value['messages'][0]
                phone = message['from']
                
                # Get message content
                msg_text = ''
                media_url = None
                
                if message['type'] == 'text':
                    msg_text = message['text']['body']
                elif message['type'] in ['image', 'video', 'document']:
                    media_url = message[message['type']].get('id')
                    msg_text = message[message['type']].get('caption', '')
                
                # Handle the message
                handle_message(phone, msg_text, media_url)
        
        except Exception as e:
            print(f"Error processing webhook: {e}")
        
        return 'OK', 200

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Admin login page"""
    if request.method == 'POST':
        password = request.form.get('password')
        if password == ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            flash('Login successful!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid password', 'error')
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>NNC News Admin Login</title>
        <style>
            body { font-family: Arial, sans-serif; background: #f0f0f0; padding: 20px; }
            .container { max-width: 400px; margin: 100px auto; background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
            h2 { color: #333; text-align: center; }
            input { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 5px; }
            button { width: 100%; padding: 12px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; font-size: 16px; }
            button:hover { background: #0056b3; }
            .alert { padding: 10px; margin: 10px 0; border-radius: 5px; }
            .success { background: #d4edda; color: #155724; }
            .error { background: #f8d7da; color: #721c24; }
        </style>
    </head>
    <body>
        <div class="container">
            <h2>NNC News Bot Admin</h2>
            <p style="text-align: center; color: #666;">AYZAD Private Limited</p>
            {% with messages = get_flashed_messages(with_categories=true) %}
                {% if messages %}
                    {% for category, message in messages %}
                        <div class="alert {{ category }}">{{ message }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            <form method="POST">
                <input type="password" name="password" placeholder="Enter admin password" required>
                <button type="submit">Login</button>
            </form>
        </div>
    </body>
    </html>
    ''')

@app.route('/admin')
@login_required
def admin_dashboard():
    """Admin dashboard"""
    db = get_db()
    
    stats = {
        'total_users': db.execute('SELECT COUNT(*) as count FROM users').fetchone()['count'],
        'total_complaints': db.execute('SELECT COUNT(*) as count FROM news_complaints').fetchone()['count'],
        'total_employees': db.execute('SELECT COUNT(*) as count FROM employees').fetchone()['count'],
        'total_donations': db.execute('SELECT COUNT(*) as count FROM donations').fetchone()['count'],
    }
    
    recent_complaints = db.execute('SELECT * FROM news_complaints ORDER BY created_at DESC LIMIT 10').fetchall()
    employees = db.execute('SELECT * FROM employees ORDER BY added_at DESC').fetchall()
    
    db.close()
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>NNC News Admin Dashboard</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: Arial, sans-serif; background: #f5f5f5; }
            .header { background: #007bff; color: white; padding: 20px; text-align: center; }
            .nav { background: #0056b3; padding: 10px; }
            .nav a { color: white; padding: 10px 20px; text-decoration: none; display: inline-block; }
            .nav a:hover { background: #004494; }
            .container { max-width: 1200px; margin: 20px auto; padding: 20px; }
            .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 20px; margin-bottom: 30px; }
            .stat-card { background: white; padding: 20px; border-radius: 10px; box-shadow: 0 2px 5px rgba(0,0,0,0.1); }
            .stat-card h3 { color: #666; font-size: 14px; margin-bottom: 10px; }
            .stat-card .number { font-size: 36px; color: #007bff; font-weight: bold; }
            .section { background: white; padding: 20px; border-radius: 10px; margin-bottom: 20px; box-shadow: 0 2px 5px rgba(0,0,0,0.1); }
            table { width: 100%; border-collapse: collapse; }
            th, td { padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }
            th { background: #f8f9fa; font-weight: bold; }
            .btn { padding: 8px 16px; background: #007bff; color: white; text-decoration: none; border-radius: 5px; display: inline-block; margin: 5px; border: none; cursor: pointer; }
            .btn:hover { background: #0056b3; }
            .btn-danger { background: #dc3545; }
            .btn-danger:hover { background: #c82333; }
            .logout { float: right; background: #dc3545; }
        </style>
    </head>
    <body>
        <div class="header">
            <h1>NNC News Bot Admin Dashboard</h1>
            <p>AYZAD Private Limited</p>
        </div>
        <div class="nav">
            <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
            <a href="{{ url_for('admin_messages') }}">Messages</a>
            <a href="{{ url_for('admin_employees') }}">Employees</a>
            <a href="{{ url_for('admin_bank_details') }}">Bank Details</a>
            <a href="{{ url_for('admin_bulk_message') }}">Bulk Messaging</a>
            <a href="{{ url_for('admin_logout') }}" class="logout">Logout</a>
        </div>
        <div class="container">
            <div class="stats">
                <div class="stat-card">
                    <h3>Total Users</h3>
                    <div class="number">{{ stats.total_users }}</div>
                </div>
                <div class="stat-card">
                    <h3>News/Complaints</h3>
                    <div class="number">{{ stats.total_complaints }}</div>
                </div>
                <div class="stat-card">
                    <h3>Employees</h3>
                    <div class="number">{{ stats.total_employees }}</div>
                </div>
                <div class="stat-card">
                    <h3>Donations</h3>
                    <div class="number">{{ stats.total_donations }}</div>
                </div>
            </div>
            
            <div class="section">
                <h2>Recent News/Complaints</h2>
                <table>
                    <tr>
                        <th>Phone</th>
                        <th>Description</th>
                        <th>Category</th>
                        <th>Date</th>
                    </tr>
                    {% for complaint in recent_complaints %}
                    <tr>
                        <td>{{ complaint.phone }}</td>
                        <td>{{ complaint.description[:50] }}...</td>
                        <td>{{ complaint.category }}</td>
                        <td>{{ complaint.created_at[:10] }}</td>
                    </tr>
                    {% endfor %}
                </table>
            </div>
            
            <div class="section">
                <h2>Employees</h2>
                <table>
                    <tr>
                        <th>Phone</th>
                        <th>Name</th>
                        <th>Added</th>
                    </tr>
                    {% for emp in employees %}
                    <tr>
                        <td>{{ emp.phone }}</td>
                        <td>{{ emp.name }}</td>
                        <td>{{ emp.added_at[:10] }}</td>
                    </tr>
                    {% endfor %}
                </table>
            </div>
        </div>
    </body>
    </html>
    ''', stats=stats, recent_complaints=recent_complaints, employees=employees)

@app.route('/admin/messages', methods=['GET', 'POST'])
@login_required
def admin_messages():
    """Manage custom messages"""
    db = get_db()
    
    if request.method == 'POST':
        step = request.form.get('step')
        message = request.form.get('message')
        
        db.execute('UPDATE custom_messages SET message = ? WHERE step = ?', (message, step))
        db.commit()
        flash('Message updated successfully!', 'success')
        return redirect(url_for('admin_messages'))
    
    messages = db.execute('SELECT * FROM custom_messages ORDER BY step').fetchall()
    db.close()
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Manage Messages</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: Arial, sans-serif; background: #f5f5f5; }
            .header { background: #007bff; color: white; padding: 20px; text-align: center; }
            .nav { background: #0056b3; padding: 10px; }
            .nav a { color: white; padding: 10px 20px; text-decoration: none; display: inline-block; }
            .nav a:hover { background: #004494; }
            .container { max-width: 1200px; margin: 20px auto; padding: 20px; }
            .section { background: white; padding: 20px; border-radius: 10px; margin-bottom: 20px; }
            .message-item { border: 1px solid #ddd; padding: 15px; margin: 10px 0; border-radius: 5px; }
            textarea { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 5px; min-height: 100px; }
            .btn { padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; }
            .btn:hover { background: #0056b3; }
            .alert { padding: 10px; margin: 10px 0; border-radius: 5px; }
            .success { background: #d4edda; color: #155724; }
        </style>
    </head>
    <body>
        <div class="header">
            <h1>Manage Custom Messages</h1>
        </div>
        <div class="nav">
            <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
            <a href="{{ url_for('admin_messages') }}">Messages</a>
            <a href="{{ url_for('admin_employees') }}">Employees</a>
            <a href="{{ url_for('admin_bank_details') }}">Bank Details</a>
            <a href="{{ url_for('admin_bulk_message') }}">Bulk Messaging</a>
        </div>
        <div class="container">
            {% with messages_flash = get_flashed_messages(with_categories=true) %}
                {% if messages_flash %}
                    {% for category, message_flash in messages_flash %}
                        <div class="alert {{ category }}">{{ message_flash }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            
            <div class="section">
                <h2>Edit Messages</h2>
                {% for msg in messages %}
                <div class="message-item">
                    <h3>{{ msg.step }}</h3>
                    <form method="POST">
                        <input type="hidden" name="step" value="{{ msg.step }}">
                        <textarea name="message">{{ msg.message }}</textarea>
                        <button type="submit" class="btn">Update</button>
                    </form>
                </div>
                {% endfor %}
            </div>
        </div>
    </body>
    </html>
    ''', messages=messages)

@app.route('/admin/employees', methods=['GET', 'POST'])
@login_required
def admin_employees():
    """Manage employees"""
    db = get_db()
    
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'add':
            phone = request.form.get('phone')
            name = request.form.get('name')
            db.execute('INSERT OR REPLACE INTO employees (phone, name, added_at) VALUES (?, ?, ?)',
                      (phone, name, datetime.now().isoformat()))
            db.commit()
            flash('Employee added successfully!', 'success')
        
        elif action == 'delete':
            phone = request.form.get('phone')
            db.execute('DELETE FROM employees WHERE phone = ?', (phone,))
            db.commit()
            flash('Employee deleted successfully!', 'success')
        
        return redirect(url_for('admin_employees'))
    
    employees = db.execute('SELECT * FROM employees ORDER BY added_at DESC').fetchall()
    db.close()
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Manage Employees</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: Arial, sans-serif; background: #f5f5f5; }
            .header { background: #007bff; color: white; padding: 20px; text-align: center; }
            .nav { background: #0056b3; padding: 10px; }
            .nav a { color: white; padding: 10px 20px; text-decoration: none; display: inline-block; }
            .nav a:hover { background: #004494; }
            .container { max-width: 1200px; margin: 20px auto; padding: 20px; }
            .section { background: white; padding: 20px; border-radius: 10px; margin-bottom: 20px; }
            input { padding: 10px; margin: 5px; border: 1px solid #ddd; border-radius: 5px; }
            .btn { padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; }
            .btn:hover { background: #0056b3; }
            .btn-danger { background: #dc3545; }
            .btn-danger:hover { background: #c82333; }
            table { width: 100%; border-collapse: collapse; margin-top: 20px; }
            th, td { padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }
            th { background: #f8f9fa; }
            .alert { padding: 10px; margin: 10px 0; border-radius: 5px; }
            .success { background: #d4edda; color: #155724; }
        </style>
    </head>
    <body>
        <div class="header">
            <h1>Manage Employees</h1>
        </div>
        <div class="nav">
            <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
            <a href="{{ url_for('admin_messages') }}">Messages</a>
            <a href="{{ url_for('admin_employees') }}">Employees</a>
            <a href="{{ url_for('admin_bank_details') }}">Bank Details</a>
            <a href="{{ url_for('admin_bulk_message') }}">Bulk Messaging</a>
        </div>
        <div class="container">
            {% with messages = get_flashed_messages(with_categories=true) %}
                {% if messages %}
                    {% for category, message in messages %}
                        <div class="alert {{ category }}">{{ message }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            
            <div class="section">
                <h2>Add New Employee</h2>
                <form method="POST">
                    <input type="hidden" name="action" value="add">
                    <input type="text" name="phone" placeholder="Phone Number" required>
                    <input type="text" name="name" placeholder="Name" required>
                    <button type="submit" class="btn">Add Employee</button>
                </form>
            </div>
            
            <div class="section">
                <h2>Current Employees</h2>
                <table>
                    <tr>
                        <th>Phone</th>
                        <th>Name</th>
                        <th>Added</th>
                        <th>Action</th>
                    </tr>
                    {% for emp in employees %}
                    <tr>
                        <td>{{ emp.phone }}</td>
                        <td>{{ emp.name }}</td>
                        <td>{{ emp.added_at[:10] }}</td>
                        <td>
                            <form method="POST" style="display: inline;">
                                <input type="hidden" name="action" value="delete">
                                <input type="hidden" name="phone" value="{{ emp.phone }}">
                                <button type="submit" class="btn btn-danger" onclick="return confirm('Are you sure?')">Delete</button>
                            </form>
                        </td>
                    </tr>
                    {% endfor %}
                </table>
            </div>
        </div>
    </body>
    </html>
    ''', employees=employees)

@app.route('/admin/bank-details', methods=['GET', 'POST'])
@login_required
def admin_bank_details():
    """Manage bank details"""
    db = get_db()
    
    if request.method == 'POST':
        country = request.form.get('country')
        details = request.form.get('details')
        
        # Handle file upload for QR code
        qr_path = None
        if 'qr_code' in request.files:
            file = request.files['qr_code']
            if file and file.filename:
                filename = secure_filename(f"{country}_qr_{file.filename}")
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                qr_path = filepath
        
        # Check if entry exists
        existing = db.execute('SELECT * FROM bank_details WHERE country = ?', (country,)).fetchone()
        
        if existing:
            if qr_path:
                db.execute('UPDATE bank_details SET details = ?, qr_path = ? WHERE country = ?',
                          (details, qr_path, country))
            else:
                db.execute('UPDATE bank_details SET details = ? WHERE country = ?',
                          (details, country))
        else:
            db.execute('INSERT INTO bank_details (country, details, qr_path) VALUES (?, ?, ?)',
                      (country, details, qr_path))
        
        db.commit()
        flash('Bank details updated successfully!', 'success')
        return redirect(url_for('admin_bank_details'))
    
    pak_bank = db.execute('SELECT * FROM bank_details WHERE country = ?', ('Pakistan',)).fetchone()
    us_bank = db.execute('SELECT * FROM bank_details WHERE country = ?', ('USA',)).fetchone()
    db.close()
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Bank Details</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: Arial, sans-serif; background: #f5f5f5; }
            .header { background: #007bff; color: white; padding: 20px; text-align: center; }
            .nav { background: #0056b3; padding: 10px; }
            .nav a { color: white; padding: 10px 20px; text-decoration: none; display: inline-block; }
            .nav a:hover { background: #004494; }
            .container { max-width: 1200px; margin: 20px auto; padding: 20px; }
            .section { background: white; padding: 20px; border-radius: 10px; margin-bottom: 20px; }
            textarea { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 5px; min-height: 150px; }
            input[type="file"] { margin: 10px 0; }
            .btn { padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; }
            .btn:hover { background: #0056b3; }
            .alert { padding: 10px; margin: 10px 0; border-radius: 5px; }
            .success { background: #d4edda; color: #155724; }
        </style>
    </head>
    <body>
        <div class="header">
            <h1>Manage Bank Details</h1>
        </div>
        <div class="nav">
            <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
            <a href="{{ url_for('admin_messages') }}">Messages</a>
            <a href="{{ url_for('admin_employees') }}">Employees</a>
            <a href="{{ url_for('admin_bank_details') }}">Bank Details</a>
            <a href="{{ url_for('admin_bulk_message') }}">Bulk Messaging</a>
        </div>
        <div class="container">
            {% with messages = get_flashed_messages(with_categories=true) %}
                {% if messages %}
                    {% for category, message in messages %}
                        <div class="alert {{ category }}">{{ message }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            
            <div class="section">
                <h2>Pakistani Bank Details</h2>
                <form method="POST" enctype="multipart/form-data">
                    <input type="hidden" name="country" value="Pakistan">
                    <textarea name="details" placeholder="Enter bank details...">{{ pak_bank.details if pak_bank else '' }}</textarea>
                    <input type="file" name="qr_code" accept="image/*">
                    {% if pak_bank and pak_bank.qr_path %}
                    <p>Current QR: {{ pak_bank.qr_path }}</p>
                    {% endif %}
                    <button type="submit" class="btn">Update Pakistani Details</button>
                </form>
            </div>
            
            <div class="section">
                <h2>US Bank Details</h2>
                <form method="POST" enctype="multipart/form-data">
                    <input type="hidden" name="country" value="USA">
                    <textarea name="details" placeholder="Enter bank details...">{{ us_bank.details if us_bank else '' }}</textarea>
                    <input type="file" name="qr_code" accept="image/*">
                    {% if us_bank and us_bank.qr_path %}
                    <p>Current QR: {{ us_bank.qr_path }}</p>
                    {% endif %}
                    <button type="submit" class="btn">Update US Details</button>
                </form>
            </div>
        </div>
    </body>
    </html>
    ''', pak_bank=pak_bank, us_bank=us_bank)

@app.route('/admin/bulk-message', methods=['GET', 'POST'])
@login_required
def admin_bulk_message():
    """Send bulk messages with master code verification"""
    db = get_db()
    
    if request.method == 'POST':
        master_code = request.form.get('master_code')
        
        if master_code != MASTER_CODE:
            flash('Invalid master code!', 'error')
            return redirect(url_for('admin_bulk_message'))
        
        message = request.form.get('message')
        phone_numbers = request.form.get('phone_numbers').split('\n')
        
        sent_count = 0
        skipped_count = 0
        
        for phone in phone_numbers:
            phone = phone.strip()
            if not phone:
                continue
            
            # Check if already sent in last 3 days
            three_days_ago = (datetime.now() - timedelta(days=3)).isoformat()
            existing = db.execute('SELECT * FROM bulk_history WHERE phone = ? AND sent_at > ?',
                                (phone, three_days_ago)).fetchone()
            
            if existing:
                skipped_count += 1
                continue
            
            # Send message
            result = send_whatsapp_message(phone, f"{message}\n\n*NNC News - AYZAD Private Limited*")
            
            if result:
                db.execute('INSERT INTO bulk_history (phone, sent_at) VALUES (?, ?)',
                          (phone, datetime.now().isoformat()))
                sent_count += 1
        
        db.commit()
        flash(f'Bulk message sent! Sent: {sent_count}, Skipped: {skipped_count}', 'success')
        return redirect(url_for('admin_bulk_message'))
    
    # Get bulk history
    history = db.execute('''SELECT phone, sent_at FROM bulk_history 
                           WHERE sent_at > ? 
                           ORDER BY sent_at DESC''',
                        ((datetime.now() - timedelta(days=3)).isoformat(),)).fetchall()
    db.close()
    
    return render_template_string('''
    <!DOCTYPE html>
    <html>
    <head>
        <title>Bulk Messaging</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: Arial, sans-serif; background: #f5f5f5; }
            .header { background: #007bff; color: white; padding: 20px; text-align: center; }
            .nav { background: #0056b3; padding: 10px; }
            .nav a { color: white; padding: 10px 20px; text-decoration: none; display: inline-block; }
            .nav a:hover { background: #004494; }
            .container { max-width: 1200px; margin: 20px auto; padding: 20px; }
            .section { background: white; padding: 20px; border-radius: 10px; margin-bottom: 20px; }
            textarea { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 5px; min-height: 150px; }
            input { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 5px; }
            .btn { padding: 10px 20px; background: #007bff; color: white; border: none; border-radius: 5px; cursor: pointer; }
            .btn:hover { background: #0056b3; }
            .alert { padding: 10px; margin: 10px 0; border-radius: 5px; }
            .success { background: #d4edda; color: #155724; }
            .error { background: #f8d7da; color: #721c24; }
            table { width: 100%; border-collapse: collapse; }
            th, td { padding: 12px; text-align: left; border-bottom: 1px solid #ddd; }
            th { background: #f8f9fa; }
            .warning { background: #fff3cd; color: #856404; padding: 15px; border-radius: 5px; margin: 10px 0; }
        </style>
    </head>
    <body>
        <div class="header">
            <h1>Bulk Messaging</h1>
        </div>
        <div class="nav">
            <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
            <a href="{{ url_for('admin_messages') }}">Messages</a>
            <a href="{{ url_for('admin_employees') }}">Employees</a>
            <a href="{{ url_for('admin_bank_details') }}">Bank Details</a>
            <a href="{{ url_for('admin_bulk_message') }}">Bulk Messaging</a>
        </div>
        <div class="container">
            {% with messages = get_flashed_messages(with_categories=true) %}
                {% if messages %}
                    {% for category, message in messages %}
                        <div class="alert {{ category }}">{{ message }}</div>
                    {% endfor %}
                {% endif %}
            {% endwith %}
            
            <div class="warning">
                <strong>⚠️ Important:</strong> Master code required. Numbers will be blocked from receiving duplicate messages for 3 days.
            </div>
            
            <div class="section">
                <h2>Send Bulk Message</h2>
                <form method="POST">
                    <input type="password" name="master_code" placeholder="Enter Master Code" required>
                    <textarea name="message" placeholder="Enter your message..." required></textarea>
                    <textarea name="phone_numbers" placeholder="Enter phone numbers (one per line)" required></textarea>
                    <button type="submit" class="btn" onclick="return confirm('Are you sure you want to send this bulk message?')">Send Bulk Message</button>
                </form>
            </div>
            
            <div class="section">
                <h2>Recently Messaged (Last 3 Days)</h2>
                <p>These numbers will be skipped in bulk messaging:</p>
                <table>
                    <tr>
                        <th>Phone</th>
                        <th>Sent At</th>
                    </tr>
                    {% for h in history %}
                    <tr>
                        <td>{{ h.phone }}</td>
                        <td>{{ h.sent_at }}</td>
                    </tr>
                    {% endfor %}
                </table>
            </div>
        </div>
    </body>
    </html>
    ''', history=history)

@app.route('/admin/logout')
def admin_logout():
    """Logout admin"""
    session.pop('admin_logged_in', None)
    flash('Logged out successfully', 'success')
    return redirect(url_for('admin_login'))

@app.route('/')
def index():
    """Home page"""
    return '''
    <!DOCTYPE html>
    <html>
    <head>
        <title>NNC News Bot</title>
        <style>
            body { font-family: Arial, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                   min-height: 100vh; display: flex; align-items: center; justify-content: center; margin: 0; }
            .container { text-align: center; color: white; padding: 40px; }
            h1 { font-size: 48px; margin-bottom: 20px; }
            p { font-size: 20px; margin: 10px 0; }
            .btn { display: inline-block; padding: 15px 30px; background: white; color: #667eea; 
                   text-decoration: none; border-radius: 25px; margin-top: 20px; font-weight: bold; }
            .btn:hover { background: #f0f0f0; }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>🤖 NNC News Bot</h1>
            <p>AYZAD Private Limited</p>
            <p>WhatsApp Business API Bot</p>
            <a href="/admin" class="btn">Admin Panel</a>
        </div>
    </body>
    </html>
    '''

@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)