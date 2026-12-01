/**
 * Geoportal Arriendos Santiago & Ñuñoa - Visor WebGIS Escalable (estilo Geoportal IKAP)
 */

const BASEMAPS = {};
let map = null;
let layerControlState = {
    departamento: true,
    casa: true,
    metro: true,
    bus: true,
    work: true,
};
let useClustering = false;

let propertiesLayerDepto = L.layerGroup();
let propertiesLayerCasa = L.layerGroup();
let clusterDepto = null;
let clusterCasa = null;
let metroLayer = L.layerGroup();
let busLayer = L.layerGroup();
let workLayer = L.layerGroup();

let ALL_FEATURES = [];
let META_DATA = {};
let STATIONS_DATA = null;
let BUS_STOPS_DATA = null;
let SUMMARY_CHART = null;
let MARKER_BY_ID = {};
let GALLERIES_BY_ID = {};
let LIGHTBOX_STATE = { id: null, idx: 0 };

function fmtCLP(val) {
    const n = Math.round(Number(val) || 0);
    return "$" + n.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

function escapeHtml(str) {
    return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

document.addEventListener("DOMContentLoaded", async () => {
    initMap();
    initSidebar();
    await loadAllData();
    renderStaticLayers();
    renderInfoTab();
    applyFilters();
});

function initMap() {
    BASEMAPS.hybrid = L.tileLayer("https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {
        maxZoom: 20,
        attribution: "&copy; Google Maps",
    });
    BASEMAPS.sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19,
        attribution: "Tiles &copy; Esri",
    });
    BASEMAPS.street = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19,
        attribution: "Tiles &copy; Esri",
    });

    map = L.map("map", {
        center: [-33.4510, -70.6020],
        zoom: 13,
        layers: [BASEMAPS.hybrid],
        zoomControl: false,
    });
    L.control.zoom({ position: "bottomleft" }).addTo(map);
    L.control.scale({ imperial: false }).addTo(map);

    if (typeof L.markerClusterGroup === "function") {
        clusterDepto = L.markerClusterGroup({ disableClusteringAtZoom: 17 });
        clusterCasa = L.markerClusterGroup({ disableClusteringAtZoom: 17 });
    }

    metroLayer.addTo(map);
    busLayer.addTo(map);
    workLayer.addTo(map);
    propertiesLayerDepto.addTo(map);
    propertiesLayerCasa.addTo(map);
}

function initSidebar() {
    const sidebar = document.getElementById("sidebar");
    const toggleBtn = document.getElementById("sidebarToggle");
    if (window.innerWidth <= 768) {
        sidebar.classList.add("collapsed");
    }
    toggleBtn.addEventListener("click", () => {
        sidebar.classList.toggle("collapsed");
        setTimeout(() => { if (map) map.invalidateSize(); }, 300);
    });
}

window.switchTab = function (tabId, btnEl) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
    if (btnEl) btnEl.classList.add("active");
    const pane = document.getElementById(tabId);
    if (pane) pane.classList.add("active");
};

window.setBaseMap = function (key) {
    Object.values(BASEMAPS).forEach((layer) => {
        if (map.hasLayer(layer)) map.removeLayer(layer);
    });
    if (BASEMAPS[key]) BASEMAPS[key].addTo(map);
    document.querySelectorAll(".basemap-btn").forEach((b) => b.classList.remove("active"));
    const mapBtnId = { hybrid: "btnBaseHybrid", sat: "btnBaseSat", street: "btnBaseStreet" }[key];
    if (mapBtnId && document.getElementById(mapBtnId)) {
        document.getElementById(mapBtnId).classList.add("active");
    }
};

async function loadAllData() {
    const bundled = window.GEOPORTAL_DATA || null;

    if (window.location.protocol !== "file:") {
        try {
            const [metaRes, propRes, estRes, busRes] = await Promise.all([
                fetch("data/meta.json"),
                fetch("data/propiedades.geojson"),
                fetch("data/estaciones_metro.geojson"),
                fetch("data/paraderos_red.geojson"),
            ]);
            if (metaRes.ok && propRes.ok && estRes.ok && busRes.ok) {
                META_DATA = await metaRes.json();
                const propFc = await propRes.json();
                ALL_FEATURES = propFc.features || [];
                STATIONS_DATA = await estRes.json();
                BUS_STOPS_DATA = await busRes.json();
                return;
            }
        } catch (err) {
            console.warn("Fetch fallback a bundle_data.js:", err);
        }
    }

    if (bundled) {
        META_DATA = bundled.meta || {};
        ALL_FEATURES = (bundled.propiedades && bundled.propiedades.features) || [];
        STATIONS_DATA = bundled.estaciones || { features: [] };
        BUS_STOPS_DATA = bundled.paraderos || { features: [] };
    }
}

function renderStaticLayers() {
    metroLayer.clearLayers();
    busLayer.clearLayers();
    workLayer.clearLayers();

    const factor = Number(META_DATA.factor_peatonal || 1.25);
    const rIdeal = Number(META_DATA.radio_metro_ideal_m || 800) / factor;
    const rMax = Number(META_DATA.radio_metro_max_m || 1050) / factor;
    const tierColors = { 1: "#14b8a6", 2: "#38bdf8", 3: "#94a3b8" };

    const stations = (STATIONS_DATA && STATIONS_DATA.features) || [];
    document.getElementById("count-metro").textContent = `${stations.length} estaciones`;

    stations.forEach((f) => {
        const [lon, lat] = f.geometry.coordinates;
        const p = f.properties || {};
        const color = tierColors[p.tier] || "#94a3b8";

        if (p.tier === 1 || p.tier === 2) {
            L.circle([lat, lon], {
                radius: rMax,
                color: color,
                weight: 1.2,
                dashArray: "4",
                fillOpacity: 0.05,
                interactive: false,
            }).addTo(metroLayer);

            L.circle([lat, lon], {
                radius: rIdeal,
                color: color,
                weight: 1.6,
                fillOpacity: 0.08,
                interactive: false,
            }).addTo(metroLayer);
        }

        const popup = `
            <div style="font-family:Inter,sans-serif;font-size:12px;">
                <b>Metro ${escapeHtml(p.nombre)}</b> (${escapeHtml(p.lineas)})<br>
                Tier ${p.tier} &middot; ${escapeHtml(p.comuna)}<br>
                A Guardia Vieja: ~${p.minutos_providencia} min<br>
                A Pepe Vila: ~${p.minutos_la_reina} min
            </div>`;
        L.circleMarker([lat, lon], {
            radius: p.tier === 1 ? 8 : 6,
            color: "#ffffff",
            weight: 1.8,
            fillColor: color,
            fillOpacity: 0.95,
        }).bindPopup(popup).bindTooltip(`Metro ${p.nombre} (Tier ${p.tier})`).addTo(metroLayer);
    });

    const stops = (BUS_STOPS_DATA && BUS_STOPS_DATA.features) || [];
    document.getElementById("count-bus").textContent = `${stops.length} paraderos`;
    stops.forEach((f) => {
        const [lon, lat] = f.geometry.coordinates;
        const p = f.properties || {};
        const popup = `
            <div style="font-family:Inter,sans-serif;font-size:12px;">
                <b>Paradero Red: ${escapeHtml(p.nombre)}</b><br>
                <b>Eje:</b> ${escapeHtml(p.eje)} (${escapeHtml(p.comuna)})<br>
                <b>Recorridos:</b> ${escapeHtml(p.recorridos)}<br>
                <b>Conecta con:</b> ${escapeHtml(p.destinos)}
            </div>`;
        L.circleMarker([lat, lon], {
            radius: 5,
            color: "#ffffff",
            weight: 1.5,
            fillColor: "#f97316",
            fillOpacity: 0.95,
        }).bindPopup(popup).bindTooltip(`Red ${p.nombre} · ${p.recorridos}`).addTo(busLayer);
    });

    const works = META_DATA.destinos_trabajo || [];
    works.forEach((w) => {
        if (w.lat == null || w.lon == null) return;
        const popup = `
            <div style="font-family:Inter,sans-serif;font-size:12px;">
                <b>${escapeHtml(w.nombre)}</b><br>
                <b>Referencia Metro:</b> ${escapeHtml(w.metro_ref)}
            </div>`;
        L.circleMarker([w.lat, w.lon], {
            radius: 9,
            color: "#ffffff",
            weight: 2,
            fillColor: "#ec4899",
            fillOpacity: 0.95,
        }).bindPopup(popup).bindTooltip(w.nombre).addTo(workLayer);
    });
}

function renderInfoTab() {
    document.getElementById("headerUpdated").textContent = `Actualizado: ${META_DATA.fecha_actualizacion || "--"}`;
    document.getElementById("infoUfLine").innerHTML = `<strong>UF aplicada:</strong> ${fmtCLP(META_DATA.uf_clp || 38500)}`;

    const profEl = document.getElementById("profilesInfoList");
    const perfiles = META_DATA.perfiles || {};
    const htmlParts = Object.entries(perfiles).map(([key, pf]) => {
        return `<p><strong>${escapeHtml(pf.etiqueta || key)}:</strong> ${pf.activos || 0} activos &middot; Meta ${fmtCLP(pf.presupuesto_objetivo)} (techo ${fmtCLP(pf.presupuesto_techo)}) &middot; ${(pf.comunas || []).join(", ")}</p>`;
    });
    profEl.innerHTML = htmlParts.join("") || "<p>Sin perfiles informados.</p>";
}

function markerColor(p) {
    if (p.tipo_propiedad === "casa") return "#a855f7";
    if (p.score >= 80) return "#16a34a";
    if (p.score >= 65) return "#2563eb";
    return "#d97706";
}

function buildPopupHtml(p) {
    const fotos = Array.isArray(p.fotos) ? p.fotos : [];
    const safeId = escapeHtml(p.id);
    GALLERIES_BY_ID[p.id] = {
        titulo: `[${Number(p.score).toFixed(1)}] ${p.direccion || p.titulo} (${fmtCLP(p.costo_total_clp)})`,
        photos: fotos,
    };

    let galHtml = `<div class="popup-nophoto">Sin fotos disponibles en este aviso</div>`;
    if (fotos.length > 0) {
        const nav = fotos.length > 1
            ? `<button type="button" class="popup-nav popup-prev" onclick="window.slidePopupPhoto('${safeId}', -1)">&#8249;</button>
               <button type="button" class="popup-nav popup-next" onclick="window.slidePopupPhoto('${safeId}', 1)">&#8250;</button>`
            : "";
        galHtml = `
            <div class="popup-gal">
                <img id="pimg-${safeId}" src="${escapeHtml(fotos[0])}" data-idx="0" loading="lazy" referrerpolicy="no-referrer"
                     onclick="window.openLightbox('${safeId}', parseInt(this.dataset.idx||'0',10))"
                     onerror="this.style.display='none'" />
                ${nav}
                <span class="popup-counter" id="pcnt-${safeId}">1 / ${fotos.length} &middot; Ampliar</span>
            </div>`;
    }

    const isCasa = p.tipo_propiedad === "casa";
    const tipoLabel = isCasa ? "CASA" : "DEPTO";
    const tipoClass = isCasa ? "tipo-casa" : "tipo-depto";
    const ggccNote = p.ggcc_estimado ? " (est.)" : "";
    const busTxt = p.paradero_cercano
        ? `${escapeHtml(p.paradero_cercano)} (${Math.round(p.dist_paradero_m)} m) &middot; ${escapeHtml(p.recorridos_bus)}`
        : "Sin paradero cercano";

    return `
        <div class="popup-box">
            ${galHtml}
            <div class="popup-badges">
                <span class="p-badge ${tipoClass}">${tipoLabel}</span>
                <span class="p-badge score">${Number(p.score).toFixed(1)} pts</span>
                <span class="p-badge">${escapeHtml(p.banda)}</span>
            </div>
            <strong>${escapeHtml(p.titulo)}</strong><br>
            <strong>Total:</strong> ${fmtCLP(p.costo_total_clp)} (Arr ${fmtCLP(p.arriendo_clp)} + GGCC ${fmtCLP(p.ggcc_clp)}${ggccNote})<br>
            <strong>Ubicación:</strong> ${escapeHtml(p.direccion || p.titulo)}, ${escapeHtml(p.comuna)}<br>
            <strong>Programa:</strong> ${p.dormitorios || "-"}D / ${p.banos || "-"}B / ${p.estacionamiento || 0} Estac ${p.m2_utiles ? "&middot; " + p.m2_utiles + " m²" : ""}<br>
            <strong>Metro:</strong> ${escapeHtml(p.estacion_cercana)} (${escapeHtml(p.lineas_metro)}) &middot; ${Math.round(p.dist_caminable_m || 0)} m (~${p.minutos_caminata || "-"} min)<br>
            <strong>Red:</strong> ${busTxt}<br>
            <strong>Mascota:</strong> ${escapeHtml(p.estado_gato)} ${p.mallas_detectadas ? "(Mallas OK)" : ""}<br>
            <a class="popup-link" href="${escapeHtml(p.url)}" target="_blank" rel="noopener">Abrir aviso en ${escapeHtml(p.fuente)} &rarr;</a>
        </div>`;
}

window.updateBudgetLabel = function (val) {
    document.getElementById("budgetValue").textContent = fmtCLP(val);
};

window.updateScoreLabel = function (val) {
    document.getElementById("scoreValue").textContent = `${val} pts`;
};

window.applyFilters = function () {
    const comuna = document.getElementById("filterComuna").value;
    const gato = document.getElementById("filterGato").value;
    const maxBudget = Number(document.getElementById("filterBudget").value || 850000);
    const minScore = Number(document.getElementById("filterMinScore").value || 0);

    const filtered = ALL_FEATURES.filter((f) => {
        const p = f.properties || {};
        if (comuna !== "ALL" && p.comuna !== comuna) return false;
        if (gato === "APTO" && p.estado_gato !== "Apto") return false;
        if (Number(p.costo_total_clp || 0) > maxBudget) return false;
        if (Number(p.score || 0) < minScore) return false;
        return true;
    });

    propertiesLayerDepto.clearLayers();
    propertiesLayerCasa.clearLayers();
    if (clusterDepto) clusterDepto.clearLayers();
    if (clusterCasa) clusterCasa.clearLayers();
    MARKER_BY_ID = {};
    GALLERIES_BY_ID = {};

    let nDepto = 0;
    let nCasa = 0;

    filtered.forEach((f) => {
        const [lon, lat] = f.geometry.coordinates;
        const p = f.properties || {};
        const marker = L.circleMarker([lat, lon], {
            radius: p.tipo_propiedad === "casa" ? 10 : 8,
            color: "#ffffff",
            weight: 1.6,
            fillColor: markerColor(p),
            fillOpacity: 0.93,
        });
        marker.bindPopup(() => buildPopupHtml(p), { maxWidth: 350 });
        marker.bindTooltip(`[${Number(p.score).toFixed(1)}] ${p.tipo_propiedad === "casa" ? "CASA" : "DEPTO"} · ${fmtCLP(p.costo_total_clp)} · ${p.direccion || p.titulo}`);

        MARKER_BY_ID[p.id] = marker;
        if (p.tipo_propiedad === "casa") {
            nCasa += 1;
            if (useClustering && clusterCasa) clusterCasa.addLayer(marker);
            else marker.addTo(propertiesLayerCasa);
        } else {
            nDepto += 1;
            if (useClustering && clusterDepto) clusterDepto.addLayer(marker);
            else marker.addTo(propertiesLayerDepto);
        }
    });

    document.getElementById("count-depto").textContent = `${nDepto} activos`;
    document.getElementById("count-casa").textContent = `${nCasa} activas`;

    syncTypeVisibility();
    updateStatsAndRanking(filtered);
};

function syncTypeVisibility() {
    [
        ["departamento", propertiesLayerDepto, clusterDepto],
        ["casa", propertiesLayerCasa, clusterCasa],
    ].forEach(([tipo, plainLayer, clusLayer]) => {
        const active = layerControlState[tipo];
        if (map.hasLayer(plainLayer)) map.removeLayer(plainLayer);
        if (clusLayer && map.hasLayer(clusLayer)) map.removeLayer(clusLayer);
        if (active) {
            if (useClustering && clusLayer) clusLayer.addTo(map);
            else plainLayer.addTo(map);
        }
    });
}

window.toggleTypeLayer = function (tipo, checked) {
    layerControlState[tipo] = checked;
    syncTypeVisibility();
};

window.toggleStaticLayer = function (key, checked) {
    layerControlState[key] = checked;
    const layerMap = { metro: metroLayer, bus: busLayer, work: workLayer };
    const layer = layerMap[key];
    if (!layer) return;
    if (checked && !map.hasLayer(layer)) layer.addTo(map);
    if (!checked && map.hasLayer(layer)) map.removeLayer(layer);
};

window.toggleClustering = function (checked) {
    useClustering = checked;
    applyFilters();
};

function updateStatsAndRanking(filtered) {
    const deptos = filtered.filter((f) => f.properties.tipo_propiedad !== "casa");
    const casas = filtered.filter((f) => f.properties.tipo_propiedad === "casa");
    const avg = filtered.length
        ? filtered.reduce((acc, f) => acc + Number(f.properties.costo_total_clp || 0), 0) / filtered.length
        : 0;

    document.getElementById("kpi-total").textContent = filtered.length;
    document.getElementById("kpi-deptos").textContent = deptos.length;
    document.getElementById("kpi-casas").textContent = casas.length;
    document.getElementById("kpi-avg").textContent = fmtCLP(avg);

    // Chart.js por comuna y tipo
    const comunas = ["Ñuñoa", "Santiago"];
    const deptoCounts = comunas.map((c) => deptos.filter((f) => f.properties.comuna === c).length);
    const casaCounts = comunas.map((c) => casas.filter((f) => f.properties.comuna === c).length);

    const ctx = document.getElementById("summaryChart");
    if (ctx && typeof Chart !== "undefined") {
        if (SUMMARY_CHART) SUMMARY_CHART.destroy();
        SUMMARY_CHART = new Chart(ctx, {
            type: "bar",
            data: {
                labels: comunas,
                datasets: [
                    { label: "Deptos", data: deptoCounts, backgroundColor: "#16a34a" },
                    { label: "Casas", data: casaCounts, backgroundColor: "#a855f7" },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 11 } } } },
                scales: {
                    x: { ticks: { color: "#cbd5e1" }, grid: { color: "rgba(148,163,184,0.1)" } },
                    y: { ticks: { color: "#cbd5e1", stepSize: 5 }, grid: { color: "rgba(148,163,184,0.1)" } },
                },
            },
        });
    }

    // Top 15 ranking list
    const sorted = [...filtered].sort((a, b) => Number(b.properties.score) - Number(a.properties.score));
    const listEl = document.getElementById("topRankingList");
    listEl.innerHTML = sorted.slice(0, 15).map((f) => {
        const p = f.properties;
        const isCasa = p.tipo_propiedad === "casa";
        return `
            <div class="rank-card" onclick="window.focusProperty('${escapeHtml(p.id)}')">
                <div class="rank-top">
                    <span class="rank-badge ${isCasa ? "casa" : ""}">${isCasa ? "CASA" : "DEPTO"} &middot; ${Number(p.score).toFixed(1)}</span>
                    <span class="rank-price">${fmtCLP(p.costo_total_clp)}</span>
                </div>
                <div class="rank-addr">${escapeHtml(p.direccion || p.titulo)}</div>
                <div class="rank-meta">${escapeHtml(p.comuna)} &middot; Metro ${escapeHtml(p.estacion_cercana)} (${Math.round(p.dist_caminable_m || 0)} m) &middot; ${p.estado_gato}</div>
            </div>`;
    }).join("") || "<p style='color:#94a3b8;font-size:12px;'>Sin resultados con los filtros actuales.</p>";
}

window.focusProperty = function (id) {
    const feat = ALL_FEATURES.find((f) => f.properties.id === id);
    const marker = MARKER_BY_ID[id];
    if (!feat || !marker) return;
    const [lon, lat] = feat.geometry.coordinates;
    map.flyTo([lat, lon], 16, { duration: 0.6 });
    setTimeout(() => { marker.openPopup(); }, 620);
};

window.slidePopupPhoto = function (id, delta) {
    const g = GALLERIES_BY_ID[id];
    if (!g || !g.photos || g.photos.length === 0) return;
    const img = document.getElementById("pimg-" + id);
    const cnt = document.getElementById("pcnt-" + id);
    if (!img) return;
    const cur = parseInt(img.dataset.idx || "0", 10);
    const next = (cur + delta + g.photos.length) % g.photos.length;
    img.dataset.idx = String(next);
    img.style.display = "block";
    img.src = g.photos[next];
    if (cnt) cnt.innerHTML = `${next + 1} / ${g.photos.length} &middot; Ampliar`;
};

window.openLightbox = function (id, idx) {
    const g = GALLERIES_BY_ID[id];
    if (!g || !g.photos || g.photos.length === 0) return;
    LIGHTBOX_STATE = { id, idx: idx || 0 };
    renderLightbox();
    document.getElementById("lightboxModal").classList.add("open");
};

window.closeLightbox = function () {
    document.getElementById("lightboxModal").classList.remove("open");
};

window.stepLightbox = function (delta) {
    const g = GALLERIES_BY_ID[LIGHTBOX_STATE.id];
    if (!g || !g.photos || g.photos.length === 0) return;
    LIGHTBOX_STATE.idx = (LIGHTBOX_STATE.idx + delta + g.photos.length) % g.photos.length;
    renderLightbox();
};

function renderLightbox() {
    const g = GALLERIES_BY_ID[LIGHTBOX_STATE.id];
    if (!g) return;
    document.getElementById("lightboxTitle").textContent = g.titulo || "";
    document.getElementById("lightboxImg").src = g.photos[LIGHTBOX_STATE.idx];
    document.getElementById("lightboxCounter").textContent = `${LIGHTBOX_STATE.idx + 1} / ${g.photos.length}`;
    const showNav = g.photos.length > 1 ? "block" : "none";
    document.getElementById("lightboxPrev").style.display = showNav;
    document.getElementById("lightboxNext").style.display = showNav;
}

document.addEventListener("keydown", (ev) => {
    const modal = document.getElementById("lightboxModal");
    if (!modal || !modal.classList.contains("open")) return;
    if (ev.key === "Escape") window.closeLightbox();
    else if (ev.key === "ArrowLeft") window.stepLightbox(-1);
    else if (ev.key === "ArrowRight") window.stepLightbox(1);
});
