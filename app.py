"""
CurbCheck — Drive-By Home Price Lookup
MVP v1.0
"""

import os
import json
import time
import sqlite3
import requests
from datetime import datetime
from flask import Flask, render_template, request, jsonify, g
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config["DATABASE"] = "curbcheck.db"

RAPIDAPI_KEY       = os.getenv("RAPIDAPI_KEY", "")
ZILLOW_HOST        = "zillow-com1.p.rapidapi.com"
NOMINATIM_URL      = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_HEADERS  = {"User-Agent": "CurbCheck/1.0 (dev@hutchgroupllc.com)"}

# ──────────────────────────────────────────────
# Database helpers
# ──────────────────────────────────────────────

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"], detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db:
        db.close()

def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS saved_properties (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            zpid        TEXT,
            address     TEXT NOT NULL,
            lat         REAL,
            lng         REAL,
            zestimate   INTEGER,
            price_low   INTEGER,
            price_high  INTEGER,
            beds        INTEGER,
            baths       REAL,
            sqft        INTEGER,
            last_sold_price  INTEGER,
            last_sold_date   TEXT,
            raw_json         TEXT,
            saved_at         TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS lookup_cache (
            address     TEXT PRIMARY KEY,
            data_json   TEXT NOT NULL,
            cached_at   TEXT DEFAULT (datetime('now'))
        );
    """)
    db.commit()

with app.app_context():
    init_db()

# ──────────────────────────────────────────────
# Geocoding
# ──────────────────────────────────────────────

def reverse_geocode(lat: float, lng: float) -> dict:
    """Convert lat/lng to a structured address using Nominatim (free, no key)."""
    try:
        r = requests.get(
            NOMINATIM_URL,
            params={"lat": lat, "lon": lng, "format": "jsonv2", "addressdetails": 1},
            headers=NOMINATIM_HEADERS,
            timeout=8
        )
        r.raise_for_status()
        data = r.json()
        addr = data.get("address", {})
        house   = addr.get("house_number", "")
        street  = addr.get("road", "")
        city    = addr.get("city") or addr.get("town") or addr.get("village", "")
        state   = addr.get("state", "")
        zipcode = addr.get("postcode", "")
        full    = f"{house} {street}".strip()
        return {
            "street":  full,
            "city":    city,
            "state":   state,
            "zip":     zipcode,
            "full":    f"{full}, {city}, {state} {zipcode}".strip(", "),
            "display": f"{full}, {city}, {state}",
        }
    except Exception as e:
        return {"error": str(e)}

# ──────────────────────────────────────────────
# Zillow property lookup (RapidAPI)
# ──────────────────────────────────────────────

def zillow_search(address: str) -> dict | None:
    """Search Zillow by address string, returns first matching property zpid + basic data."""
    if not RAPIDAPI_KEY:
        return None
    try:
        r = requests.get(
            f"https://{ZILLOW_HOST}/propertyExtendedSearch",
            params={"location": address, "home_type": "Houses"},
            headers={"x-rapidapi-key": RAPIDAPI_KEY, "x-rapidapi-host": ZILLOW_HOST},
            timeout=10
        )
        r.raise_for_status()
        data = r.json()
        props = data.get("props", [])
        if not props:
            return None
        # Return the closest match (first result)
        return props[0]
    except Exception as e:
        app.logger.warning(f"Zillow search failed: {e}")
        return None

def zillow_property_detail(zpid: str) -> dict | None:
    """Fetch full property detail by zpid — includes Zestimate, comps, price history."""
    if not RAPIDAPI_KEY:
        return None
    try:
        r = requests.get(
            f"https://{ZILLOW_HOST}/property",
            params={"zpid": zpid},
            headers={"x-rapidapi-key": RAPIDAPI_KEY, "x-rapidapi-host": ZILLOW_HOST},
            timeout=10
        )
        r.raise_for_status()
        return r.json()
    except Exception as e:
        app.logger.warning(f"Zillow detail failed: {e}")
        return None

def zillow_comps(zpid: str, count: int = 5) -> list:
    """Fetch comparable sold properties near this zpid."""
    if not RAPIDAPI_KEY:
        return []
    try:
        r = requests.get(
            f"https://{ZILLOW_HOST}/propertyComps",
            params={"zpid": zpid, "count": count},
            headers={"x-rapidapi-key": RAPIDAPI_KEY, "x-rapidapi-host": ZILLOW_HOST},
            timeout=10
        )
        r.raise_for_status()
        data = r.json()
        return data.get("comps", [])
    except Exception as e:
        app.logger.warning(f"Zillow comps failed: {e}")
        return []

# ──────────────────────────────────────────────
# Price confidence engine
# ──────────────────────────────────────────────

def calc_confidence(zestimate: int, comps: list, last_sold_date: str) -> dict:
    """
    Score price confidence HIGH / MEDIUM / LOW.
    Factors:
      - Number of nearby comps
      - How old is the last sold data
      - Spread between comps and Zestimate
    """
    score = 0
    reasons = []

    # Comp volume
    n = len(comps)
    if n >= 4:
        score += 3
        reasons.append(f"{n} recent comps found")
    elif n >= 2:
        score += 2
        reasons.append(f"{n} comps available")
    elif n == 1:
        score += 1
        reasons.append("1 comp found (limited)")
    else:
        reasons.append("No nearby comps — estimate only")

    # Data freshness (last sold)
    if last_sold_date:
        try:
            sold = datetime.strptime(last_sold_date[:10], "%Y-%m-%d")
            age_years = (datetime.now() - sold).days / 365
            if age_years < 3:
                score += 2
                reasons.append("Recent sale history")
            elif age_years < 7:
                score += 1
                reasons.append("Older sale history")
        except Exception:
            pass

    # Comp spread vs Zestimate
    if comps and zestimate:
        prices = [c.get("price", 0) for c in comps if c.get("price")]
        if prices:
            avg_comp = sum(prices) / len(prices)
            deviation = abs(avg_comp - zestimate) / zestimate
            if deviation < 0.08:
                score += 2
                reasons.append("Comps align with estimate")
            elif deviation < 0.15:
                score += 1
                reasons.append("Comps moderately aligned")
            else:
                reasons.append("High variation between comps and estimate")

    # Rating
    if score >= 5:
        level = "HIGH"
    elif score >= 3:
        level = "MEDIUM"
    else:
        level = "LOW"

    return {"level": level, "score": score, "reasons": reasons}

def build_price_range(zestimate: int, comps: list, z_low: int = None, z_high: int = None) -> dict:
    """
    Build a defensible price range from multiple sources.
    Prefers Zillow's own range if available; otherwise derives from comps.
    """
    if z_low and z_high:
        return {"low": z_low, "high": z_high, "source": "Zillow range"}

    if comps:
        prices = sorted([c.get("price", 0) for c in comps if c.get("price")])
        if prices:
            comp_low  = int(prices[0]  * 0.97)
            comp_high = int(prices[-1] * 1.03)
            # Blend with Zestimate
            combined_low  = int((comp_low  + zestimate * 0.9) / 2)
            combined_high = int((comp_high + zestimate * 1.1) / 2)
            return {"low": combined_low, "high": combined_high, "source": "Zestimate + comps"}

    if zestimate:
        return {"low": int(zestimate * 0.92), "high": int(zestimate * 1.08), "source": "Zestimate ±8%"}

    return {"low": None, "high": None, "source": "Unavailable"}

# ──────────────────────────────────────────────
# Main lookup orchestrator
# ──────────────────────────────────────────────

def lookup_property(address: str, lat: float = None, lng: float = None) -> dict:
    """
    Full property lookup pipeline.
    Returns a clean, enriched data object ready for the frontend.
    """
    # Check cache first (valid for 24h)
    db = get_db()
    cached = db.execute(
        "SELECT data_json, cached_at FROM lookup_cache WHERE address = ?",
        (address,)
    ).fetchone()
    if cached:
        try:
            cached_at = datetime.fromisoformat(cached["cached_at"])
            if (datetime.now() - cached_at).seconds < 86400:
                return json.loads(cached["data_json"])
        except Exception:
            pass

    # Step 1: Search Zillow by address
    search_result = zillow_search(address)
    if not search_result:
        return {
            "error": "Property not found. Try a more specific address.",
            "address": address
        }

    zpid       = str(search_result.get("zpid", ""))
    zestimate  = search_result.get("zestimate") or search_result.get("price", 0)
    zestimate  = int(zestimate) if zestimate else 0

    # Step 2: Full property detail (richer data)
    detail = zillow_property_detail(zpid) if zpid else {}
    if detail:
        zestimate = int(detail.get("zestimate", {}).get("amount", zestimate) or zestimate)

    # Step 3: Fetch comps
    comps_raw = zillow_comps(zpid) if zpid else []
    comps = []
    for c in comps_raw[:5]:
        price = c.get("price") or c.get("zestimate", {}).get("amount")
        if price:
            comps.append({
                "address":    c.get("address", "N/A"),
                "price":      int(price),
                "beds":       c.get("bedrooms"),
                "baths":      c.get("bathrooms"),
                "sqft":       c.get("livingArea"),
                "sold_date":  c.get("dateSold") or c.get("lastSoldDate"),
                "price_sqft": round(int(price) / c["livingArea"]) if c.get("livingArea") else None,
            })

    # Step 4: Extract property details
    beds         = detail.get("bedrooms")  or search_result.get("bedrooms")
    baths        = detail.get("bathrooms") or search_result.get("bathrooms")
    sqft         = detail.get("livingArea") or search_result.get("livingArea")
    year_built   = detail.get("yearBuilt")
    lot_sqft     = detail.get("lotAreaValue")
    last_sold_p  = detail.get("lastSoldPrice")
    last_sold_d  = detail.get("dateSold") or detail.get("lastSoldDate")
    zillow_url   = f"https://www.zillow.com/homes/{zpid}_zpid/" if zpid else None

    # Price history (last 5 entries)
    raw_history  = detail.get("priceHistory", [])[:5]
    price_history = [
        {
            "date":  h.get("date", ""),
            "price": int(h.get("price", 0)) if h.get("price") else None,
            "event": h.get("event", ""),
        }
        for h in raw_history if h.get("price")
    ]

    # Zillow's own confidence range
    z_range      = detail.get("zestimate", {})
    z_low        = z_range.get("lowPercent") and int(zestimate * (1 - z_range.get("lowPercent", 8) / 100))
    z_high       = z_range.get("highPercent") and int(zestimate * (1 + z_range.get("highPercent", 8) / 100))

    # Step 5: Confidence scoring
    price_range  = build_price_range(zestimate, comps, z_low, z_high)
    confidence   = calc_confidence(zestimate, comps, last_sold_d)

    # Price per sqft
    ppsf = round(zestimate / sqft) if (zestimate and sqft) else None
    comp_ppsf_vals = [c["price_sqft"] for c in comps if c.get("price_sqft")]
    avg_ppsf = round(sum(comp_ppsf_vals) / len(comp_ppsf_vals)) if comp_ppsf_vals else None

    result = {
        "address":         address,
        "display_address": search_result.get("address", address),
        "lat":             lat,
        "lng":             lng,
        "zpid":            zpid,
        "zillow_url":      zillow_url,
        "zestimate":       zestimate,
        "price_range":     price_range,
        "confidence":      confidence,
        "details": {
            "beds":      beds,
            "baths":     baths,
            "sqft":      sqft,
            "year_built": year_built,
            "lot_sqft":  lot_sqft,
        },
        "price_per_sqft":     ppsf,
        "area_avg_price_sqft": avg_ppsf,
        "last_sold": {
            "price": int(last_sold_p) if last_sold_p else None,
            "date":  last_sold_d,
        },
        "comps":         comps,
        "price_history": price_history,
        "sources":       ["Zillow (RapidAPI)", "OpenStreetMap Nominatim"],
        "data_as_of":    datetime.now().strftime("%B %Y"),
        "fetched_at":    datetime.now().isoformat(),
    }

    # Cache it
    try:
        db.execute(
            "INSERT OR REPLACE INTO lookup_cache (address, data_json) VALUES (?, ?)",
            (address, json.dumps(result))
        )
        db.commit()
    except Exception:
        pass

    return result

# ──────────────────────────────────────────────
# Routes
# ──────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/lookup", methods=["POST"])
def api_lookup():
    """
    Main lookup endpoint. Accepts:
      { "lat": float, "lng": float }          ← GPS mode
      { "address": "123 Main St, City, ST" }  ← Manual / AR mode (future)
    """
    body = request.get_json(force=True, silent=True) or {}
    lat  = body.get("lat")
    lng  = body.get("lng")
    address = body.get("address")

    if lat and lng:
        # Reverse geocode first
        geo = reverse_geocode(float(lat), float(lng))
        if "error" in geo:
            return jsonify({"error": f"Could not determine address: {geo['error']}"}), 400
        address = geo["full"]
    elif not address:
        return jsonify({"error": "Provide either lat/lng or address"}), 400

    result = lookup_property(address, lat, lng)
    if "error" in result:
        return jsonify(result), 404

    return jsonify(result)

@app.route("/api/save", methods=["POST"])
def api_save():
    """Save a property to the local database."""
    body = request.get_json(force=True, silent=True) or {}
    db   = get_db()
    try:
        db.execute("""
            INSERT OR REPLACE INTO saved_properties
            (zpid, address, lat, lng, zestimate, price_low, price_high,
             beds, baths, sqft, last_sold_price, last_sold_date, raw_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            body.get("zpid"),
            body.get("address"),
            body.get("lat"),
            body.get("lng"),
            body.get("zestimate"),
            body.get("price_range", {}).get("low"),
            body.get("price_range", {}).get("high"),
            body.get("details", {}).get("beds"),
            body.get("details", {}).get("baths"),
            body.get("details", {}).get("sqft"),
            body.get("last_sold", {}).get("price"),
            body.get("last_sold", {}).get("date"),
            json.dumps(body),
        ))
        db.commit()
        return jsonify({"saved": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/saved")
def api_saved():
    db   = get_db()
    rows = db.execute(
        "SELECT * FROM saved_properties ORDER BY saved_at DESC"
    ).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/unsave/<int:prop_id>", methods=["DELETE"])
def api_unsave(prop_id):
    db = get_db()
    db.execute("DELETE FROM saved_properties WHERE id = ?", (prop_id,))
    db.commit()
    return jsonify({"deleted": True})

@app.route("/saved")
def saved():
    return render_template("index.html")

@app.route("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "rapidapi_key": bool(RAPIDAPI_KEY),
        "ts": datetime.now().isoformat()
    })

if __name__ == "__main__":
    app.run(debug=True, port=5001)
