/* CurbCheck — frontend logic */
'use strict';

let currentProperty = null;
let savedIds = new Set(JSON.parse(localStorage.getItem('savedZpids') || '[]'));

// ── Formatting helpers ──────────────────────────────────────

const fmt = {
  price: n => n ? '$' + Number(n).toLocaleString() : '—',
  range: (lo, hi) => lo && hi ? `$${Math.round(lo/1000)}K – $${Math.round(hi/1000)}K` : lo ? fmt.price(lo) : '—',
  date:  s => s ? new Date(s.slice(0,10)).toLocaleDateString('en-US',{month:'short',year:'numeric'}) : null,
  sqft:  n => n ? Number(n).toLocaleString() + ' sqft' : null,
  ppsf:  n => n ? '$' + n + '/sqft' : '—',
};

// ── GPS + Scan ──────────────────────────────────────────────

function scanLocation() {
  if (!navigator.geolocation) {
    showToast('Geolocation not supported on this device');
    return;
  }

  setLoading(true, 'Getting your location…');
  document.getElementById('scanBtn').classList.add('scanning');

  navigator.geolocation.getCurrentPosition(
    pos => {
      setLoading(true, 'Finding nearby property…');
      fetchProperty({ lat: pos.coords.latitude, lng: pos.coords.longitude });
    },
    err => {
      setLoading(false);
      document.getElementById('scanBtn').classList.remove('scanning');
      const msgs = {
        1: 'Location access denied — please allow in your browser settings.',
        2: 'Location unavailable. Try again.',
        3: 'Location request timed out.',
      };
      showToast(msgs[err.code] || 'Could not get location');
    },
    { enableHighAccuracy: true, timeout: 12000, maximumAge: 5000 }
  );
}

async function fetchProperty(body) {
  try {
    const res  = await fetch('/api/lookup', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
    });
    const data = await res.json();

    setLoading(false);
    document.getElementById('scanBtn').classList.remove('scanning');

    if (!res.ok || data.error) {
      showToast(data.error || 'Property not found');
      return;
    }

    currentProperty = data;
    renderProperty(data);
    showSheet('propertySheet');

  } catch (e) {
    setLoading(false);
    document.getElementById('scanBtn').classList.remove('scanning');
    showToast('Network error — check your connection');
  }
}

// ── Render property card ────────────────────────────────────

function renderProperty(d) {
  // Address
  el('propAddress').textContent = d.display_address || d.address || '—';

  // Zillow link
  if (d.zillow_url) {
    el('propZillowLink').href = d.zillow_url;
    el('propZillowLink').style.display = 'inline';
  } else {
    el('propZillowLink').style.display = 'none';
  }

  // Save button state
  const isSaved = d.zpid && savedIds.has(d.zpid);
  const saveBtn = el('saveBtn');
  saveBtn.textContent = isSaved ? '♥' : '♡';
  saveBtn.classList.toggle('saved', isSaved);

  // Price range
  const r = d.price_range || {};
  el('priceRange').textContent = fmt.range(r.low, r.high);
  el('priceZestimate').textContent = d.zestimate
    ? `Zestimate: ${fmt.price(d.zestimate)}`
    : '';
  el('priceSource').textContent = r.source ? `Source: ${r.source}` : '';

  // Confidence
  const conf = d.confidence || {};
  renderConfidence(conf);

  // Detail chips
  const det = d.details || {};
  const chips = [
    det.beds  ? { val: det.beds,            lbl: 'Beds'  } : null,
    det.baths ? { val: det.baths,           lbl: 'Baths' } : null,
    det.sqft  ? { val: Number(det.sqft).toLocaleString(), lbl: 'Sqft' } : null,
    det.year_built ? { val: det.year_built, lbl: 'Built' } : null,
  ].filter(Boolean);

  el('detailChips').innerHTML = chips.map(c =>
    `<div class="chip"><div class="chip-val">${c.val}</div><div class="chip-lbl">${c.lbl}</div></div>`
  ).join('');

  // Price per sqft
  if (d.price_per_sqft || d.area_avg_price_sqft) {
    el('ppsfRow').style.display = 'flex';
    el('ppsfVal').textContent = fmt.ppsf(d.price_per_sqft);
    el('ppsfAvg').textContent = fmt.ppsf(d.area_avg_price_sqft);
  } else {
    el('ppsfRow').style.display = 'none';
  }

  // Last sold
  const ls = d.last_sold || {};
  if (ls.price) {
    el('lastSoldSection').style.display = 'block';
    const dateStr = fmt.date(ls.date);
    el('lastSold').textContent = fmt.price(ls.price) + (dateStr ? ` · ${dateStr}` : '');
  } else {
    el('lastSoldSection').style.display = 'none';
  }

  // Confidence reasons
  if (conf.reasons && conf.reasons.length) {
    el('confidenceSection').style.display = 'block';
    el('reasonsList').innerHTML = conf.reasons.map(r =>
      `<li>${r}</li>`
    ).join('');
  } else {
    el('confidenceSection').style.display = 'none';
  }

  // Comps
  const comps = d.comps || [];
  if (comps.length) {
    el('compsSection').style.display = 'block';
    el('compsCount').textContent = `(${comps.length})`;
    el('compsList').innerHTML = comps.map(c => `
      <div class="comp-row">
        <div>
          <div class="comp-addr">${c.address}</div>
          <div class="comp-meta">
            ${c.beds ? c.beds + 'bd' : ''} ${c.baths ? c.baths + 'ba' : ''} ${c.sqft ? '· ' + Number(c.sqft).toLocaleString() + ' sqft' : ''}
            ${c.sold_date ? ' · Sold ' + fmt.date(c.sold_date) : ''}
          </div>
        </div>
        <div>
          <div class="comp-price">${fmt.price(c.price)}</div>
          ${c.price_sqft ? `<div class="comp-ppsf">${fmt.ppsf(c.price_sqft)}</div>` : ''}
        </div>
      </div>
    `).join('');
  } else {
    el('compsSection').style.display = 'none';
  }

  // Price history
  const history = d.price_history || [];
  if (history.length) {
    el('historySection').style.display = 'block';
    el('historyList').innerHTML = history.map(h => `
      <div class="history-row">
        <div>
          <div class="history-date">${fmt.date(h.date) || h.date}</div>
          ${h.event ? `<div class="history-event">${h.event}</div>` : ''}
        </div>
        <div class="history-price">${fmt.price(h.price)}</div>
      </div>
    `).join('');
  } else {
    el('historySection').style.display = 'none';
  }

  // Disclaimer
  el('disclaimer').textContent =
    `Estimates from ${d.sources ? d.sources.join(', ') : 'Zillow'} as of ${d.data_as_of || 'recent data'}. ` +
    `CurbCheck price ranges are not appraisals. Actual sale prices vary. ` +
    `Confirm with a licensed real estate agent before making decisions.`;
}

function renderConfidence(conf) {
  const level    = (conf.level || 'LOW').toLowerCase();
  const colorCls = level;

  // 5 dots: HIGH=5, MEDIUM=3, LOW=1
  const filled = level === 'high' ? 5 : level === 'medium' ? 3 : 1;
  el('confidenceDots').innerHTML = Array.from({length: 5}, (_,i) =>
    `<div class="confidence-dot${i < filled ? ` filled ${colorCls}` : ''}"></div>`
  ).join('');

  const lbl = el('confidenceLabel');
  lbl.textContent = (conf.level || 'LOW') + ' CONFIDENCE';
  lbl.className   = `confidence-label ${colorCls}`;
}

// ── Save / unsave ───────────────────────────────────────────

async function saveProperty() {
  if (!currentProperty) return;

  const zpid    = currentProperty.zpid;
  const saveBtn = el('saveBtn');

  if (zpid && savedIds.has(zpid)) {
    // Unsave
    savedIds.delete(zpid);
    saveBtn.textContent = '♡';
    saveBtn.classList.remove('saved');
    localStorage.setItem('savedZpids', JSON.stringify([...savedIds]));
    showToast('Removed from saved');
    updateSavedCount();
    return;
  }

  try {
    const res = await fetch('/api/save', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(currentProperty),
    });
    if (res.ok) {
      if (zpid) savedIds.add(zpid);
      localStorage.setItem('savedZpids', JSON.stringify([...savedIds]));
      saveBtn.textContent = '♥';
      saveBtn.classList.add('saved');
      showToast('Saved ♥');
      updateSavedCount();
    }
  } catch (e) {
    showToast('Could not save — check connection');
  }
}

async function showSaved() {
  const res   = await fetch('/api/saved');
  const props = await res.json();

  const list = el('savedList');
  if (!props.length) {
    list.innerHTML = '<div class="empty-state">No saved properties yet.<br>Hit ♡ on any scan to save it.</div>';
  } else {
    list.innerHTML = props.map(p => `
      <div class="saved-card" onclick="loadSaved(${p.id})">
        <div>
          <div class="saved-addr">${p.address}</div>
          <div class="saved-date">Saved ${fmt.date(p.saved_at)}</div>
        </div>
        <div class="saved-price">${p.zestimate ? fmt.price(p.zestimate) : '—'}</div>
      </div>
    `).join('');
  }

  updateSavedCount(props.length);
  showSheet('savedSheet');
}

async function loadSaved(id) {
  const res   = await fetch('/api/saved');
  const props = await res.json();
  const prop  = props.find(p => p.id === id);
  if (!prop) return;

  try {
    const parsed = JSON.parse(prop.raw_json);
    currentProperty = parsed;
    closeSaved();
    renderProperty(parsed);
    showSheet('propertySheet');
  } catch (e) {
    showToast('Could not load property');
  }
}

function updateSavedCount(n) {
  if (n === undefined) {
    fetch('/api/saved').then(r => r.json()).then(p => {
      el('savedCount').textContent = p.length;
    });
  } else {
    el('savedCount').textContent = n;
  }
}

// ── Zillow opener ───────────────────────────────────────────

function openZillow() {
  if (currentProperty?.zillow_url) {
    window.open(currentProperty.zillow_url, '_blank');
  } else if (currentProperty?.address) {
    const q = encodeURIComponent(currentProperty.address);
    window.open(`https://www.zillow.com/homes/${q}_rb/`, '_blank');
  }
}

// ── Sheet helpers ───────────────────────────────────────────

function showSheet(id)  { el(id).classList.remove('hidden'); }
function closeSheet()   { el('propertySheet').classList.add('hidden'); currentProperty = null; }
function closeSaved()   { el('savedSheet').classList.add('hidden'); }

// ── Loading ─────────────────────────────────────────────────

function setLoading(show, msg) {
  const ov = el('loadingOverlay');
  if (show) {
    el('loadingMsg').textContent = msg || 'Looking up property…';
    ov.classList.remove('hidden');
  } else {
    ov.classList.add('hidden');
  }
}

// ── Toast ────────────────────────────────────────────────────

let toastTimer;
function showToast(msg) {
  const t = el('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), 3000);
}

// ── Util ─────────────────────────────────────────────────────

function el(id) { return document.getElementById(id); }

// ── Init ─────────────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
  updateSavedCount();

  // Handle saved view route
  if (window.location.pathname === '/saved') {
    showSaved();
  }
});
