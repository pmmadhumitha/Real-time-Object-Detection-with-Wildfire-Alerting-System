from flask import Flask, render_template, Response, jsonify, request, flash, redirect, url_for, session, send_file # pyright: ignore[reportMissingImports]
import cv2 # pyright: ignore[reportMissingImports]
import numpy as np # pyright: ignore[reportMissingImports]
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import mysql.connector # pyright: ignore[reportMissingImports]
from datetime import datetime
import os, csv, time, threading

# ── Wildfire modules ──────────────────────────────────────────────────────────
from config import LOCATIONS, ALERT_LOG_PATH
from predictor import predict_for_location
from alert_engine import dispatch_alerts, send_sms_direct, send_email_alert
from geocoder import get_coordinates
from map_view import (
    build_tamilnadu_map, build_live_map,
    build_multizone_map, build_history_heatmap,
)


# =============================================================================
# APP CONFIG
# =============================================================================
app = Flask(__name__)
app.secret_key = "secret123"

# =============================================================================
# MYSQL CONNECTION
# =============================================================================
def get_db_connection():
    """Always return a fresh DB connection to avoid stale cursor issues."""
    return mysql.connector.connect(
        host="localhost", user="root", password="Root", database="real_time"
    )

# Keep a persistent connection for non-auth routes
conn   = get_db_connection()
cursor = conn.cursor()

# =============================================================================
# EMAIL FUNCTIONS
# =============================================================================
SENDER_EMAIL    = "pmmadhumitha2002@gmail.com"
SENDER_PASSWORD = "klyl afuu afhm njnq"   # Gmail App Password


def _smtp_send(message, to_email):
    """
    Helper — opens a fresh SMTP connection, sends `message`, closes it.
    Returns (True, "") on success or (False, error_string) on failure.
    """
    try:
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, to_email, message.as_string())
        server.quit()
        return True, ""
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP authentication failed — check your Gmail App Password."
    except smtplib.SMTPException as e:
        return False, f"SMTP error: {e}"
    except Exception as e:
        return False, f"Unexpected error: {e}"


def send_alert_email(object_name):
    message = MIMEMultipart()
    message["From"]    = SENDER_EMAIL
    message["To"]      = SENDER_EMAIL
    message["Subject"] = "🚨 Suspicious Object Detected!"
    message.attach(MIMEText(f"Alert! Suspicious object detected: {object_name}", "plain"))
    ok, err = _smtp_send(message, SENDER_EMAIL)
    if not ok:
        print(f"[send_alert_email] {err}")


def send_classroom_alert_email(stats):
    """Send email alert when classroom is overcrowded."""
    message = MIMEMultipart("alternative")
    message["From"]    = SENDER_EMAIL
    message["To"]      = SENDER_EMAIL
    message["Subject"] = f"🏫 Classroom Alert — {stats['alert']}"
    body = f"""
    <html><body style="font-family:Arial;background:#0f2027;color:white;padding:20px;">
    <h2>🏫 Smart Classroom Alert</h2>
    <p><b>Time:</b> {stats['timestamp']}</p>
    <p><b>Students Detected:</b> {stats['student_count']}</p>
    <p><b>Chairs Available:</b> {stats['chair_count']}</p>
    <p><b>Occupancy:</b> {stats['occupancy_pct']}%</p>
    <p><b>Empty Chairs:</b> {stats['empty_chairs']}</p>
    <hr>
    <p style="color:#ff4444;font-size:18px;"><b>⚠️ {stats['alert']}</b></p>
    </body></html>
    """
    message.attach(MIMEText(body, "html"))
    ok, err = _smtp_send(message, SENDER_EMAIL)
    if not ok:
        print(f"[send_classroom_alert_email] {err}")
    return ok


def send_password_email(to_email, password):
    """
    Send password recovery email.
    Returns (True, "") on success or (False, reason) on failure.
    """
    message = MIMEMultipart("alternative")
    message["From"]    = SENDER_EMAIL
    message["To"]      = to_email
    message["Subject"] = "🔑 Your Password Recovery"

    plain_body = f"Your registered password is: {password}\n\nIf you did not request this, please ignore this email."
    html_body  = f"""
    <html>
    <body style="font-family:Arial,sans-serif;background:#f4f4f4;padding:30px;">
      <div style="max-width:500px;margin:auto;background:white;border-radius:10px;padding:30px;">
        <h2 style="color:#333;">🔑 Password Recovery</h2>
        <p style="color:#555;">Your registered password is:</p>
        <p style="font-size:22px;font-weight:bold;color:#e74c3c;
                  background:#ffeaea;padding:12px 20px;border-radius:6px;
                  display:inline-block;letter-spacing:2px;">{password}</p>
        <hr style="margin-top:30px;">
        <p style="color:#999;font-size:12px;">
          If you did not request this email, please ignore it.
        </p>
      </div>
    </body>
    </html>
    """
    message.attach(MIMEText(plain_body, "plain"))
    message.attach(MIMEText(html_body,  "html"))
    return _smtp_send(message, to_email)


# =============================================================================
# OBJECT DETECTION SETUP
# =============================================================================
latest_object      = "No Object"
current_count      = 0
camera_index       = 0
cap                = None
last_alert_time    = 0

# ── Camera on/off state ───────────────────────────────────────────────
camera_active = False   # Camera is OFF by default — user must press "Turn On"

# ── Classroom state ───────────────────────────────────────────────────
classroom_mode     = False
classroom_stats    = {
    "student_count" : 0,
    "chair_count"   : 0,
    "occupied"      : 0,
    "empty_chairs"  : 0,
    "occupancy_pct" : 0,
    "alert"         : None,
    "timestamp"     : "--:--:--",
}
last_classroom_alert = 0

CLASSES = [
    "background", "aeroplane", "bicycle", "bird", "boat",
    "bottle", "bus", "car", "cat", "chair", "cow", "diningtable",
    "dog", "horse", "motorbike", "person", "pottedplant", "sheep",
    "sofa", "train", "tvmonitor", "mobile"
]

net = cv2.dnn.readNetFromCaffe(
    "MobileNetSSD_deploy.prototxt.txt",
    "MobileNetSSD_deploy.caffemodel"
)

# ── Blank frame (shown when camera is off) ────────────────────────────
def _blank_frame_bytes():
    """Return a JPEG-encoded black frame with 'Camera Off' text."""
    blank = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.putText(blank, "Camera is OFF", (160, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (100, 100, 100), 2)
    _, buf = cv2.imencode('.jpg', blank)
    return buf.tobytes()


def set_camera(index):
    global cap, camera_index
    camera_index = index
    if cap is not None:
        cap.release()
        cap = None
    if camera_active:
        cap = cv2.VideoCapture(camera_index)


# ── Camera ON/OFF helpers ─────────────────────────────────────────────
def turn_camera_on():
    global cap, camera_active
    camera_active = True
    if cap is None or not cap.isOpened():
        cap = cv2.VideoCapture(camera_index)


def turn_camera_off():
    global cap, camera_active, latest_object, current_count
    camera_active  = False
    latest_object  = "No Object"
    current_count  = 0
    if cap is not None:
        cap.release()
        cap = None


# Do NOT auto-start camera on launch
# set_camera(1)  ← removed; camera stays off until user clicks "Turn On"


def generate_frames():
    """Normal object detection stream."""
    global latest_object, current_count, cap
    while True:
        if not camera_active or cap is None:
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + _blank_frame_bytes() + b'\r\n')
            time.sleep(0.1)
            continue

        success, frame = cap.read()
        if not success:
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + _blank_frame_bytes() + b'\r\n')
            time.sleep(0.05)
            continue

        (h, w) = frame.shape[:2]
        blob = cv2.dnn.blobFromImage(
            cv2.resize(frame, (300, 300)), 0.007843, (300, 300), 127.5
        )
        net.setInput(blob)
        detections     = net.forward()
        current_count  = 0
        detected_names = []
        for i in range(detections.shape[2]):
            confidence = detections[0, 0, i, 2]
            if confidence > 0.4:
                idx = int(detections[0, 0, i, 1])
                if idx < len(CLASSES):
                    current_count += 1
                    object_name    = CLASSES[idx]
                    detected_names.append(object_name)
                    box = detections[0, 0, i, 3:7] * np.array([w, h, w, h])
                    (startX, startY, endX, endY) = box.astype("int")
                    cv2.rectangle(frame, (startX, startY), (endX, endY), (0, 255, 0), 2)
                    cv2.putText(frame, object_name, (startX, startY - 10),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        latest_object = detected_names[0] if current_count > 0 else "No Object"
        ret, buffer = cv2.imencode('.jpg', frame)
        frame = buffer.tobytes()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')




def save_alert(object_name):
    c   = mysql.connector.connect(host="localhost", user="root", password="Root", database="real_time")
    cur = c.cursor()
    cur.execute("INSERT INTO alerts (object_name, message) VALUES (%s, %s)",
                (object_name, "Suspicious object detected"))
    c.commit()
    cur.close()
    c.close()

# =============================================================================
# AUTH ROUTES
# =============================================================================
@app.route('/')
def login_page():
    return render_template('login.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        cursor.execute("SELECT * FROM users WHERE username=%s AND password=%s", (username, password))
        user = cursor.fetchone()
        if user:
            session['user'] = username
            return redirect(url_for('home'))
        else:
            flash("Invalid Username or Password!", "danger")
            return redirect(url_for('login_page'))
    return render_template('login.html')


@app.route('/forgot', methods=['GET', 'POST'])
def forgot():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()

        if not email:
            flash("Please enter your email address.", "danger")
            return render_template('forgot.html')

        try:
            db  = get_db_connection()
            cur = db.cursor()
            cur.execute("SELECT password FROM users WHERE email = %s", (email,))
            result = cur.fetchone()
            cur.close()
            db.close()
        except Exception as e:
            flash(f"Database error: {e}", "danger")
            return render_template('forgot.html')

        if not result:
            flash("No account found with that email address.", "danger")
            return render_template('forgot.html')

        password = result[0]
        ok, err  = send_password_email(email, password)

        if ok:
            flash("✅ Password sent successfully! Please check your inbox (and spam folder).", "success")
        else:
            flash(f"❌ Failed to send email — {err}", "danger")

    return render_template('forgot.html')


@app.route('/logout')
def logout():
    turn_camera_off()          # release camera on logout
    session.clear()
    return render_template("logout.html")

# =============================================================================
# CAMERA ON/OFF ROUTES  (shared by object-detection & classroom pages)
# =============================================================================
@app.route('/camera/on', methods=['POST'])
def camera_on():
    turn_camera_on()
    return jsonify({"status": "on", "message": "Camera turned ON"})


@app.route('/camera/off', methods=['POST'])
def camera_off():
    turn_camera_off()
    return jsonify({"status": "off", "message": "Camera turned OFF"})


@app.route('/camera/status')
def camera_status():
    return jsonify({"active": camera_active})

# =============================================================================
# OBJECT DETECTION ROUTES
# =============================================================================
@app.route('/home')
def home():
    if 'user' not in session:
        return redirect(url_for('login_page'))
    return render_template('index.html')

@app.route('/video')
def video():
    return Response(generate_frames(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')


@app.route('/object')
def get_object():
    return f"{latest_object}|{current_count}"


@app.route('/cameras')
def cameras():
    return jsonify({"available_cameras": [0, 1, 2]})


@app.route('/set_camera/<int:index>')
def change_camera(index):
    set_camera(index)
    return jsonify({"message": f"Camera switched to index {index}"})


# =============================================================================
# WILDFIRE — PAGES
# =============================================================================
@app.route('/wildfire')
def wildfire():
    if 'user' not in session:
        return redirect(url_for('login_page'))
    return render_template("wildfire.html", now=datetime.now().strftime("%Y-%m-%d %H:%M"))


@app.route('/fire')
def fire():
    if 'user' not in session:
        return redirect(url_for('login_page'))
    return render_template("fire.html", result=None, map_html=None)


@app.route('/analyze_fire', methods=['POST'])
def analyze_fire():
    if 'user' not in session:
        return redirect(url_for('login_page'))
    city = request.form['city']
    geo  = get_coordinates(city)
    if not geo:
        flash("Location not found!", "danger")
        return render_template("fire.html", result=None, map_html=None)
    result_data = predict_for_location(lat=geo["lat"], lon=geo["lon"], name=geo["display_name"])
    formatted_result = {
        "risk_level"  : result_data["risk"]["level"],
        "probability" : round(result_data["probability"] * 100, 1),
        "location"    : result_data["location"],
        "temperature" : result_data["weather"]["Temperature"],
        "humidity"    : result_data["weather"]["RH"],
        "wind"        : result_data["weather"]["Ws"],
        "rain"        : result_data["weather"]["Rain"],
    }
    map_html = build_live_map(result_data)
    return render_template("fire.html", result=formatted_result, map_html=map_html)

# =============================================================================
# MAP ROUTES
# =============================================================================
@app.route('/map/tamilnadu')
def map_tamilnadu_page():
    return Response(build_tamilnadu_map(), mimetype='text/html')

@app.route('/map/heatmap')
def map_heatmap_page():
    return Response(build_history_heatmap(), mimetype='text/html')

@app.route('/map/live', methods=['POST'])
def map_live_page():
    data   = request.get_json()
    result = data.get('result', {})
    return Response(build_live_map(result), mimetype='text/html')

@app.route('/map/multizone', methods=['POST'])
def map_multizone_page():
    data    = request.get_json()
    results = data.get('results', [])
    return Response(build_multizone_map(results), mimetype='text/html')

# =============================================================================
# WILDFIRE JSON API ROUTES
# =============================================================================
@app.route('/api/search', methods=['POST'])
def api_search():
    data = request.get_json()
    city = data.get("city", "").strip()
    if not city:
        return jsonify({"error": "No city provided"}), 400
    geo = get_coordinates(city)
    if geo:
        return jsonify({"success": True, "name": geo["display_name"],
                        "lat": geo["lat"], "lon": geo["lon"]})
    return jsonify({"success": False, "name": f"{city} - Tamil Nadu",
                    "lat": 11.1271, "lon": 78.6569})


@app.route('/api/analyze', methods=['POST'])
def api_analyze():
    data           = request.get_json()
    lat            = float(data.get("lat",   11.1271))
    lon            = float(data.get("lon",   78.6569))
    name           = data.get("name",        "Tamil Nadu")
    gmail_address  = data.get("gmail_address",  "").strip()
    gmail_password = data.get("gmail_password", "").strip()
    alert_email    = data.get("alert_email",    "").strip()

    result = predict_for_location(lat=lat, lon=lon, name=name)
    if result is None:
        return jsonify({"error": "Weather fetch failed. Check OWM_API_KEY."}), 500

    sent_channels, email_status = dispatch_alerts(
        result,
        gmail_address  = gmail_address  or None,
        gmail_password = gmail_password or None,
        to_email       = alert_email    or None,
    )
    return jsonify({
        "result"        : result,
        "sent_channels" : sent_channels,
        "email_status"  : email_status,
    })


@app.route('/api/email/test', methods=['POST'])
def api_email_test():
    data           = request.get_json()
    gmail_address  = data.get("gmail_address",  "").strip()
    gmail_password = data.get("gmail_password", "").strip()
    alert_email    = data.get("alert_email",    "").strip()
    if not gmail_address or not gmail_password:
        return jsonify({"error": "Enter Gmail ID and App Password"}), 400
    if not alert_email:
        return jsonify({"error": "Enter recipient email address"}), 400
    test_result = {
        "location":"TEST","timestamp":datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lat":11.1271,"lon":78.6569,"probability":0.90,"prediction":1,
        "risk":{"level":"HIGH","color":"orange","status":"WARNING","should_alert":True},
        "weather":{"Temperature":35,"RH":20,"Ws":15,"Rain":0},
        "fwi":{"FFMC":94,"DMC":12,"DC":22,"ISI":4,"BUI":11,"FWI":4},
        "maps_url":"https://maps.google.com/?q=11.1271,78.6569",
    }
    ok, msg = send_email_alert(test_result,
        gmail_address=gmail_address, gmail_password=gmail_password, to_email=alert_email)
    if ok:
        return jsonify({"success": True,  "message": f"✅ Test email sent to {alert_email}!"})
    else:
        return jsonify({"success": False, "message": f"❌ {msg}"})


@app.route('/api/zones', methods=['POST'])
def api_zones():
    results = []
    for zone in LOCATIONS:
        res = predict_for_location(zone["lat"], zone["lon"], zone["name"])
        if res:
            dispatch_alerts(res)
            results.append(res)
    if not results:
        return jsonify({"error": "Could not fetch zone data."}), 500
    return jsonify({"results": results})


@app.route('/api/history')
def api_history():
    if not os.path.exists(ALERT_LOG_PATH) or os.path.getsize(ALERT_LOG_PATH) == 0:
        return jsonify({"rows": [], "total": 0})
    try:
        with open(ALERT_LOG_PATH, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return jsonify({"rows": rows, "total": len(rows)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/history/download')
def api_history_download():
    if not os.path.exists(ALERT_LOG_PATH):
        return jsonify({"error": "No log file"}), 404
    fname = f"wildfire_{datetime.now().strftime('%Y%m%d')}.csv"
    return send_file(ALERT_LOG_PATH, as_attachment=True, download_name=fname, mimetype="text/csv")


@app.route('/api/history/reset', methods=['DELETE'])
def api_history_reset():
    if os.path.exists(ALERT_LOG_PATH):
        os.remove(ALERT_LOG_PATH)
    return jsonify({"success": True})


@app.route('/api/sms/force', methods=['POST'])
def api_sms_force():
    data   = request.get_json()
    phone  = data.get("phone", "")
    result = data.get("result", {})
    if not phone:
        return jsonify({"error": "No phone number"}), 400
    return jsonify({"status": send_sms_direct(result, phone)})

# =============================================================================
# RUN
# =============================================================================
if __name__ == "__main__":
    app.run(debug=True, port=5000)