import os
import sqlite3
import smtplib
import urllib.parse
import urllib.request
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from flask import Flask, render_template, request, session, redirect, url_for

# Base directory and SQLite database path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db_path = os.path.join(BASE_DIR, 'database.db')

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "palmglow_production_secret_key_2026")

ADMIN_PIN = os.environ.get("ADMIN_PIN", "palmglow2026")
COMPANY_EMAIL = os.environ.get("ALERT_EMAIL", "aashiga10806@gmail.com")
OWNER_WHATSAPP = os.environ.get("OWNER_WHATSAPP", "919047707580")
CALLMEBOT_APIKEY = os.environ.get("CALLMEBOT_APIKEY", "")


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
    all_booking_cols = ['name', 'phone', 'email', 'address', 'date', 'time', 'event', 'design', 'length', 'glitter', 'total', 'created_at']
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

    # Backfill missing created_at on existing records
    cursor.execute("UPDATE bookings SET created_at = '11 Nov 2026, 12:00 PM' WHERE created_at IS NULL OR created_at = ''")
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
    return render_template('book.html')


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
        total = request.form.get('total')

        print("\n" + "-" * 50)
        print("🎨 [CUSTOM DESIGN SELECTED]")
        print(f"   Design : {design_val}")
        print(f"   Length : {length}")
        print(f"   Glitter: {glitter}")
        print(f"   Total  : ₹{total}")
        print("-" * 50 + "\n")

        return render_template('book.html',
                               design=design_val,
                               length=length,
                               glitter=glitter,
                               total=total)

    return render_template('customized.html')


# ------------------ CONFIRM BOOKING (SAVES TO DB & ALERTS) ------------------

@app.route('/confirm', methods=['POST'])
def confirm():
    name = request.form.get('name', '').strip()
    phone = request.form.get('phone', '').strip()
    email = request.form.get('email', '').strip()
    address = request.form.get('address', '').strip()
    date = request.form.get('date', '').strip()
    time = request.form.get('time', '').strip()
    design_val = request.form.get('design', '').strip()
    length = request.form.get('length', '').strip()
    glitter = request.form.get('glitter', '').strip()
    total = request.form.get('total', '').strip()

    events = request.form.getlist('event')
    other_event = request.form.get('other_event', '').strip()
    if other_event:
        events.append(f"Other: {other_event}")
    event_str = ", ".join(events) if events else "General"

    # 1. Save to SQLite database with exact booking timestamp
    booked_on = datetime.now().strftime("%d %b %Y, %I:%M %p")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO bookings (name, phone, email, address, date, time, event, design, length, glitter, total, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (name, phone, email, address, date, time, event_str, design_val, length, glitter, total, booked_on))
    conn.commit()
    conn.close()

    # 2. Terminal Activity Logging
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
    print(f"   Address  : {address}")
    print("   Status   : Saved to database.db successfully!")
    print("=" * 55 + "\n")

    # 3. Trigger Email & WhatsApp Alert
    email_html = f"""
    <h2>✨ New Booking Received - Palm Glow</h2>
    <p><strong>Customer:</strong> {name}</p>
    <p><strong>Phone:</strong> {phone}</p>
    <p><strong>Email:</strong> {email}</p>
    <p><strong>Date & Time:</strong> {date} at {time}</p>
    <p><strong>Design:</strong> {design_val}</p>
    <p><strong>Event:</strong> {event_str}</p>
    <p><strong>Estimated Total:</strong> ₹{total if total else 'Standard'}</p>
    <p><strong>Address:</strong> {address}</p>
    """
    send_email_alert(f"✨ New Booking from {name} ({date})", email_html)

    # 4. WhatsApp message with complete booking details pre-composed for owner
    wa_msg = (
        f"✨ *New Booking Request - Palm Glow* ✨\n\n"
        f"👤 *Customer:* {name}\n"
        f"📞 *Phone:* {phone}\n"
        f"📅 *Date & Time:* {date} at {time}\n"
        f"🎨 *Design:* {design_val}\n"
        f"🎉 *Event:* {event_str}\n"
        f"💰 *Total:* ₹{total if total else 'Standard'}\n"
        f"📍 *Address:* {address or 'N/A'}\n\n"
        f"Hello Palm Glow, please confirm my appointment!"
    )
    wa_url = f"https://wa.me/{OWNER_WHATSAPP}?text={urllib.parse.quote(wa_msg)}"

    # Optional server-side alert via CallMeBot if configured
    send_whatsapp_alert(f"✨ New Booking from {name}!\nPhone: {phone}\nDate: {date} at {time}\nDesign: {design_val}\nTotal: ₹{total}")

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
                               'Address': address
                           })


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
                                <small class="text-muted d-block mt-2">Default PIN: <code>palmglow2026</code></small>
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

    for r in bookings:
        clean_phone = (r['phone'] or '').replace('+', '').replace(' ', '').replace('-', '')
        wa_link = f"https://wa.me/{clean_phone}?text=Hello%20{r['name']},%20this%20is%20Palm%20Glow%20Mehandi%20Arts%20regarding%20your%20booking%20for%20{r['date']}." if clean_phone else "#"
        call_link = f"tel:{clean_phone}" if clean_phone else "#"
        mail_link = f"mailto:{r['email']}" if r['email'] else "#"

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
                <span class="badge bg-success fs-6">₹{r['total'] or '0'}</span>
            </div>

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
                                <div class="text-muted small fw-semibold">PORTAL STATUS</div>
                                <div class="fs-5 fw-bold text-success">Live & Active</div>
                            </div>
                            <i class="fa-solid fa-circle-check text-success fs-2"></i>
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
                                        <th>Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {bookings_table_rows if bookings_table_rows else "<tr><td colspan='9' class='text-center py-4 text-muted'>No appointments booked yet.</td></tr>"}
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
    print(f"   Admin Portal: /admin (Default PIN: {ADMIN_PIN})")
    print("=" * 60 + "\n")

    app.run(host="0.0.0.0", port=port, debug=debug)
