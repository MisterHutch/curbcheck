# 🏠 CurbCheck

**Drive-by home price lookup. Point, tap, price.**

A mobile PWA that uses your GPS location to instantly look up the nearest home's estimated value, recent comps, price history, and a confidence-weighted price range.

---

## Features

- **GPS-based scan** — one tap looks up the home you're parked in front of
- **Price range** (not just a single number) — Zestimate + comp-derived range
- **Confidence score** — HIGH / MEDIUM / LOW based on comp volume, data freshness, spread
- **Recent comps** — nearby sold homes to validate the estimate
- **Price per sqft** — this home vs area average
- **Price history** — how the value has moved over time
- **Save properties** — heart to bookmark, saved list for review
- **PWA** — installable on iPhone via Safari → Add to Home Screen
- **AR-ready API** — backend accepts `lat/lng` or `address`, ready for camera overlay layer

---

## Setup

### 1. Get a RapidAPI key

1. Sign up at [rapidapi.com](https://rapidapi.com)
2. Subscribe to the **Zillow (zillow-com1)** API: https://rapidapi.com/apiheya/api/zillow-com1
   - Free tier: 50 requests/month
   - Basic: ~$10/month for 500 requests
3. Copy your key

### 2. Install & run locally

```bash
cd curbcheck
cp .env.example .env
# Edit .env and paste your RAPIDAPI_KEY

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

python app.py
```

Open http://localhost:5001

### 3. Deploy to Railway

```bash
# Create new Railway project
railway new curbcheck
railway link

# Set env var
railway variables set RAPIDAPI_KEY=your_key_here

# Deploy
railway up
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/lookup` | Main lookup — accepts `{lat, lng}` or `{address}` |
| POST | `/api/save` | Save a property |
| GET  | `/api/saved` | List saved properties |
| DELETE | `/api/unsave/:id` | Remove from saved |
| GET  | `/api/health` | Health check |

### Lookup by GPS (primary)
```json
POST /api/lookup
{ "lat": 44.9778, "lng": -93.2650 }
```

### Lookup by address (AR mode / future)
```json
POST /api/lookup
{ "address": "1234 Oak St, Minneapolis, MN 55401" }
```

---

## Price Accuracy Philosophy

CurbCheck shows a **price range** with a **confidence rating**, never a single number presented as fact.

**Confidence scoring:**
- `HIGH` — 4+ nearby comps, recent sale history, comps align with Zestimate (±8%)
- `MEDIUM` — 2-3 comps, or comps moderately aligned
- `LOW` — Zestimate only, no comps, or high spread

**Always displays:** data source, data date, and a plain-language disclaimer that these are estimates, not appraisals.

---

## Roadmap

- [ ] Tier 2: Camera → house number OCR → auto address lookup (Claude Vision)
- [ ] Tier 3: AR overlay — price floats over the house in camera view (React Native + ARKit)
- [ ] Redfin cross-reference for second-source validation
- [ ] Neighborhood price heat map
- [ ] Price alert: notify if a saved home's value changes
