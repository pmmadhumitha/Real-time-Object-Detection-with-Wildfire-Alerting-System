from flask import Flask, render_template, request, jsonify, send_file
from datetime import datetime
import os, csv, json

from config import LOCATIONS, ALERT_LOG_PATH
from predictor import predict_for_location
from alert_engine import dispatch_alerts, send_sms_direct
from geocoder import get_coordinates
from map_view import (
    build_tamilnadu_map, build_live_map,
    build_multizone_map, build_history_heatmap,
)

app = Flask(__name__)

# ─── ROUTES ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html", now=datetime.now().strftime("%Y-%m-%d %H:%M"))


@app.route("/api/search", methods=["POST"])
def search_location():
    data = request.get_json()
    city = data.get("city", "").strip()
    if not city:
        return jsonify({"error": "No city provided"}), 400
    geo = get_coordinates(city)
    if geo:
        return jsonify({"success": True, "name": geo["display_name"], "lat": geo["lat"], "lon": geo["lon"]})
    return jsonify({"success": False, "name": f"{city} - Tamil Nadu", "lat": 11.1271, "lon": 78.6569})


@app.route("/api/analyze", methods=["POST"])
def analyze():
    data = request.get_json()
    lat  = float(data.get("lat", 11.1271))
    lon  = float(data.get("lon", 78.6569))
    name = data.get("name", "Tamil Nadu")
    phone = data.get("phone", "")

    result = predict_for_location(lat=lat, lon=lon, name=name)
    if result is None:
        return jsonify({"error": "Weather fetch failed. Check OWM_API_KEY."}), 500

    sent_channels = dispatch_alerts(result)

    sms_status = ""
    if phone and result["risk"]["level"] in ["HIGH", "CRITICAL"]:
        sms_status = send_sms_direct(result, phone)

    map_html = build_live_map(result)

    return jsonify({
        "result": result,
        "sent_channels": sent_channels,
        "sms_status": sms_status,
        "map_html": map_html,
    })


@app.route("/api/map/tamilnadu")
def map_tamilnadu():
    return jsonify({"html": build_tamilnadu_map()})


@app.route("/api/map/heatmap")
def map_heatmap():
    return jsonify({"html": build_history_heatmap()})


@app.route("/api/zones", methods=["POST"])
def run_all_zones():
    results = []
    for zone in LOCATIONS:
        res = predict_for_location(zone["lat"], zone["lon"], zone["name"])
        if res:
            dispatch_alerts(res)
            results.append(res)
    if not results:
        return jsonify({"error": "Could not fetch zone data."}), 500
    map_html = build_multizone_map(results)
    return jsonify({"results": results, "map_html": map_html})


@app.route("/api/history")
def get_history():
    if not os.path.exists(ALERT_LOG_PATH) or os.path.getsize(ALERT_LOG_PATH) == 0:
        return jsonify({"rows": [], "total": 0})
    rows = []
    try:
        with open(ALERT_LOG_PATH, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"rows": rows, "total": len(rows)})


@app.route("/api/history/download")
def download_history():
    if not os.path.exists(ALERT_LOG_PATH):
        return jsonify({"error": "No log file"}), 404
    fname = f"wildfire_{datetime.now().strftime('%Y%m%d')}.csv"
    return send_file(ALERT_LOG_PATH, as_attachment=True, download_name=fname, mimetype="text/csv")


@app.route("/api/history/reset", methods=["DELETE"])
def reset_history():
    if os.path.exists(ALERT_LOG_PATH):
        os.remove(ALERT_LOG_PATH)
    return jsonify({"success": True})


@app.route("/api/sms/force", methods=["POST"])
def force_sms():
    data   = request.get_json()
    phone  = data.get("phone", "")
    result = data.get("result", {})
    if not phone:
        return jsonify({"error": "No phone number"}), 400
    status = send_sms_direct(result, phone)
    return jsonify({"status": status})


if __name__ == "__main__":
    app.run(debug=True, port=5000)