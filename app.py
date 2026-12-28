import os
import base64
import hashlib
import hmac
import json
import sqlite3
import smtplib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from flask import Flask, render_template, request, session, redirect, url_for, jsonify

# Base directory and SQLite database path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.path.join(BASE_DIR, 'database.db')


# Load optional local .env file without extra dependencies (never overrides OS env vars)
def load_env_file():
    env_path = os.path.join(BASE_DIR, '.env')
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception as e:
        print(f"⚠️ [ENV LOAD WARNING] {e}")


load_env_file()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "palmglow_production_secret_key_2026")

ADMIN_PIN = os.environ.get("ADMIN_PIN", "palmglow2026")
COMPANY_EMAIL = os.environ.get("ALERT_EMAIL", "aashiga10806@gmail.com")
OWNER_WHATSAPP = os.environ.get("OWNER_WHATSAPP", "919047707580")
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "")

# Razorpay Configuration (set in environment variables or local .env file)
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()

# Authoritative server-side pricing (INR)
DESIGN_PRICES = {
    'Bridal': 5000,
    'Arabic': 2000,
    'Traditional': 1500,
    'Indo-Arabic': 2500,
}
CUSTOM_DESIGN_VALUES = {'5000': 5000, '2000': 2000, '1500': 1500, '2500': 2500}
CUSTOM_LENGTH_VALUES = {'1000': 1000, '500': 500, '300': 300}
GLITTER_PRICE = 300


# ------------------ RAZORPAY PAYMENT HELPERS ------------------
def is_razorpay_configured():
    return bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)


def calculate_booking_total(design_val, custom_design_price='', length='', glitter=''):
    """Computes authoritative booking amount in INR on the server."""
    if design_val in DESIGN_PRICES:
        return DESIGN_PRICES[design_val]
    if design_val == 'Customized':
        base = CUSTOM_DESIGN_VALUES.get(str(custom_design_price).strip(), 0)
        coverage = CUSTOM_LENGTH_VALUES.get(str(length).strip(), 0)
        glitter_val = str(glitter).strip().lower()
        extras = GLITTER_PRICE if glitter_val in ('300', 'yes', 'true', 'on') else 0
        return base + coverage + extras
    return 0


def create_razorpay_order(amount_inr, receipt, notes=None):
    """Creates a Razorpay order using the official REST API (zero extra packages)."""
    amount_paise = int(amount_inr) * 100
    payload = {
        'amount': amount_paise,
        'currency': 'INR',
        'receipt': str(receipt)[:40],
        'payment_capture': 1,
    }
    if notes:
        payload['notes'] = {str(k): str(v)[:250] for k, v in notes.items()}

    auth_token = base64.b64encode(
        f"{RAZORPAY_KEY_ID}:{RAZORPAY_KEY_SECRET}".encode('utf-8')
    ).decode('utf-8')

    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Basic {auth_token}',
            'Content-Type': 'application/json',
            'User-Agent': 'PalmGlow-Flask/1.0',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))


def verify_razorpay_signature(order_id, payment_id, signature):
    """Verifies Razorpay Checkout HMAC-SHA256 signature securely."""
    if not (order_id and payment_id and signature and RAZORPAY_KEY_SECRET):
        return False
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode('utf-8'),
        f"{order_id}|{payment_id}".encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(signature))


def send_booking_notifications(name, phone, email, address, date, time, event_str, design_val, total, payment_status='Pay Later', payment_id=''):
    """Logs, emails, and sends optional WhatsApp alert for a booking."""
    payment_line = f"{payment_status} ({payment_id})" if payment_id else payment_status

    print("\n" + "=" * 55)
    print("✨ [NEW BOOKING STORED IN DATABASE]")
    print(f"   Customer : {name}")
    print(f"   Phone    : {phone}")
    print(f"   Email    : {email}")
    print(f"   Date/Time: {date} at {time}")
    print(f"   Event    : {event_str}")
    print(f"   Design   : {design_val}")
    if total:
        print(f"   Total    : ₹{total}")
    print(f"   Payment  : {payment_line}")
    print(f"   Address  : {address}")
    print("   Status   : Saved to database.db successfully!")
    print("=" * 55 + "\n")

    email_html = f"""
    <h2>✨ New Booking Received - Palm Glow</h2>
    <p><strong>Customer:</strong> {name}</p>
    <p><strong>Phone:</strong> {phone}</p>
    <p><strong>Email:</strong> {email}</p>
    <p><strong>Date & Time:</strong> {date} at {time}</p>
    <p><strong>Design:</strong> {design_val}</p>
    <p><strong>Event:</strong> {event_str}</p>
    <p><strong>Total:</strong> ₹{total if total else 'Standard'}</p>
    <p><strong>Payment Status:</strong> {payment_line}</p>
    <p><strong>Address:</strong> {address}</p>
    """
    subject_prefix = "✅ Paid Booking" if payment_status == "Paid" else "✨ New Booking"
    send_email_alert(f"{subject_prefix} from {name} ({date})", email_html)

    send_whatsapp_alert(
        f"{subject_prefix} from {name}!\n"
        f"Phone: {phone}\n"
        f"Date: {date} at {time}\n"
        f"Design: {design_val}\n"
        f"Total: ₹{total}\n"
        f"Payment: {payment_line}"
    )


def build_booking_wa_url(name, phone, date, time, design_val, event_str, total, address, payment_status='Pay Later', payment_id=''):
    payment_text = f"Paid Online ✅ (ID: {payment_id})" if payment_status == 'Paid' and payment_id else payment_status
    wa_msg = (
        f"✨ *New Booking Request - Palm Glow* ✨\n\n"
        f"👤 *Customer:* {name}\n"
        f"📞 *Phone:* {phone}\n"
        f"📅 *Date & Time:* {date} at {time}\n"
        f"🎨 *Design:* {design_val}\n"
        f"🎉 *Event:* {event_str}\n"
        f"💰 *Total:* ₹{total if total else 'Standard'}\n"
        f"💳 *Payment:* {payment_text}\n"
        f"📍 *Address:* {address or 'N/A'}\n\n"
        f"Hello Palm Glow, please confirm my appointment!"
    )
    return f"https://wa.me/{OWNER_WHATSAPP}?text={urllib.parse.quote(wa_msg)}"


# ------------------ WHATSAPP NOTIFICATION SERVICE ------------------
def send_whatsapp_alert(message_text):
    """
    Sends an automated WhatsApp alert to the business owner via CallMeBot (if API key configured).
    Fails safely without breaking user requests if credentials aren't set.
    """
    if not CALLMEBOT_APIKEY:
        return False
    try:
        encoded = urllib.parse.quote(message_text)
        url = f"https://api.callmebot.com/whatsapp.php?phone={OWNER_WHATSAPP}&text={encoded}&apikey={CALLMEBOT_APIKEY}"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(f"📲 [WHATSAPP ALERT SENT] to {OWNER_WHATSAPP}")
            return True
    except Exception as e:
        print(f"⚠️ [WHATSAPP ALERT FAILED] {e}")
        return False


# ------------------ EMAIL NOTIFICATION SERVICE ------------------
def send_email_alert(subject, body_html):
    """
    Sends an instant email notification to the business owner.
    Configurable via Replit Secrets (MAIL_USERNAME and MAIL_PASSWORD).
    Fails safely without breaking user requests if credentials aren't set.
    """
    sender = os.environ.get("MAIL_USERNAME")
    password = os.environ.get("MAIL_PASSWORD")
    recipient = COMPANY_EMAIL

    if not sender or not password:
        # Email credentials not yet configured in Replit Secrets
        print("💡 [EMAIL NOTICE] Set MAIL_USERNAME and MAIL_PASSWORD in Replit Secrets for automatic Gmail alerts.")
        return False

    try:
        msg = MIMEMultipart()
        msg["From"] = f"Palm Glow Notifications <{sender}>"
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.attach(MIMEText(body_html, "html"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(sender, password)
            server.sendmail(sender, recipient, msg.as_string())
        print(f"📧 [EMAIL DELIVERED] Alert sent to {recipient}")
        return True
    except Exception as e:
        print(f"⚠️ [EMAIL FAILED] {e}")
        return False


# ------------------ DATABASE INITIALIZATION ------------------
def init_db():
    """Initializes and migrates database tables so no data or columns are lost."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 1. Bookings Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            phone TEXT,
            email TEXT,
            address TEXT,
            date TEXT,
            time TEXT,
            event TEXT,
            design TEXT,
            length TEXT,
            glitter TEXT,
            total TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Safely migrate existing bookings table if created with old schema
    cursor.execute("PRAGMA table_info(bookings)")
    existing_booking_cols = [col[1] for col in cursor.fetchall()]
    all_booking_cols = [
        'name', 'phone', 'email', 'address', 'date', 'time', 'event',
        'design', 'length', 'glitter', 'total', 'created_at',
        'payment_status', 'payment_method', 'amount_paid',
        'razorpay_order_id', 'razorpay_payment_id', 'razorpay_signature',
    ]
    for col in all_booking_cols:
        if col not in existing_booking_cols:
            cursor.execute(f"ALTER TABLE bookings ADD COLUMN {col} TEXT")

    # 2. Contacts Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            email TEXT,
            subject TEXT,
            message TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Safely migrate existing contacts table
    cursor.execute("PRAGMA table_info(contacts)")
    existing_contact_cols = [col[1] for col in cursor.fetchall()]
    all_contact_cols = ['subject', 'created_at']
    for col in all_contact_cols:
        if col not in existing_contact_cols:
            cursor.execute(f"ALTER TABLE contacts ADD COLUMN {col} TEXT")

    # Backfill missing created_at and payment defaults on existing records
    cursor.execute("UPDATE bookings SET created_at = '11 Nov 2026, 12:00 PM' WHERE created_at IS NULL OR created_at = ''")
    cursor.execute("UPDATE bookings SET payment_status = 'Pay Later' WHERE payment_status IS NULL OR payment_status = ''")
    cursor.execute("UPDATE bookings SET payment_method = 'Pay Later' WHERE payment_method IS NULL OR payment_method = ''")
    cursor.execute("UPDATE bookings SET amount_paid = '0' WHERE amount_paid IS NULL OR amount_paid = ''")
    cursor.execute("UPDATE contacts SET created_at = '11 Nov 2026, 12:00 PM' WHERE created_at IS NULL OR created_at = ''")

    conn.commit()
    conn.close()


# Ensure tables are ready at startup (both local and under Gunicorn on Replit)
init_db()


# ------------------ PUBLIC CLIENT ROUTES ------------------

@app.route('/', endpoint='home')
@app.route('/', endpoint='index')
def home():
    return render_template('index.html')


@app.route('/design')
def design():
    return render_template('design.html')


@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/contact')
def contact():
    return render_template('contact.html')


@app.route('/discover')
def discover():
    return render_template('discover.html')


@app.route('/book')
def booking():
    return render_template('book.html',
                           design_prices=DESIGN_PRICES,
                           razorpay_key_id=RAZORPAY_KEY_ID,
                           razorpay_enabled=is_razorpay_configured())


@app.route('/terms')
def terms():
    return render_template('terms.html')


@app.route('/privacy')
def privacy():
    return render_template('privacy.html')


# ------------------ CUSTOMIZED DESIGN FLOW ------------------

@app.route('/customized', methods=['GET', 'POST'])
def customized():
    if request.method == 'POST':
        design_val = request.form.get('design')
        length = request.form.get('length')
        glitter = request.form.get('glitter') or "No"
        total = calculate_booking_total('Customized', design_val, length, glitter)

        print("\n" + "-" * 50)
        print("🎨 [CUSTOM DESIGN SELECTED]")
        print(f"   Design : {design_val}")
        print(f"   Length : {length}")
        print(f"   Glitter: {glitter}")
        print(f"   Total  : ₹{total}")
        print("-" * 50 + "\n")

        return render_template('book.html',
                               design='Customized',
                               custom_design_price=design_val,
                               length=length,
                               glitter=glitter,
                               total=str(total),
                               design_prices=DESIGN_PRICES,
                               razorpay_key_id=RAZORPAY_KEY_ID,
                               razorpay_enabled=is_razorpay_configured())

    return render_template('customized.html')


# ------------------ CONFIRM BOOKING (PAY LATER FLOW) ------------------

@app.route('/confirm', methods=['POST'])
def confirm():
    name = request.form.get('name', '').strip()
    phone = request.form.get('phone', '').strip()
    email = request.form.get('email', '').strip()
    address = request.form.get('address', '').strip()
    date = request.form.get('date', '').strip()
    time = request.form.get('time', '').strip()
    design_val = request.form.get('design', '').strip()
    custom_design_price = request.form.get('custom_design_price', '').strip()
    length = request.form.get('length', '').strip()
    glitter = request.form.get('glitter', '').strip()

    events = request.form.getlist('event')
    other_event = request.form.get('other_event', '').strip()
    if other_event:
        events.append(f"Other: {other_event}")
    event_str = ", ".join(events) if events else "General"

    computed_total = calculate_booking_total(design_val, custom_design_price, length, glitter)
    total = str(computed_total) if computed_total > 0 else request.form.get('total', '').strip()

    # 1. Save to SQLite database with exact booking timestamp
    booked_on = datetime.now().strftime("%d %b %Y, %I:%M %p")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO bookings (
            name, phone, email, address, date, time, event, design,
            length, glitter, total, created_at,
            payment_status, payment_method, amount_paid
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        name, phone, email, address, date, time, event_str, design_val,
        length, glitter, total, booked_on,
        'Pay Later', 'Pay Later', '0'
    ))
    conn.commit()
    conn.close()

    # 2. Log + Email + Optional WhatsApp alert
    send_booking_notifications(
        name, phone, email, address, date, time, event_str, design_val, total,
        payment_status='Pay Later'
    )

    wa_url = build_booking_wa_url(
        name, phone, date, time, design_val, event_str, total, address,
        payment_status='Pay Later'
    )

    return render_template('success.html',
                           title="Booking Confirmed",
                           headline=f"Thank You, {name}!",
                           message="Your appointment request has been registered. Please send your details to our WhatsApp to instantly confirm your slot!",
                           wa_url=wa_url,
                           details={
                               'Customer Name': name,
                               'Phone': phone,
                               'Appointment Date': f"{date} at {time}",
                               'Design': design_val,
                               'Event Type': event_str,
                               'Estimated Total': f"₹{total}" if total else "Standard Pricing",
                               'Payment Status': 'Pay Later (At Appointment)',
                               'Address': address
                           })


# ------------------ RAZORPAY PAYMENT ROUTES ------------------

@app.route('/create-order', methods=['POST'])
def create_order():
    if not is_razorpay_configured():
        return jsonify({
            'ok': False,
            'error': 'Online payment is not configured yet. Please choose Pay Later or contact us on WhatsApp.'
        }), 503

    data = request.get_json(silent=True) or request.form
    name = str(data.get('name', '')).strip()
    phone = str(data.get('phone', '')).strip()
    email = str(data.get('email', '')).strip()
    address = str(data.get('address', '')).strip()
    date = str(data.get('date', '')).strip()
    time = str(data.get('time', '')).strip()
    design_val = str(data.get('design', '')).strip()
    custom_design_price = str(data.get('custom_design_price', '')).strip()
    length = str(data.get('length', '')).strip()
    glitter = str(data.get('glitter', '')).strip()

    raw_events = data.get('event', [])
    if isinstance(raw_events, str):
        events = [e.strip() for e in raw_events.split(',') if e.strip()]
    elif isinstance(raw_events, list):
        events = [str(e).strip() for e in raw_events if str(e).strip()]
    else:
        events = []

    other_event = str(data.get('other_event', '')).strip()
    if other_event:
        events.append(f"Other: {other_event}")
    event_str = ", ".join(events) if events else "General"

    if not all([name, phone, email, address, date, time, design_val]):
        return jsonify({
            'ok': False,
            'error': 'Please fill in all required booking details before paying.'
        }), 400

    amount_inr = calculate_booking_total(design_val, custom_design_price, length, glitter)
    if amount_inr <= 0:
        return jsonify({
            'ok': False,
            'error': 'Please select a valid design package with a price before paying online.'
        }), 400

    # 1. Insert pending booking record
    booked_on = datetime.now().strftime("%d %b %Y, %I:%M %p")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO bookings (
            name, phone, email, address, date, time, event, design,
            length, glitter, total, created_at,
            payment_status, payment_method, amount_paid
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        name, phone, email, address, date, time, event_str, design_val,
        length, glitter, str(amount_inr), booked_on,
        'Pending', 'Razorpay', '0'
    ))
    booking_id = cursor.lastrowid
    conn.commit()

    # 2. Create Razorpay Order
    try:
        order = create_razorpay_order(
            amount_inr=amount_inr,
            receipt=f"palmglow_{booking_id}",
            notes={
                'booking_id': booking_id,
                'customer': name,
                'design': design_val,
                'date': date,
            },
        )
    except urllib.error.HTTPError as e:
        err_body = ''
        try:
            err_body = e.read().decode('utf-8')
        except Exception:
            pass
        print(f"⚠️ [RAZORPAY HTTP ERROR] {e.code}: {err_body}")
        cursor.execute("UPDATE bookings SET payment_status = 'Failed' WHERE id = ?", (booking_id,))
        conn.commit()
        conn.close()
        return jsonify({
            'ok': False,
            'error': 'Could not create payment order with Razorpay. Please verify Razorpay API keys or try again.'
        }), 502
    except Exception as e:
        print(f"⚠️ [RAZORPAY ORDER ERROR] {e}")
        cursor.execute("UPDATE bookings SET payment_status = 'Failed' WHERE id = ?", (booking_id,))
        conn.commit()
        conn.close()
        return jsonify({
            'ok': False,
            'error': 'Unable to reach Razorpay payment server right now. Please try again or choose Pay Later.'
        }), 502

    order_id = order.get('id', '')
    cursor.execute(
        "UPDATE bookings SET razorpay_order_id = ? WHERE id = ?",
        (order_id, booking_id)
    )
    conn.commit()
    conn.close()

    session['pending_booking_id'] = booking_id

    return jsonify({
        'ok': True,
        'key_id': RAZORPAY_KEY_ID,
        'order_id': order_id,
        'amount': order.get('amount', amount_inr * 100),
        'currency': order.get('currency', 'INR'),
        'booking_id': booking_id,
        'name': 'Palm Glow Mehndi Arts',
        'description': f"{design_val} Mehndi Booking (#{booking_id})",
        'prefill': {
            'name': name,
            'email': email,
            'contact': phone,
        },
    })


@app.route('/verify-payment', methods=['POST'])
def verify_payment():
    if not is_razorpay_configured():
        return jsonify({'ok': False, 'error': 'Razorpay is not configured.'}), 503

    data = request.get_json(silent=True) or request.form
    order_id = str(data.get('razorpay_order_id', '')).strip()
    payment_id = str(data.get('razorpay_payment_id', '')).strip()
    signature = str(data.get('razorpay_signature', '')).strip()

    if not (order_id and payment_id and signature):
        return jsonify({'ok': False, 'error': 'Missing payment verification details.'}), 400

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM bookings WHERE razorpay_order_id = ?", (order_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'ok': False, 'error': 'Booking order not found.'}), 404

    # Idempotency: return success if this exact payment was already verified
    if booking['payment_status'] == 'Paid' and booking['razorpay_payment_id'] == payment_id:
        conn.close()
        session['last_booking_id'] = booking['id']
        return jsonify({'ok': True, 'redirect_url': url_for('booking_success')})

    if not verify_razorpay_signature(order_id, payment_id, signature):
        cursor.execute(
            "UPDATE bookings SET payment_status = 'Failed', razorpay_payment_id = ? WHERE id = ?",
            (payment_id, booking['id'])
        )
        conn.commit()
        conn.close()
        return jsonify({'ok': False, 'error': 'Payment signature verification failed. Please contact support.'}), 400

    cursor.execute('''
        UPDATE bookings
        SET payment_status = 'Paid',
            payment_method = 'Razorpay',
            amount_paid = total,
            razorpay_payment_id = ?,
            razorpay_signature = ?
        WHERE id = ?
    ''', (payment_id, signature, booking['id']))
    conn.commit()
    conn.close()

    session['last_booking_id'] = booking['id']

    send_booking_notifications(
        booking['name'], booking['phone'], booking['email'], booking['address'],
        booking['date'], booking['time'], booking['event'], booking['design'],
        booking['total'], payment_status='Paid', payment_id=payment_id
    )

    return jsonify({
        'ok': True,
        'redirect_url': url_for('booking_success'),
    })


@app.route('/payment-failed', methods=['POST'])
def payment_failed():
    data = request.get_json(silent=True) or {}
    order_id = str(data.get('order_id', '')).strip()
    if order_id:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE bookings SET payment_status = 'Failed' WHERE razorpay_order_id = ? AND payment_status != 'Paid'",
            (order_id,)
        )
        conn.commit()
        conn.close()
    return jsonify({'ok': True})


@app.route('/booking-success')
def booking_success():
    booking_id = session.get('last_booking_id')
    if not booking_id:
        return redirect(url_for('booking'))

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,))
    b = cursor.fetchone()
    conn.close()

    if not b:
        return redirect(url_for('booking'))

    is_paid = b['payment_status'] == 'Paid'
    wa_url = build_booking_wa_url(
        b['name'], b['phone'], b['date'], b['time'], b['design'], b['event'],
        b['total'], b['address'], payment_status=b['payment_status'] or 'Pay Later',
        payment_id=b['razorpay_payment_id'] or ''
    )

    details = {
        'Booking ID': f"#{b['id']}",
        'Customer Name': b['name'],
        'Phone': b['phone'],
        'Appointment Date': f"{b['date']} at {b['time']}",
        'Design': b['design'],
        'Event Type': b['event'],
        'Total Amount': f"₹{b['total']}" if b['total'] else "Standard Pricing",
        'Payment Status': 'Paid Online (Razorpay)' if is_paid else (b['payment_status'] or 'Pay Later'),
    }
    if b['razorpay_payment_id']:
        details['Payment ID'] = b['razorpay_payment_id']
    if b['address']:
        details['Address'] = b['address']

    return render_template('success.html',
                           title="Payment Successful" if is_paid else "Booking Confirmed",
                           headline=f"Thank You, {b['name']}!",
                           message=(
                               "Your online payment is verified and your appointment is confirmed! Send your details to our WhatsApp for quick coordination."
                               if is_paid else
                               "Your appointment request has been registered. Please send your details to our WhatsApp to confirm your slot!"
                           ),
                           wa_url=wa_url,
                           is_paid=is_paid,
                           details=details)


# ------------------ CONTACT FORM SUBMISSION ------------------

@app.route('/contact_submit', methods=['POST'])
def contact_submit():
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip()
    subject = request.form.get('subject', '').strip()
    message = request.form.get('message', '').strip()

    # 1. Save to SQLite database with exact message timestamp
    sent_on = datetime.now().strftime("%d %b %Y, %I:%M %p")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO contacts (name, email, subject, message, created_at)
        VALUES (?, ?, ?, ?, ?)
    ''', (name, email, subject, message, sent_on))
    conn.commit()
    conn.close()

    # 2. Terminal Activity Logging
    print("\n" + "=" * 55)
    print("📩 [NEW CONTACT MESSAGE STORED IN DATABASE]")
    print(f"   From   : {name} ({email})")
    print(f"   Subject: {subject}")
    print(f"   Message: {message}")
    print("   Status : Saved to database.db successfully!")
    print("=" * 55 + "\n")

    # 3. Trigger Email & WhatsApp Alert
    email_html = f"""
    <h2>📩 New Contact Message - Palm Glow</h2>
    <p><strong>Name:</strong> {name}</p>
    <p><strong>Email:</strong> {email}</p>
    <p><strong>Subject:</strong> {subject}</p>
    <p><strong>Message:</strong></p>
    <blockquote>{message}</blockquote>
    <hr>
    <p><a href="mailto:{email}?subject=Re: {subject}">Reply to Customer</a></p>
    """
    send_email_alert(f"📩 Contact Message from {name}: {subject}", email_html)

    # WhatsApp message pre-composed for inquiry
    wa_msg = (
        f"📩 *New Website Inquiry - Palm Glow* 📩\n\n"
        f"👤 *From:* {name}\n"
        f"📧 *Email:* {email}\n"
        f"📌 *Subject:* {subject}\n"
        f"💬 *Message:* {message}\n\n"
        f"Hello Palm Glow, I sent an inquiry through your website."
    )
    wa_url = f"https://wa.me/{OWNER_WHATSAPP}?text={urllib.parse.quote(wa_msg)}"
    send_whatsapp_alert(f"📩 Message from {name} ({subject}): {message}")

    return render_template('success.html',
                           title="Message Sent",
                           headline=f"Thank You, {name}!",
                           message="Your message has been sent and stored. Click below to chat with us directly on WhatsApp!",
                           wa_url=wa_url,
                           details={
                               'Name': name,
                               'Email': email,
                               'Subject': subject,
                               'Message': message
                           })


# ------------------ SECURE COMPANY BUSINESS ACCOUNT & DASHBOARD ------------------

@app.route('/business', methods=['GET', 'POST'])
@app.route('/admin', methods=['GET', 'POST'])
def admin():
    # Handle Login Form
    if request.method == 'POST':
        pin = request.form.get('pin', '').strip()
        if pin == ADMIN_PIN:
            session['admin_logged_in'] = True
            return redirect(url_for('admin'))
        else:
            return render_admin_login(error="Incorrect PIN. Please try again.")

    # Check Login Status or query param override
    pin_arg = request.args.get('pin', '')
    if pin_arg == ADMIN_PIN:
        session['admin_logged_in'] = True

    if not session.get('admin_logged_in'):
        return render_admin_login()

    # Load Data from Database
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM bookings ORDER BY id DESC")
    bookings = cursor.fetchall()
    cursor.execute("SELECT * FROM contacts ORDER BY id DESC")
    contacts = cursor.fetchall()
    conn.close()

    return render_admin_dashboard(bookings, contacts)


@app.route('/admin/delete_booking/<int:booking_id>', methods=['POST'])
def delete_booking(booking_id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin'))
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))


@app.route('/admin/delete_contact/<int:contact_id>', methods=['POST'])
def delete_contact(contact_id):
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin'))
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))


@app.route('/admin/clear_bookings', methods=['POST'])
def clear_bookings():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin'))
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM bookings")
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))


@app.route('/admin/clear_contacts', methods=['POST'])
def clear_contacts():
    if not session.get('admin_logged_in'):
        return redirect(url_for('admin'))
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM contacts")
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin'))


# Backwards compatibility routes redirect to admin
@app.route('/view_bookings')
def view_bookings():
    return redirect(url_for('admin'))

@app.route('/view_contacts')
def view_contacts():
    return redirect(url_for('admin'))


# ------------------ ADMIN HTML TEMPLATES (BUILT-IN) ------------------

def render_admin_login(error=None):
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Business Portal Login - Palm Glow</title>
        <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    </head>
    <body class="bg-light d-flex align-items-center min-vh-100">
        <div class="container px-3">
            <div class="row justify-content-center">
                <div class="col-12 col-sm-8 col-md-5 col-lg-4">
                    <div class="card shadow border-0 rounded-4 p-4 text-center bg-white">
                        <div class="mb-3">
                            <i class="fa-solid fa-shield-halved text-warning" style="font-size: 3rem;"></i>
                        </div>
                        <h3 class="fw-bold mb-1" style="color: maroon;">Palm Glow Business Portal</h3>
                        <p class="text-muted small mb-4">Owner & Management Access</p>

                        {"<div class='alert alert-danger py-2 small'>" + error + "</div>" if error else ""}

                        <form method="POST" action="">
                            <div class="mb-3">
                                <input type="password" name="pin" class="form-control text-center py-2 fs-5" placeholder="Enter Business PIN" required autofocus>
                            </div>
                            <button type="submit" class="btn text-white w-100 py-3 fw-bold shadow-sm" style="background-color: maroon; border-radius: 10px;">
                                <i class="fa-solid fa-lock-open me-2"></i> Unlock Dashboard
                            </button>
                        </form>
                        <div class="mt-4 pt-3 border-top">
                            <a href="/" class="text-decoration-none text-muted small">← Return to Website</a>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </body>
    </html>
    """


def render_admin_dashboard(bookings, contacts):
    # Desktop Table Rows
    bookings_table_rows = ""
    # Mobile Card Elements
    bookings_mobile_cards = ""
    total_paid_revenue = 0

    for r in bookings:
        clean_phone = (r['phone'] or '').replace('+', '').replace(' ', '').replace('-', '')
        wa_link = f"https://wa.me/{clean_phone}?text=Hello%20{r['name']},%20this%20is%20Palm%20Glow%20Mehandi%20Arts%20regarding%20your%20booking%20for%20{r['date']}." if clean_phone else "#"
        call_link = f"tel:{clean_phone}" if clean_phone else "#"
        mail_link = f"mailto:{r['email']}" if r['email'] else "#"

        pay_status = (r['payment_status'] or 'Pay Later') if 'payment_status' in r.keys() else 'Pay Later'
        pay_id = (r['razorpay_payment_id'] or '') if 'razorpay_payment_id' in r.keys() else ''
        amt_paid_raw = (r['amount_paid'] or '0') if 'amount_paid' in r.keys() else '0'

        if pay_status == 'Paid':
            try:
                total_paid_revenue += int(float(amt_paid_raw or r['total'] or 0))
            except Exception:
                pass
            pay_badge = f'<span class="badge bg-success"><i class="fa-solid fa-circle-check me-1"></i>Paid</span>'
        elif pay_status == 'Pending':
            pay_badge = '<span class="badge bg-warning text-dark"><i class="fa-solid fa-clock me-1"></i>Pending</span>'
        elif pay_status == 'Failed':
            pay_badge = '<span class="badge bg-danger"><i class="fa-solid fa-circle-xmark me-1"></i>Failed</span>'
        else:
            pay_badge = '<span class="badge bg-secondary">Pay Later</span>'

        pay_id_html = f'<div class="small text-muted mt-1" style="font-size: 0.72rem; word-break: break-all;">{pay_id}</div>' if pay_id else ''

        # Desktop row
        bookings_table_rows += f"""
        <tr>
            <td><strong>#{r['id']}</strong></td>
            <td>
                <div class="fw-bold">{r['name'] or 'Anonymous'}</div>
                <small class="text-muted"><i class="fa-solid fa-location-dot me-1"></i>{r['address'] or 'N/A'}</small>
            </td>
            <td>
                <div><a href="{call_link}" class="text-decoration-none"><i class="fa-solid fa-phone me-1"></i>{r['phone'] or 'N/A'}</a></div>
                <small><a href="{mail_link}" class="text-muted text-decoration-none">{r['email'] or ''}</a></small>
            </td>
            <td>
                <div class="fw-semibold text-primary"><i class="fa-regular fa-clock me-1"></i>{r['created_at'] or 'Recent'}</div>
                <small class="text-muted">Form Submitted</small>
            </td>
            <td>
                <div class="fw-semibold">{r['date'] or 'TBD'}</div>
                <small class="text-muted">{r['time'] or ''}</small>
            </td>
            <td><span class="badge bg-warning text-dark">{r['design'] or 'Standard'}</span></td>
            <td><span class="badge bg-secondary">{r['event'] or 'General'}</span></td>
            <td class="fw-bold text-success fs-6">₹{r['total'] or '0'}</td>
            <td>
                {pay_badge}
                {pay_id_html}
            </td>
            <td>
                <div class="d-flex gap-1 align-items-center">
                    <a href="{wa_link}" target="_blank" class="btn btn-sm btn-outline-success" title="WhatsApp Customer">
                        <i class="fa-brands fa-whatsapp"></i> Chat
                    </a>
                    <a href="{call_link}" class="btn btn-sm btn-outline-primary" title="Call Customer">
                        <i class="fa-solid fa-phone"></i>
                    </a>
                    <form method="POST" action="/admin/delete_booking/{r['id']}" onsubmit="return confirm('Delete appointment #{r['id']} for {r['name']} permanently?');" class="d-inline">
                        <button type="submit" class="btn btn-sm btn-danger text-white px-2" title="Delete Booking">
                            <i class="fa-solid fa-trash-can"></i> Delete
                        </button>
                    </form>
                </div>
            </td>
        </tr>
        """

        # Mobile Card
        bookings_mobile_cards += f"""
        <div class="card shadow-sm border rounded-3 p-3 mb-3 bg-white">
            <div class="d-flex justify-content-between align-items-start mb-2">
                <div>
                    <span class="badge bg-dark me-1">#{r['id']}</span>
                    <strong class="fs-5 text-dark">{r['name'] or 'Anonymous'}</strong>
                </div>
                <div class="text-end">
                    <span class="badge bg-success fs-6">₹{r['total'] or '0'}</span>
                    <div class="mt-1">{pay_badge}</div>
                </div>
            </div>

            {f"<div class='small text-success mb-2'><i class='fa-solid fa-receipt me-1'></i><strong>Payment ID:</strong> {pay_id}</div>" if pay_id else ""}

            <div class="p-2 mb-2 rounded bg-light border-start border-primary border-3">
                <small class="text-muted d-block fw-semibold">Customer Booked On (Submission Time):</small>
                <div class="fw-bold text-primary"><i class="fa-regular fa-clock me-1"></i>{r['created_at'] or 'Recent'}</div>
            </div>

            <div class="small text-muted mb-2">
                <div><i class="fa-solid fa-calendar me-2 text-warning"></i><strong>Appointment Slot:</strong> {r['date'] or 'TBD'} at {r['time'] or 'TBD'}</div>
                <div><i class="fa-solid fa-paint-brush me-2 text-warning"></i><strong>Design:</strong> <span class="badge bg-warning text-dark">{r['design'] or 'Standard'}</span></div>
                <div><i class="fa-solid fa-tag me-2 text-warning"></i><strong>Event:</strong> {r['event'] or 'General'}</div>
                <div><i class="fa-solid fa-location-dot me-2 text-warning"></i><strong>Address:</strong> {r['address'] or 'N/A'}</div>
                <div><i class="fa-solid fa-phone me-2 text-warning"></i><strong>Phone:</strong> {r['phone'] or 'N/A'}</div>
                {f"<div><i class='fa-solid fa-envelope me-2 text-warning'></i><strong>Email:</strong> {r['email']}</div>" if r['email'] else ""}
            </div>

            <div class="d-flex gap-2 pt-2 border-top">
                <a href="{wa_link}" target="_blank" class="btn btn-success btn-sm flex-fill fw-semibold">
                    <i class="fa-brands fa-whatsapp me-1"></i> WhatsApp
                </a>
                <a href="{call_link}" class="btn btn-primary btn-sm flex-fill fw-semibold">
                    <i class="fa-solid fa-phone me-1"></i> Call
                </a>
                <form method="POST" action="/admin/delete_booking/{r['id']}" onsubmit="return confirm('Delete appointment #{r['id']} for {r['name']} permanently?');" class="d-inline">
                    <button type="submit" class="btn btn-danger text-white btn-sm px-3 fw-semibold" title="Delete Booking">
                        <i class="fa-solid fa-trash-can me-1"></i> Delete
                    </button>
                </form>
            </div>
        </div>
        """

    contacts_table_rows = ""
    contacts_mobile_cards = ""

    for c in contacts:
        reply_link = f"mailto:{c['email']}?subject=Re: {c['subject'] or 'Inquiry'}" if c['email'] else "#"

        # Desktop row
        contacts_table_rows += f"""
        <tr>
            <td><strong>#{c['id']}</strong></td>
            <td class="fw-bold">{c['name'] or 'N/A'}</td>
            <td><a href="{reply_link}">{c['email'] or 'N/A'}</a></td>
            <td><span class="badge bg-info text-dark">{c['subject'] or 'General Inquiry'}</span></td>
            <td>{c['message'] or ''}</td>
            <td class="small text-muted">{c['created_at'] or ''}</td>
            <td>
                <div class="d-flex gap-1 align-items-center">
                    <a href="{reply_link}" class="btn btn-sm btn-outline-primary" title="Reply Email">
                        <i class="fa-solid fa-reply"></i> Reply
                    </a>
                    <form method="POST" action="/admin/delete_contact/{c['id']}" onsubmit="return confirm('Delete message #{c['id']} from {c['name']}?');" class="d-inline">
                        <button type="submit" class="btn btn-sm btn-danger text-white px-2" title="Delete Message">
                            <i class="fa-solid fa-trash-can"></i> Delete
                        </button>
                    </form>
                </div>
            </td>
        </tr>
        """

        # Mobile Card
        contacts_mobile_cards += f"""
        <div class="card shadow-sm border rounded-3 p-3 mb-3 bg-white">
            <div class="d-flex justify-content-between align-items-start mb-2">
                <div>
                    <span class="badge bg-dark me-1">#{c['id']}</span>
                    <strong class="fs-6 text-dark">{c['name'] or 'N/A'}</strong>
                </div>
                <span class="badge bg-info text-dark">{c['subject'] or 'Inquiry'}</span>
            </div>
            <div class="small text-muted mb-2">
                <div><i class="fa-solid fa-envelope me-2 text-primary"></i>{c['email'] or 'No email'}</div>
                <div class="p-2 rounded bg-light mt-2 text-dark border">
                    "{c['message'] or 'No message text'}"
                </div>
                <div class="text-end small text-muted mt-1">{c['created_at'] or ''}</div>
            </div>
            <div class="d-flex gap-2 pt-2 border-top">
                <a href="{reply_link}" class="btn btn-primary btn-sm flex-fill fw-semibold">
                    <i class="fa-solid fa-reply me-1"></i> Reply
                </a>
                <form method="POST" action="/admin/delete_contact/{c['id']}" onsubmit="return confirm('Delete message #{c['id']} permanently?');" class="d-inline">
                    <button type="submit" class="btn btn-danger text-white btn-sm px-3 fw-semibold" title="Delete Message">
                        <i class="fa-solid fa-trash-can me-1"></i> Delete
                    </button>
                </form>
            </div>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Palm Glow - Business Management</title>
        <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
        <style>
            body {{
                background-color: #f7f8fc;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            }}
            .metric-card {{
                border-radius: 14px;
                border: none;
                transition: transform 0.2s ease;
            }}
            .metric-card:hover {{
                transform: translateY(-3px);
            }}
            .nav-pills .nav-link.active {{
                background-color: maroon !important;
            }}
            .nav-pills .nav-link {{
                color: #555;
            }}
        </style>
    </head>
    <body>
        <nav class="navbar navbar-dark px-3 py-2 shadow" style="background: linear-gradient(145deg, #180208, #2a040e); border-bottom: 2px solid goldenrod;">
            <div class="container-fluid d-flex justify-content-between align-items-center">
                <span class="navbar-brand mb-0 h1 fw-bold fs-5">
                    <i class="fa-brands fa-sketch text-warning me-2"></i> Palm Glow Business Portal
                </span>
                <div>
                    <a href="/" target="_blank" class="btn btn-sm btn-outline-light me-1">
                        <i class="fa-solid fa-globe me-1"></i> Website
                    </a>
                    <a href="/admin/logout" class="btn btn-sm btn-danger">
                        <i class="fa-solid fa-right-from-bracket"></i> Logout
                    </a>
                </div>
            </div>
        </nav>

        <div class="container my-4 px-3">
            <!-- Metrics Cards -->
            <div class="row g-3 mb-4">
                <div class="col-6 col-md-4">
                    <div class="card metric-card shadow-sm border-start border-warning border-4 p-3 bg-white">
                        <div class="d-flex justify-content-between align-items-center">
                            <div>
                                <div class="text-muted small fw-semibold">APPOINTMENTS</div>
                                <div class="fs-2 fw-bold text-dark">{len(bookings)}</div>
                            </div>
                            <i class="fa-solid fa-calendar-check text-warning fs-2"></i>
                        </div>
                    </div>
                </div>

                <div class="col-6 col-md-4">
                    <div class="card metric-card shadow-sm border-start border-primary border-4 p-3 bg-white">
                        <div class="d-flex justify-content-between align-items-center">
                            <div>
                                <div class="text-muted small fw-semibold">MESSAGES</div>
                                <div class="fs-2 fw-bold text-dark">{len(contacts)}</div>
                            </div>
                            <i class="fa-solid fa-envelope-open-text text-primary fs-2"></i>
                        </div>
                    </div>
                </div>

                <div class="col-12 col-md-4">
                    <div class="card metric-card shadow-sm border-start border-success border-4 p-3 bg-white">
                        <div class="d-flex justify-content-between align-items-center">
                            <div>
                                <div class="text-muted small fw-semibold">ONLINE REVENUE (PAID)</div>
                                <div class="fs-2 fw-bold text-success">₹{total_paid_revenue}</div>
                            </div>
                            <i class="fa-solid fa-indian-rupee-sign text-success fs-2"></i>
                        </div>
                    </div>
                </div>
            </div>

            <!-- Tabbed View -->
            <div class="card shadow-sm border-0 rounded-4 p-3 p-md-4 bg-white">
                <div class="d-flex flex-wrap justify-content-between align-items-center mb-3">
                    <ul class="nav nav-pills" id="adminTabs" role="tablist">
                        <li class="nav-item" role="presentation">
                            <button class="nav-link active fw-semibold" id="bookings-tab" data-bs-toggle="pill" data-bs-target="#bookings-pane" type="button">
                                <i class="fa-solid fa-calendar-days me-1"></i> Bookings ({len(bookings)})
                            </button>
                        </li>
                        <li class="nav-item ms-2" role="presentation">
                            <button class="nav-link fw-semibold" id="contacts-tab" data-bs-toggle="pill" data-bs-target="#contacts-pane" type="button">
                                <i class="fa-solid fa-message me-1"></i> Messages ({len(contacts)})
                            </button>
                        </li>
                    </ul>

                    <!-- Bulk Clear Options -->
                    <div class="mt-2 mt-sm-0">
                        <form method="POST" action="/admin/clear_bookings" onsubmit="return confirm('⚠️ CAUTION: Delete ALL {len(bookings)} bookings? This cannot be undone.');" class="d-inline">
                            <button type="submit" class="btn btn-outline-danger btn-sm" title="Clear all bookings">
                                <i class="fa-solid fa-trash-can me-1"></i> Clear Bookings
                            </button>
                        </form>
                    </div>
                </div>

                <div class="tab-content" id="adminTabsContent">
                    <!-- Bookings Pane -->
                    <div class="tab-pane fade show active" id="bookings-pane" role="tabpanel">
                        <!-- Desktop Table View -->
                        <div class="table-responsive d-none d-md-block">
                            <table class="table table-hover align-middle">
                                <thead class="table-light">
                                    <tr>
                                        <th>ID</th>
                                        <th>Client</th>
                                        <th>Contact Info</th>
                                        <th>Booked When?</th>
                                        <th>Appointment Slot</th>
                                        <th>Design</th>
                                        <th>Event</th>
                                        <th>Price</th>
                                        <th>Payment</th>
                                        <th>Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {bookings_table_rows if bookings_table_rows else "<tr><td colspan='10' class='text-center py-4 text-muted'>No appointments booked yet.</td></tr>"}
                                </tbody>
                            </table>
                        </div>

                        <!-- Mobile Card View -->
                        <div class="d-md-none">
                            {bookings_mobile_cards if bookings_mobile_cards else "<div class='text-center py-4 text-muted'>No appointments booked yet.</div>"}
                        </div>
                    </div>

                    <!-- Contacts Pane -->
                    <div class="tab-pane fade" id="contacts-pane" role="tabpanel">
                        <!-- Desktop Table View -->
                        <div class="table-responsive d-none d-md-block">
                            <table class="table table-hover align-middle">
                                <thead class="table-light">
                                    <tr>
                                        <th>ID</th>
                                        <th>Sender Name</th>
                                        <th>Email</th>
                                        <th>Subject</th>
                                        <th>Message</th>
                                        <th>Sent At</th>
                                        <th>Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {contacts_table_rows if contacts_table_rows else "<tr><td colspan='7' class='text-center py-4 text-muted'>No contact messages recorded yet.</td></tr>"}
                                </tbody>
                            </table>
                        </div>

                        <!-- Mobile Card View -->
                        <div class="d-md-none">
                            {contacts_mobile_cards if contacts_mobile_cards else "<div class='text-center py-4 text-muted'>No contact messages recorded yet.</div>"}
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
    </body>
    </html>
    """


# ------------------ SERVER RUNNER (REPLIT & LOCAL) ------------------
if __name__ == "__main__":
    # In Replit, web services bind to port 8080 or the PORT env var; locally defaults to 5000
    is_replit = bool(os.environ.get("REPL_ID") or os.environ.get("REPLIT_ENVIRONMENT"))
    default_port = 8080 if is_replit else 5000
    port = int(os.environ.get("PORT", default_port))
    debug = os.environ.get("FLASK_DEBUG", "False" if is_replit else "True").lower() == "true"

    print("\n" + "=" * 60)
    print("🌟 Palm Glow Company Web Application Active!")
    print(f"   Environment : {'Replit Cloud Deployment' if is_replit else 'Local Development'}")
    print(f"   Listening on: http://0.0.0.0:{port}")
    print(f"   Database    : {db_path}")
    print("   Admin Portal: /admin (PIN Protected)")
    print("=" * 60 + "\n")

    app.run(host="0.0.0.0", port=port, debug=debug)
