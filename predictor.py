import joblib
import pandas as pd
import logging
from datetime import datetime

from config import FEATURE_COLS, RISK_LEVELS
from weather_api import get_live_weather
from fwi_calcii import FWICalculator

logger = logging.getLogger(__name__)

# ── Load model once at startup ─────────────────────────────────────────
try:
    MODEL  = joblib.load("wildfire_model.pkl")
    SCALER = joblib.load("wildfire_scaler.pkl")
    logger.info('Model and scaler loaded successfully.')
except FileNotFoundError as e:
    raise SystemExit(f'Cannot find model file: {e}. Run train_model.py first!')


def get_risk_level(probability: float) -> dict:
    """Map probability to risk level metadata."""
    for level, (lo, hi) in RISK_LEVELS.items():
        if lo <= probability < hi:
            color_map  = { 'LOW':'green',  'MEDIUM':'yellow', 'HIGH':'orange', 'CRITICAL':'red' }
            status_map = { 'LOW':'OK', 'MEDIUM':'CAUTION', 'HIGH':'WARNING', 'CRITICAL':'EMERGENCY' }
            return {
                'level'       : level,
                'color'       : color_map[level],
                'status'      : status_map[level],
                'should_alert': level in ['HIGH', 'CRITICAL']
            }
    return { 'level':'UNKNOWN', 'color':'gray', 'status':'N/A', 'should_alert':False }


def adjust_probability(raw: float, weather: dict, fwi_safe: dict, month: int) -> float:
    temp  = weather['Temperature']
    rh    = weather['RH']
    rain  = weather['Rain']
    ffmc  = fwi_safe.get('FFMC', 85)

    prob = raw

    # Rain overrides everything
    if rain >= 15: return 0.05
    if rain >= 5:  return min(prob, 0.20)
    if rain >= 1:  prob = prob * 0.70

    # RH is the most reliable real-world indicator
    if rh >= 80:        return min(prob, 0.15)
    elif rh >= 65:      prob = min(prob, 0.30)
    elif rh >= 50:      prob = min(prob, 0.50)
    elif rh >= 35:      prob = min(prob, 0.65)   # MEDIUM cap
    elif rh >= 25:      prob = min(prob, 0.75)   # HIGH cap
    elif rh < 25:       pass                      # very dry, no cap

    # Temperature
    if temp < 25:   prob = prob * 0.60
    elif temp < 28: prob = prob * 0.80

    # FFMC cap
    if ffmc >= 92:      prob = min(prob, 0.88)   # cap even extreme FFMC
    elif ffmc >= 87:    prob = min(prob, 0.75)
    elif ffmc >= 80:    prob = min(prob, 0.60)
    elif ffmc >= 70:    prob = min(prob, 0.45)
    else:               prob = min(prob, 0.25)

    # Monsoon season
    if month in [6, 7, 8, 9]:   prob = min(prob, 0.28)
    elif month in [10, 11, 12, 1]: prob = min(prob, 0.55)

    return round(max(0.0, min(1.0, prob)), 4)


def predict_for_location(lat: float, lon: float, name: str) -> dict | None:
    """
    Full pipeline:
    weather → FWI → model → smart adjustment → risk level
    """
    # 1. Live weather
    weather = get_live_weather(lat, lon)
    if weather is None:
        logger.warning(f'Skipping {name} — weather fetch failed.')
        return None

    # 2. FWI indices
    month = datetime.now().month
    calc  = FWICalculator()
    fwi   = calc.calculate(
        temp=weather['Temperature'],
        rh=weather['RH'],
        ws=weather['Ws'],
        rain=weather['Rain'],
        month=month
    )

    # 3. Safe FWI dict
    fwi_safe = {
        'FFMC': round(float(fwi.get('FFMC', 0)), 1),
        'DMC' : round(float(fwi.get('DMC',  0)), 1),
        'DC'  : round(float(fwi.get('DC',   0)), 1),
        'ISI' : round(float(fwi.get('ISI',  0)), 1),
        'BUI' : round(float(fwi.get('BUI',  0)), 1),
        'FWI' : round(float(fwi.get('FWI',  0)), 1),
    }

    # 4. Build feature vector
    features = {
        'Temperature': weather['Temperature'],
        'RH'         : weather['RH'],
        'Ws'         : weather['Ws'],
        'Rain'       : weather['Rain'],
        **fwi
    }
    input_df = pd.DataFrame([features])[FEATURE_COLS]
    scaled   = SCALER.transform(input_df)

    # 5. Raw model prediction
    raw_probability = float(MODEL.predict_proba(scaled)[0][1])

    # 6. Smart adjustment using FFMC + weather
    adj_probability = adjust_probability(raw_probability, weather, fwi_safe, month)

    prediction = 1 if adj_probability >= 0.50 else 0
    risk       = get_risk_level(adj_probability)

    logger.info(
        f'{name} | Temp={weather["Temperature"]}°C RH={weather["RH"]}% '
        f'FFMC={fwi_safe["FFMC"]} Rain={weather["Rain"]} | '
        f'raw={raw_probability:.2f} → adj={adj_probability:.2f} | {risk["level"]}'
    )

    return {
        'location'       : name,
        'lat'            : lat,
        'lon'            : lon,
        'timestamp'      : datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'weather'        : {
            'Temperature': weather['Temperature'],
            'RH'         : weather['RH'],
            'Ws'         : weather['Ws'],
            'Rain'       : weather['Rain'],
        },
        'fwi'            : fwi_safe,
        'probability'    : adj_probability,
        'raw_probability': round(raw_probability, 4),
        'prediction'     : prediction,
        'risk'           : risk,
        'maps_url'       : f'https://maps.google.com/?q={lat},{lon}'
    }


# ── Quick test ────────────────────────────────────────────────────────
if __name__ == '__main__':
    tests = [
        ('Coimbatore',             11.0168, 76.9558),
        ('Chennai',                13.0827, 80.2707),
        ('Mudumalai National Park', 11.567, 76.637),
        ('Sathiyamangalam Forest', 11.5167, 77.2333),
        ('Ooty',                   11.4102, 76.6950),
    ]
    print(f'\n{"─"*72}')
    print(f'{"LOCATION":<28} {"RAW%":>6} {"ADJ%":>6} {"RISK":<10} {"TEMP":>6} {"RH":>5} {"FFMC":>6}')
    print(f'{"─"*72}')
    for name, lat, lon in tests:
        r = predict_for_location(lat=lat, lon=lon, name=name)
        if r:
            print(
                f'{r["location"]:<28} '
                f'{r["raw_probability"]*100:>5.1f}% '
                f'{r["probability"]*100:>5.1f}% '
                f'{r["risk"]["level"]:<10} '
                f'{r["weather"]["Temperature"]:>5.1f}°C '
                f'{r["weather"]["RH"]:>4}% '
                f'{r["fwi"]["FFMC"]:>6}'
            )
    print(f'{"─"*72}')