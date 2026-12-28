const state = {
  tab: "radar",
  ring: "all",
  area: "all",
  portal: "all",
  propertyType: "all",
  maxPrice: "1500",
  woodFloor: "0",
  sort: "score",
  listings: [],
  anchor: { lat: 51.545, lon: -0.0565 },
  samer: { name: "Samer", address: "4a Kenninghall Rd, E5", lat: 51.5584252, lon: -0.0634251, url: "https://maps.app.goo.gl/zCFeZ2Jiov8o7Mnp9" },
  map: null,
  markersLayer: null,
};

const $ = (id) => document.getElementById(id);

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Error de servidor");
  return data;
}

function initMap() {
  const container = $("radarMap");
  if (!container) return;

  if (typeof L !== "undefined") {
    state.map = L.map("radarMap", { zoomControl: true }).setView([state.anchor.lat, state.anchor.lon], 12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 18,
    }).addTo(state.map);

    // Draw Hackney Core + Ring 1 + Ring 2 concentric circles (mature Sandgrain/Blonde palette)
    L.circle([state.anchor.lat, state.anchor.lon], {
      radius: 2300, color: "#1d4434", weight: 1.6, fillColor: "#1d4434", fillOpacity: 0.12,
    }).addTo(state.map);
    L.circle([state.anchor.lat, state.anchor.lon], {
      radius: 4300, color: "#d95525", weight: 1.3, dashArray: "5 5", fillColor: "#d95525", fillOpacity: 0.05,
    }).addTo(state.map);
    L.circle([state.anchor.lat, state.anchor.lon], {
      radius: 6800, color: "#2349a8", weight: 1.1, dashArray: "4 6", fillOpacity: 0.025,
    }).addTo(state.map);

    state.markersLayer = L.layerGroup().addTo(state.map);

    // Pinned marker for Samer (4a Kenninghall Rd, E5)
    const samerIcon = L.divIcon({
      className: "samer-pin",
      html: `<div style="background:#f2c81c;color:#141412;border:1.5px solid #141412;padding:2px 6px;font-family:'SF Mono',monospace;font-size:9.5px;font-weight:800;letter-spacing:0.08em;box-shadow:2px 2px 0 rgba(20,20,18,0.85);white-space:nowrap;">★ SAMER</div>`,
      iconSize: [70, 20],
      iconAnchor: [35, 10],
    });
    L.marker([state.samer.lat, state.samer.lon], { icon: samerIcon, zIndexOffset: 1000 })
      .bindPopup(
        `<div style="font-family:sans-serif;min-width:160px;">
          <strong>★ Samer</strong><br/>
          <span>${escapeHtml(state.samer.address)}</span><br/>
          <a href="${escapeHtml(state.samer.url)}" target="_blank" rel="noopener" style="color:#1d4d3a;font-weight:700;">Abrir en Google Maps ↗</a>
        </div>`
      )
      .addTo(state.map);
  } else {
    renderFallbackSvgMap([]);
  }
}

function renderFallbackSvgMap(listings) {
  const container = $("radarMap");
  if (!container) return;
  const w = 520, h = 290, cx = w / 2, cy = h / 2;
  const colors = { 0: "#1d4434", 1: "#d95525", 2: "#2349a8" };
  let dots = "";
  for (const item of listings) {
    if (!item.lat || !item.lon) continue;
    const dx = (item.lon - state.anchor.lon) * 1850;
    const dy = -(item.lat - state.anchor.lat) * 2900;
    const x = Math.max(16, Math.min(w - 16, cx + dx));
    const y = Math.max(16, Math.min(h - 16, cy + dy));
    const col = colors[item.ring] || "#625e55";
    dots += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${item.is_important ? 6.5 : 4.8}" fill="${col}" stroke="#141412" stroke-width="1.2"><title>${escapeHtml(item.title)} (£${item.price_pcm || "?"})</title></circle>`;
  }
  container.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" style="background:#eae3d3;">
      <circle cx="${cx}" cy="${cy}" r="120" fill="none" stroke="#2349a8" stroke-opacity="0.5" stroke-dasharray="4 4"/>
      <circle cx="${cx}" cy="${cy}" r="76" fill="none" stroke="#d95525" stroke-opacity="0.6" stroke-dasharray="4 4"/>
      <circle cx="${cx}" cy="${cy}" r="42" fill="#1d4434" fill-opacity="0.14" stroke="#1d4434" stroke-opacity="0.88"/>
      <text x="${cx}" y="${cy + 3}" text-anchor="middle" fill="#1d4434" font-size="9.5" font-weight="800" font-style="italic">hackney</text>
      ${dots}
    </svg>`;
}

function updateMapMarkers(listings) {
  if (!state.map || !state.markersLayer) {
    renderFallbackSvgMap(listings);
    return;
  }
  state.markersLayer.clearLayers();
  const colors = { 0: "#1d4434", 1: "#d95525", 2: "#2349a8" };
  for (const item of listings) {
    if (!item.lat || !item.lon) continue;
    const color = colors[item.ring] || "#625e55";
    const marker = L.circleMarker([item.lat, item.lon], {
      radius: item.is_important ? 8 : 5.8,
      fillColor: color,
      color: "#141412",
      weight: item.is_important ? 1.8 : 1.2,
      fillOpacity: 0.93,
    });
    const price = item.price_pcm ? `£${item.price_pcm.toLocaleString()}/mes` : "£?";
    marker.bindPopup(
      `<div style="min-width:190px;font-family:sans-serif;">
        <strong>${escapeHtml(item.title)}</strong><br/>
        <span>${escapeHtml(item.area)} (${escapeHtml(item.ring_label)})</span><br/>
        <strong style="color:#059669;">${price}</strong> · Score <strong>${item.total_score}/10</strong>
      </div>`
    );
    marker.addTo(state.markersLayer);
  }
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderStats(stats) {
  $("statActive").textContent = stats.active ?? 0;
  $("statImportant").textContent = stats.important ?? 0;
  $("statRing0").textContent = stats.ring0 ?? 0;
  $("statRing1").textContent = stats.ring1 ?? 0;
  $("statRing2").textContent = stats.ring2 ?? 0;
  $("statRejected").textContent = stats.rejected ?? 0;

  const demoBanner = $("demoBanner");
  if ((stats.demo_count || 0) > 0) demoBanner.classList.remove("hidden");
  else demoBanner.classList.add("hidden");
}

function renderListings(listings) {
  const container = $("listingsContainer");
  if (!listings.length) {
    container.innerHTML = `
      <div class="empty-state">
        <h3>Sin pisos activos todavía (0 datos falsos)</h3>
        <p>Hemos limpiado los ejemplos demo para que solo veas pisos reales. Activa las <strong>Alertas de los 5 portales</strong> en la pestaña <strong>🔗 Portales</strong> + tu correo en <strong>⚙️ Email y Automatización</strong>, o pulsa <strong>+ Analizar / Pegar Piso</strong> para añadir un anuncio real ahora mismo.</p>
      </div>`;
    updateMapMarkers([]);
    return;
  }

  container.innerHTML = listings.map((item) => {
    const ringClass = item.ring === 0 ? "badge-r0" : item.ring === 1 ? "badge-r1" : "badge-r2";
    const priceStr = item.price_pcm ? `£${item.price_pcm.toLocaleString()}` : "£?";
    const prosHtml = (item.pros || []).map((p) => `<li class="pro">✓ ${escapeHtml(p)}</li>`).join("");
    const consHtml = (item.cons || []).map((c) => `<li class="con">• ${escapeHtml(c)}</li>`).join("");
    const rejectBox = item.is_rejected
      ? `<div class="reject-box"><strong>Filtrado automáticamente:</strong> ${escapeHtml(item.reject_reason)}</div>`
      : "";

    const openUrlBtn = item.url
      ? `<a class="btn btn-primary btn-sm" href="${escapeHtml(item.url)}" target="_blank" rel="noopener">Abrir en ${escapeHtml(item.portal)} ↗</a>`
      : "";

    const sqmHtml = item.area_sqm != null
      ? `<span class="badge badge-type">${item.area_sqm} m²</span>`
      : "";

    const walkHtml = item.walk_samer_mins != null
      ? `<a class="badge" href="https://www.google.com/maps/dir/?api=1&origin=${item.lat},${item.lon}&destination=${state.samer.lat},${state.samer.lon}&travelmode=walking" target="_blank" rel="noopener" style="background:#f2c81c;color:#141412;border-color:#141412;text-decoration:none;" title="Ver ruta caminando a Samer (${escapeHtml(state.samer.address)})">● ${item.walk_samer_mins} min a Samer</a>`
      : "";

    const photoHtml = item.image_url
      ? `<a href="${escapeHtml(item.url || "#")}" target="_blank" rel="noopener" class="card-photo-wrap"><img class="card-photo" src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.title)}" loading="lazy" onerror="this.parentElement.style.display='none'" /></a>`
      : "";

    return `
      <article class="card ${item.is_important && !item.is_rejected ? "card-important" : ""} ${item.is_rejected ? "card-rejected" : ""}">
        ${photoHtml}
        <div class="card-top">
          <div class="badges">
            ${item.is_important && !item.is_rejected ? `<span class="badge badge-imp">🔥 IMPORTANTE</span>` : ""}
            <span class="badge ${ringClass}">${escapeHtml(item.ring_label)}</span>
            <span class="badge badge-type">${item.property_type === "1-bed" ? "1-Bed" : "Studio"}</span>
            ${sqmHtml}
            ${item.negotiable ? `<span class="badge badge-neg">Negociable a £1,400</span>` : ""}
            ${item.has_wood_floor ? `<span class="badge" style="background:#7a5230;color:#fff;border-color:#7a5230;">madera ${item.wood_source === "foto" ? `(${item.wood_confidence}%)` : item.wood_source ? `(${escapeHtml(item.wood_source)})` : ""}</span>` : ""}
            ${item.bills_included ? `<span class="badge badge-r0">Bills inc.</span>` : ""}
            ${item.is_demo ? `<span class="badge badge-demo">Demo</span>` : ""}
            <span class="badge badge-portal">${escapeHtml(item.portal)}</span>
          </div>
          <div class="score-ring" title="Puntuación global">
            <strong>${item.total_score}</strong>
            <span>/ 10</span>
          </div>
        </div>

        <h3 class="card-title">${escapeHtml(item.title)}</h3>

        <div class="card-meta">
          <div class="price">${priceStr} <small>/ mes ${item.was_weekly ? "(conv. semanal)" : "solo alquiler"}</small></div>
          <div class="loc-line">📍 ${escapeHtml(item.area)} (${escapeHtml(item.postcode)}) · ${item.distance_hackney_km} km ${walkHtml}</div>
        </div>

        <div class="subscores">
          <div class="subscore-item">
            Hackney
            <strong>${item.location_score}/10</strong>
            <div class="bar"><div class="bar-fill" style="width:${item.location_score * 10}%;background:#1d4434;"></div></div>
          </div>
          <div class="subscore-item">
            Encanto
            <strong>${item.charm_score}/10</strong>
            <div class="bar"><div class="bar-fill" style="width:${item.charm_score * 10}%;background:#2349a8;"></div></div>
          </div>
          <div class="subscore-item">
            Valor / Tipo
            <strong>${item.value_score}/10</strong>
            <div class="bar"><div class="bar-fill" style="width:${item.value_score * 10}%;background:#d95525;"></div></div>
          </div>
        </div>

        ${rejectBox}

        <ul class="bullets">${prosHtml}${consHtml}</ul>

        <div class="card-actions">
          ${openUrlBtn}
          <button class="btn btn-secondary btn-sm" onclick="copyTenantMessage(${item.id})">📋 Copiar mensaje Julio</button>
          <a class="btn btn-ghost btn-sm" href="/api/listings/${item.id}/email-preview" target="_blank" rel="noopener">✉️ Ver email</a>
          <div class="status-row">
            <button class="status-btn ${item.status === "favorite" ? "active" : ""}" onclick="setStatus(${item.id}, 'favorite')">⭐ Favorito</button>
            <button class="status-btn ${item.status === "contacted" ? "active" : ""}" onclick="setStatus(${item.id}, 'contacted')">📩 Contactado</button>
            <button class="status-btn ${item.status === "viewing" ? "active" : ""}" onclick="setStatus(${item.id}, 'viewing')">👀 Visita</button>
            <button class="status-btn discard ${item.status === "discarded" ? "active" : ""}" onclick="setStatus(${item.id}, 'discarded')">✕ Descartar</button>
          </div>
        </div>
      </article>
    `;
  }).join("");

  updateMapMarkers(listings);
}

async function loadListings() {
  const params = new URLSearchParams();
  params.set("sort", state.sort);

  if (state.tab === "rejected") {
    params.set("only_rejected", "1");
  } else {
    if (state.tab === "important") params.set("only_important", "1");
    if (state.ring !== "all") params.set("ring", state.ring);
    if (state.area !== "all") params.set("area", state.area);
    if (state.portal !== "all") params.set("portal", state.portal);
    if (state.propertyType !== "all") params.set("property_type", state.propertyType);
    if (state.maxPrice) params.set("max_price", state.maxPrice);
    if (state.woodFloor === "1") params.set("wood_floor", "1");
  }

  try {
    const data = await api(`/api/listings?${params.toString()}`);
    let rows = data.listings || [];
    if (state.tab === "saved") {
      rows = rows.filter((x) => ["favorite", "contacted", "viewing"].includes(x.status));
    } else if (state.tab !== "rejected") {
      rows = rows.filter((x) => x.status !== "discarded");
    }
    state.listings = rows;
    if (data.samer) state.samer = data.samer;
    renderStats(data.stats || {});
    renderListings(rows);
  } catch (err) {
    showToast(err.message);
  }
}

window.copyTenantMessage = async function (id) {
  const item = state.listings.find((x) => x.id === id);
  if (!item) return;
  try {
    await navigator.clipboard.writeText(item.suggested_message || "");
    showToast("Mensaje de Julio copiado al portapapeles (listo para pegar).");
  } catch {
    prompt("Copia el mensaje para enviar:", item.suggested_message || "");
  }
};

window.setStatus = async function (id, newStatus) {
  const item = state.listings.find((x) => x.id === id);
  const target = item && item.status === newStatus ? "new" : newStatus;
  try {
    await api(`/api/listings/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: target }),
    });
    showToast(target === "discarded" ? "Piso descartado." : "Estado actualizado.");
    loadListings();
  } catch (err) {
    showToast(err.message);
  }
};

async function loadPortals() {
  try {
    const data = await api("/api/portals");
    const portals = data.portals || [];
    const renderCard = (p) => `
      <div class="portal-card">
        <span class="portal-tag">${escapeHtml(p.tag)}</span>
        <h3>${escapeHtml(p.portal)}</h3>
        <p class="muted" style="margin:0;flex:1;">${escapeHtml(p.description)}</p>
        <a class="btn btn-primary btn-sm" href="${escapeHtml(p.url)}" target="_blank" rel="noopener">Abrir ${escapeHtml(p.portal)} ↗</a>
      </div>`;
    const main = portals.filter((p) => p.category !== "nicho");
    const niche = portals.filter((p) => p.category === "nicho");
    if ($("portalsMainGrid")) $("portalsMainGrid").innerHTML = main.map(renderCard).join("");
    if ($("portalsNicheGrid")) $("portalsNicheGrid").innerHTML = niche.map(renderCard).join("");
  } catch (err) {
    showToast(err.message);
  }
}

async function loadSettings() {
  try {
    const { settings } = await api("/api/settings");
    $("setEmailEnabled").checked = !!settings.email_alerts_enabled;
    $("setRecipient").value = settings.recipient_email || "";
    $("setThreshold").value = settings.important_score_threshold ?? 8.5;
    $("setSmtpHost").value = settings.smtp_host || "smtp.gmail.com";
    $("setSmtpPort").value = settings.smtp_port || 587;
    $("setSmtpUser").value = settings.smtp_user || "";
    $("setSmtpPass").value = settings.smtp_password || "";
    $("setImapEnabled").checked = !!settings.imap_enabled;
    $("setImapHost").value = settings.imap_host || "imap.gmail.com";
    $("setImapFolder").value = settings.imap_folder || "INBOX";
    $("setImapUser").value = settings.imap_user || "";
    $("setImapPass").value = settings.imap_password || "";
    $("setPollMins").value = settings.poll_interval_minutes || 5;
  } catch (err) {
    showToast(err.message);
  }
}

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll("#mainTabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $("viewListings").classList.toggle("hidden", ["portals", "settings"].includes(tab));
  $("viewPortals").classList.toggle("hidden", tab !== "portals");
  $("viewSettings").classList.toggle("hidden", tab !== "settings");

  if (tab === "portals") loadPortals();
  else if (tab === "settings") loadSettings();
  else {
    loadListings();
    if (state.map) setTimeout(() => state.map.invalidateSize(), 60);
  }
}

function bindEvents() {
  document.querySelectorAll("#mainTabs .tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  const bindPills = (containerId, key) => {
    document.querySelectorAll(`#${containerId} .pill`).forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(`#${containerId} .pill`).forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state[key] = btn.dataset.val;
        loadListings();
      });
    });
  };
  bindPills("filterRing", "ring");
  bindPills("filterAreaPills", "area");
  bindPills("filterPortal", "portal");
  bindPills("filterType", "propertyType");
  bindPills("filterPrice", "maxPrice");
  bindPills("filterWood", "woodFloor");

  $("filterSort").addEventListener("change", (e) => {
    state.sort = e.target.value;
    loadListings();
  });

  // Modal controls
  const openModal = () => $("addModal").classList.remove("hidden");
  const closeModal = () => $("addModal").classList.add("hidden");
  $("btnAddModal").addEventListener("click", openModal);
  $("closeModalBtn").addEventListener("click", closeModal);
  $("closeModalBackdrop").addEventListener("click", closeModal);

  $("tabPasteMode").addEventListener("click", () => {
    $("tabPasteMode").classList.add("active");
    $("tabManualMode").classList.remove("active");
    $("pasteForm").classList.remove("hidden");
    $("manualForm").classList.add("hidden");
  });
  $("tabManualMode").addEventListener("click", () => {
    $("tabManualMode").classList.add("active");
    $("tabPasteMode").classList.remove("active");
    $("manualForm").classList.remove("hidden");
    $("pasteForm").classList.add("hidden");
  });

  $("pasteForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/ingest/paste", {
        method: "POST",
        body: JSON.stringify({
          subject: $("pasteSubject").value,
          raw_text: $("pasteRaw").value,
        }),
      });
      showToast(res.message || "Piso analizado.");
      $("pasteSubject").value = "";
      $("pasteRaw").value = "";
      closeModal();
      switchTab("radar");
    } catch (err) {
      showToast(err.message);
    }
  });

  $("manualForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/listings", {
        method: "POST",
        body: JSON.stringify({
          title: $("manTitle").value,
          portal: $("manPortal").value,
          price_pcm: Number($("manPrice").value),
          property_type: $("manType").value,
          area: $("manArea").value,
          postcode: $("manPostcode").value,
          url: $("manUrl").value,
          description: $("manDesc").value,
        }),
      });
      showToast(res.message || "Piso añadido y puntuado.");
      $("manualForm").reset();
      closeModal();
      switchTab("radar");
    } catch (err) {
      showToast(err.message);
    }
  });

  $("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({
          email_alerts_enabled: $("setEmailEnabled").checked,
          recipient_email: $("setRecipient").value.trim(),
          important_score_threshold: Number($("setThreshold").value || 8.5),
          smtp_host: $("setSmtpHost").value.trim(),
          smtp_port: Number($("setSmtpPort").value || 587),
          smtp_user: $("setSmtpUser").value.trim(),
          smtp_password: $("setSmtpPass").value,
          imap_enabled: $("setImapEnabled").checked,
          imap_host: $("setImapHost").value.trim(),
          imap_folder: $("setImapFolder").value.trim() || "INBOX",
          imap_user: $("setImapUser").value.trim(),
          imap_password: $("setImapPass").value,
          poll_interval_minutes: Number($("setPollMins").value || 5),
        }),
      });
      showToast("Configuración guardada correctamente.");
    } catch (err) {
      showToast(err.message);
    }
  });

  $("btnTestEmail").addEventListener("click", async () => {
    try {
      const res = await api("/api/email/test", { method: "POST" });
      showToast(res.message);
    } catch (err) {
      showToast(err.message);
    }
  });

  $("btnSync").addEventListener("click", async () => {
    const btn = $("btnSync");
    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = "↻ buscando en vivo...";
    try {
      const res = await api("/api/sync", { method: "POST" });
      showToast(res.message);
      loadListings();
    } catch (err) {
      showToast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = prev;
    }
  });

  $("btnClearDemo").addEventListener("click", async () => {
    try {
      const res = await api("/api/demo/clear", { method: "POST" });
      showToast(`Eliminados ${res.removed} ejemplos demo.`);
      loadListings();
    } catch (err) {
      showToast(err.message);
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initMap();
  bindEvents();
  loadListings();
});
