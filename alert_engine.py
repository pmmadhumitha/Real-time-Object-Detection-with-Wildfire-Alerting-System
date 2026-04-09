import smtplib, logging, csv, os
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from config import (TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM, EMERGENCY_CONTACTS,
                    GMAIL_ADDRESS, GMAIL_PASSWORD, ALERT_RECEIVERS, ALERT_LOG_PATH)

logger = logging.getLogger(__name__)

CSV_COLUMNS = [
    "timestamp","location","lat","lon",
    "temperature_c","humidity_pct","wind_kmh","rain_mm",
    "ffmc","dmc","dc","isi","bui","fwi",
    "fire_probability_pct","prediction","risk_level","alert_sent","channels"
]


def _build_email_html(result):
    """Beautiful HTML email body for wildfire alert."""
    prob  = round(result["probability"] * 100, 1)
    w     = result["weather"]
    f     = result["fwi"]
    risk  = result["risk"]["level"]
    loc   = result["location"]
    ts    = result["timestamp"]
    maps  = result.get("maps_url", "")

    color_map = {
        'CRITICAL': '#DC2626',
        'HIGH'    : '#EA580C',
        'MEDIUM'  : '#D97706',
        'LOW'     : '#16A34A',
    }
    color = color_map.get(risk, '#6B7280')

    return f"""
<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"></head>
<body style="margin:0;padding:0;background:#0F172A;font-family:Arial,sans-serif;">
<div style="max-width:600px;margin:20px auto;background:#1E293B;border-radius:12px;overflow:hidden;border:2px solid {color};">

  <!-- HEADER -->
  <div style="background:{color};padding:24px;text-align:center;">
    <div style="font-size:48px;">🔥</div>
    <h1 style="color:#fff;margin:8px 0;font-size:24px;letter-spacing:2px;">
      WILDFIRE {risk} ALERT
    </h1>
    <p style="color:rgba(255,255,255,0.85);margin:0;font-size:14px;">
      Real-Time Wildfire Detection System — Tamil Nadu
    </p>
  </div>

  <!-- LOCATION + PROBABILITY -->
  <div style="padding:20px 24px;border-bottom:1px solid #334155;">
    <table width="100%">
      <tr>
        <td>
          <div style="color:#94A3B8;font-size:11px;letter-spacing:2px;">LOCATION</div>
          <div style="color:#F1F5F9;font-size:20px;font-weight:bold;margin-top:4px;">{loc}</div>
          <div style="color:#64748B;font-size:12px;margin-top:2px;">📅 {ts}</div>
        </td>
        <td style="text-align:right;">
          <div style="color:#94A3B8;font-size:11px;letter-spacing:2px;">FIRE PROBABILITY</div>
          <div style="color:{color};font-size:36px;font-weight:bold;margin-top:4px;">{prob}%</div>
        </td>
      </tr>
    </table>
  </div>

  <!-- WEATHER -->
  <div style="padding:20px 24px;border-bottom:1px solid #334155;">
    <div style="color:#94A3B8;font-size:11px;letter-spacing:2px;margin-bottom:12px;">LIVE WEATHER CONDITIONS</div>
    <table width="100%" cellspacing="0" cellpadding="0">
      <tr>
        <td style="width:25%;text-align:center;padding:10px;background:#0F172A;border-radius:8px;">
          <div style="font-size:20px;">🌡️</div>
          <div style="color:#F1F5F9;font-size:18px;font-weight:bold;">{w['Temperature']}°C</div>
          <div style="color:#64748B;font-size:11px;">Temperature</div>
        </td>
        <td style="width:2%;"></td>
        <td style="width:25%;text-align:center;padding:10px;background:#0F172A;border-radius:8px;">
          <div style="font-size:20px;">💧</div>
          <div style="color:#F1F5F9;font-size:18px;font-weight:bold;">{w['RH']}%</div>
          <div style="color:#64748B;font-size:11px;">Humidity</div>
        </td>
        <td style="width:2%;"></td>
        <td style="width:25%;text-align:center;padding:10px;background:#0F172A;border-radius:8px;">
          <div style="font-size:20px;">💨</div>
          <div style="color:#F1F5F9;font-size:18px;font-weight:bold;">{w['Ws']} km/h</div>
          <div style="color:#64748B;font-size:11px;">Wind Speed</div>
        </td>
        <td style="width:2%;"></td>
        <td style="width:25%;text-align:center;padding:10px;background:#0F172A;border-radius:8px;">
          <div style="font-size:20px;">🌧️</div>
          <div style="color:#F1F5F9;font-size:18px;font-weight:bold;">{w['Rain']} mm</div>
          <div style="color:#64748B;font-size:11px;">Rainfall</div>
        </td>
      </tr>
    </table>
  </div>

  <!-- FWI -->
  <div style="padding:20px 24px;border-bottom:1px solid #334155;">
    <div style="color:#94A3B8;font-size:11px;letter-spacing:2px;margin-bottom:12px;">FIRE WEATHER INDEX</div>
    <table width="100%" cellspacing="4" cellpadding="0">
      <tr>
        {''.join(f'<td style="text-align:center;padding:8px;background:#0F172A;border-radius:6px;"><div style="color:#64748B;font-size:10px;">{k}</div><div style="color:#F1F5F9;font-size:16px;font-weight:bold;">{f.get(k, 0)}</div></td><td style="width:4px;"></td>' for k in ['FFMC','DMC','DC','ISI','BUI','FWI'])}
      </tr>
    </table>
  </div>

  <!-- ACTION -->
  <div style="padding:20px 24px;background:#450A0A;border-top:2px solid {color};">
    <div style="color:#FCA5A5;font-size:16px;font-weight:bold;text-align:center;margin-bottom:8px;">
      🚨 IMMEDIATE ACTION REQUIRED
    </div>
    <div style="color:#FEA2A2;font-size:13px;text-align:center;line-height:2;">
      Deploy fire watch teams immediately<br>
      📞 Fire Emergency: <b>101</b> &nbsp;|&nbsp; 📞 National Emergency: <b>112</b><br>
      📞 Forest Department: <b>1800-425-1585</b>
    </div>
    {f'<div style="text-align:center;margin-top:12px;"><a href="{maps}" style="background:#DC2626;color:#fff;padding:10px 24px;border-radius:8px;text-decoration:none;font-weight:bold;">📍 VIEW ON MAP</a></div>' if maps else ''}
  </div>

  <!-- FOOTER -->
  <div style="padding:12px;text-align:center;background:#0F172A;">
    <div style="color:#334155;font-size:11px;letter-spacing:1px;">
      WILDFIRE ALERT SYSTEM — TAMIL NADU &nbsp;|&nbsp; AUTO-GENERATED ALERT
    </div>
  </div>
</div>
</body>
</html>
"""


def _build_email_text(result):
    """Plain text fallback for email."""
    prob = round(result["probability"] * 100, 1)
    w    = result["weather"]
    f    = result["fwi"]
    sep  = "=" * 50
    return (
        f"{sep}\n"
        f"WILDFIRE {result['risk']['level']} RISK ALERT\n"
        f"{sep}\n\n"
        f"Location  : {result['location']}\n"
        f"Time      : {result['timestamp']}\n"
        f"Fire Prob : {prob}%\n"
        f"GPS       : {result['lat']}, {result['lon']}\n\n"
        f"WEATHER:\n"
        f"  Temp    : {w['Temperature']} °C\n"
        f"  Humidity: {w['RH']}%\n"
        f"  Wind    : {w['Ws']} km/h\n"
        f"  Rain    : {w['Rain']} mm\n\n"
        f"FWI: FFMC={f.get('FFMC',0)} DMC={f.get('DMC',0)} DC={f.get('DC',0)} "
        f"ISI={f.get('ISI',0)} BUI={f.get('BUI',0)} FWI={f.get('FWI',0)}\n\n"
        f"ACTION: Deploy fire watch immediately!\n"
        f"Call 101 (Fire) | 112 (Emergency)\n"
        f"{sep}"
    )


def send_email_alert(result, gmail_address=None, gmail_password=None, to_email=None):
    """
    Send wildfire alert email.
    Uses dynamically provided credentials (from UI) or falls back to .env config.
    Returns (success: bool, message: str)
    """
    # Use UI-provided credentials first, then fall back to .env
    sender   = gmail_address  or GMAIL_ADDRESS
    password = gmail_password or GMAIL_PASSWORD
    receiver = to_email       or (ALERT_RECEIVERS[0] if ALERT_RECEIVERS and ALERT_RECEIVERS[0] else None)

    if not sender or not password:
        return False, "Gmail not configured. Enter Gmail ID and App Password."
    if not receiver:
        return False, "No recipient email address provided."

    try:
        risk  = result["risk"]["level"]
        loc   = result["location"]
        prob  = round(result["probability"] * 100, 1)

        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"🔥 WILDFIRE {risk} ALERT — {loc} ({prob}% probability)"
        msg["From"]    = sender
        msg["To"]      = receiver

        # Attach both plain text and HTML
        msg.attach(MIMEText(_build_email_text(result), "plain"))
        msg.attach(MIMEText(_build_email_html(result), "html"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(sender, password)
            smtp.sendmail(sender, receiver, msg.as_string())

        logger.info(f"✅ Email sent to {receiver} for {loc} [{risk}]")
        return True, f"Email sent to {receiver}"

    except smtplib.SMTPAuthenticationError:
        msg = "Gmail authentication failed. Use App Password (not your real password)."
        logger.error(msg)
        return False, msg
    except smtplib.SMTPException as e:
        logger.error(f"SMTP error: {e}")
        return False, f"SMTP error: {str(e)}"
    except Exception as e:
        logger.error(f"Email failed: {e}")
        return False, f"Email failed: {str(e)}"


def log_prediction(result, channels_sent=None):
    """Save every prediction to CSV."""
    if channels_sent is None:
        channels_sent = []
    log_dir = os.path.dirname(ALERT_LOG_PATH)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
    write_header = not os.path.exists(ALERT_LOG_PATH) or os.path.getsize(ALERT_LOG_PATH) == 0
    with open(ALERT_LOG_PATH, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        if write_header:
            writer.writerow(CSV_COLUMNS)
        w   = result["weather"]
        fwi = result["fwi"]
        writer.writerow([
            result["timestamp"], result["location"], result["lat"], result["lon"],
            w["Temperature"], w["RH"], w["Ws"], w["Rain"],
            fwi.get("FFMC", 0), fwi.get("DMC", 0), fwi.get("DC", 0),
            fwi.get("ISI", 0), fwi.get("BUI", 0), fwi.get("FWI", 0),
            round(result["probability"] * 100, 2),
            "FIRE" if result["prediction"] == 1 else "NO FIRE",
            result["risk"]["level"],
            "YES" if channels_sent else "NO",
            "|".join(channels_sent) if channels_sent else "none",
        ])
    logger.info(f"CSV saved: {result['location']} | {result['risk']['level']}")


def dispatch_alerts(result, gmail_address=None, gmail_password=None, to_email=None):
    """
    Called after every prediction.
    Saves CSV always. Sends email if HIGH/CRITICAL.
    Returns (sent_channels, email_status_message)
    """
    sent         = []
    email_status = ""

    if result["risk"]["should_alert"]:
        ok, email_status = send_email_alert(
            result,
            gmail_address=gmail_address,
            gmail_password=gmail_password,
            to_email=to_email
        )
        if ok:
            sent.append("email")

    log_prediction(result, sent)
    return sent, email_status


def send_sms_direct(result, phone_number):
    """Legacy SMS function — kept for compatibility."""
    if not TWILIO_SID or not TWILIO_TOKEN or not TWILIO_FROM:
        return "Twilio not configured."
    try:
        from twilio.rest import Client
        client  = Client(TWILIO_SID, TWILIO_TOKEN)
        message = client.messages.create(
            body  = f"WILDFIRE {result['risk']['level']} — {result['location']} | "
                    f"{round(result['probability']*100,1)}% fire probability | Call 101",
            from_ = TWILIO_FROM,
            to    = phone_number
        )
        return f"SMS sent! SID: {message.sid}"
    except Exception as e:
        return f"SMS failed: {str(e)}"