# train_model.py
import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score

# ── Load & Clean ─────────────────────────────────────────────────────
df = pd.read_csv(r"D:\Real time Detection\Algerian_forest_fires_dataset.csv")
df.columns = df.columns.str.strip()   # ✅ removes all extra spaces

# Clean the Classes column too
df['Classes'] = df['Classes'].str.strip()
df = df[df['Classes'].isin(['fire', 'not fire'])]   # remove any junk rows
df['Classes'] = df['Classes'].map({'fire': 1, 'not fire': 0})

print("Columns after cleaning:", df.columns.tolist())
print("Class distribution:\n", df['Classes'].value_counts())

# ── Features ─────────────────────────────────────────────────────────
FEATURE_COLS = ['Temperature', 'RH', 'Ws', 'Rain', 'FFMC', 'DMC', 'DC', 'ISI', 'BUI', 'FWI']

X = df[FEATURE_COLS]
y = df['Classes']

# ── Split ─────────────────────────────────────────────────────────────
X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.2, random_state=42
)

# ── Scale ─────────────────────────────────────────────────────────────
scaler = StandardScaler()
X_train_scaled = scaler.fit_transform(X_train)
X_test_scaled  = scaler.transform(X_test)

# ── Train ─────────────────────────────────────────────────────────────
model = RandomForestClassifier(n_estimators=100, random_state=42)
model.fit(X_train_scaled, y_train)

# ── Evaluate ──────────────────────────────────────────────────────────
preds = model.predict(X_test_scaled)
print(f"Accuracy: {accuracy_score(y_test, preds)*100:.1f}%")

# ── Save ──────────────────────────────────────────────────────────────
joblib.dump(model,  r"D:\Real time Detection\wildfire_model.pkl")
joblib.dump(scaler, r"D:\Real time Detection\wildfire_scaler.pkl")

print("✅ wildfire_model.pkl saved!")
print("✅ wildfire_scaler.pkl saved!")