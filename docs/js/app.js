// Carte statistique de la France : une carte choroplèthe à l'IRIS et les corrélations entre indicateurs.
// Géométrie : data/iris.pmtiles (chaque polygone porte `idx`).
// Valeurs : data/indicators/<id>.bin, un float32 par IRIS dans l'ordre des `idx`, NaN = pas de donnée.

const BASEMAP = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json';
const FRANCE = [[-5.3, 41.2], [9.8, 51.3]];
const NODATA = '#c9ccd6';
const TOP = 6;
const DEFAULT = 'part_diplomes_sup';
// une teinte par thème, toujours du clair au foncé (rampes ColorBrewer à 5 classes)
const RAMPS = {
    population:    ['#f2f0f7', '#cbc9e2', '#9e9ac8', '#756bb1', '#54278f'],
    age:           ['#feedde', '#fdbe85', '#fd8d3c', '#e6550d', '#a63603'],
    menages:       ['#feebe2', '#fbb4b9', '#f768a1', '#c51b8a', '#7a0177'],
    emploi:        ['#eff3ff', '#bdd7e7', '#6baed6', '#3182bd', '#08519c'],
    diplomes:      ['#f0f9e8', '#bae4bc', '#7bccc4', '#43a2ca', '#0868ac'],
    deplacements:  ['#f6eff7', '#bdc9e1', '#67a9cf', '#1c9099', '#016c59'],
    logement:      ['#ffffd4', '#fed98e', '#fe9929', '#d95f0e', '#993404'],
    revenus:       ['#edf8e9', '#bae4b3', '#74c476', '#31a354', '#006d2c'],
    sante:         ['#fee5d9', '#fcae91', '#fb6a4a', '#de2d26', '#a50f15'],
    commerces:     ['#ffffcc', '#a1dab4', '#41b6c4', '#2c7fb8', '#253494'],
    sport_culture: ['#f1eef6', '#d7b5d8', '#df65b0', '#dd1c77', '#980043'],
};
const ramp = ind => RAMPS[ind.theme] || RAMPS.emploi;

const $ = id => document.getElementById(id);
const fetchJSON = async url => {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url} : ${r.status}`);
    return r.json();
};

let catalog, corr, byId, map;
const cache = new Map();           // id -> Float32Array
const state = { a: null, b: null, mode: 'rho_partial' };
const breaksOf = new Map();       // id -> seuils des classes
let hovered = null;                // idx de l'IRIS survolé
let plotBase = null;               // image du nuage sans le point survolé

const fmt = (v, ind) => Number.isFinite(v)
    ? v.toLocaleString('fr-FR', { minimumFractionDigits: ind.decimals, maximumFractionDigits: ind.decimals })
      + (ind.unit === '%' ? ' %' : ind.unit ? ' ' + ind.unit : '')
    : 'pas de donnée';
const num = (v, ind) => v.toLocaleString('fr-FR', { maximumFractionDigits: ind.decimals });
const rhoText = r => (r > 0 ? '+' : '−') + Math.abs(r).toFixed(2).replace('.', ',');

async function values(id) {
    if (!cache.has(id)) {
        const r = await fetch(`data/indicators/${id}.bin`);
        if (!r.ok) throw new Error(`${id} : ${r.status}`);
        cache.set(id, new Float32Array(await r.arrayBuffer()));
    }
    return cache.get(id);
}

// seuils des classes : quintiles des valeurs présentes, dédoublonnés (beaucoup d'équipements valent 0 presque partout)
function breaks(id) {
    if (!breaksOf.has(id)) {
        const s = cache.get(id).filter(Number.isFinite).sort();
        breaksOf.set(id, [...new Set([1, 2, 3, 4].map(k => s[Math.floor(s.length * k / 5)]))]);
    }
    return breaksOf.get(id);
}

// rang de couleur (0 à 4) d'une valeur : les classes sont étalées sur toute la rampe
function colorIndex(v, br) {
    let k = 0;
    while (k < br.length && v > br[k]) k++;
    return Math.round(k * 4 / br.length);
}

// corrélation de `id` avec tous les autres, hors indicateurs du même groupe, triée par force
function partners(id, mode) {
    const i = corr.ids.indexOf(id);
    if (i < 0) return [];
    const row = corr[mode][i].some(r => r != null && r !== 1) ? corr[mode][i] : corr.rho[i];
    return corr.ids
        .map((other, j) => ({ ind: byId[other], rho: row[j] }))
        .filter(p => p.ind && p.rho != null && p.ind.id !== id && p.ind.group !== byId[id].group)
        .sort((p, q) => Math.abs(q.rho) - Math.abs(p.rho))
        // un seul indicateur par groupe, sinon les variantes d'une même mesure (revenus) occupent toute la liste
        .filter((p, k, all) => all.findIndex(q => q.ind.group === p.ind.group) === k);
}

async function init() {
    try {
        [catalog, corr] = await Promise.all([fetchJSON('data/catalog.json'), fetchJSON('data/correlations.json')]);
    } catch (e) {
        console.error(e);
        $('legend').textContent = 'Données indisponibles. Rechargez la page.';
        return;
    }
    byId = Object.fromEntries(catalog.indicators.map(i => [i.id, i]));

    const select = $('a');
    for (const theme of catalog.themes) {
        const group = document.createElement('optgroup');
        group.label = theme.label;
        catalog.indicators.filter(i => i.theme === theme.id).forEach(i => group.append(new Option(i.label, i.id)));
        if (group.children.length) select.append(group);
    }

    const hash = new URLSearchParams(location.hash.slice(1));
    state.a = [hash.get('a'), DEFAULT, catalog.indicators[0].id].find(id => byId[id]);
    state.b = byId[hash.get('b')] ? hash.get('b') : null;
    if (hash.get('mode') === 'rho') state.mode = 'rho';

    select.addEventListener('change', () => { state.a = select.value; state.b = null; render(); });
    $('partial').addEventListener('change', e => { state.mode = e.target.checked ? 'rho_partial' : 'rho'; render(); });
    $('toggle-panel').addEventListener('click', e => {
        const open = $('panel').hidden;
        $('panel').hidden = !open;
        e.currentTarget.setAttribute('aria-expanded', open);
        map.resize();
    });
    $('swap').addEventListener('click', () => { [state.a, state.b] = [state.b, state.a]; render(); });

    maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile);
    map = new maplibregl.Map({
        container: 'map', style: BASEMAP, bounds: FRANCE, fitBoundsOptions: { padding: 20 },
        attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.on('load', () => {
        const labels = map.getStyle().layers.find(l => l.type === 'symbol')?.id;   // les noms de villes restent au-dessus
        const hover = ['boolean', ['feature-state', 'hover'], false];
        map.addSource('iris', {
            type: 'vector', promoteId: 'idx',
            url: 'pmtiles://' + new URL('data/iris.pmtiles', location.href).href,
            attribution: 'IRIS © IGN, INSEE',
        });
        map.addLayer({
            id: 'iris-fill', type: 'fill', source: 'iris', 'source-layer': 'iris',
            paint: {
                'fill-color': NODATA,
                'fill-opacity': ['interpolate', ['linear'], ['zoom'], 8, 0.92, 12, 0.6],
            },
        }, labels);
        map.addLayer({
            id: 'iris-line', type: 'line', source: 'iris', 'source-layer': 'iris',
            paint: {
                'line-color': ['case', hover, '#1A1F36', '#ffffff'],
                'line-width': ['interpolate', ['linear'], ['zoom'], 8, ['case', hover, 2, 0], 12, ['case', hover, 2.5, 0.5]],
            },
        }, labels);
        map.on('mousemove', 'iris-fill', e => hover_(e.features[0], e.originalEvent));
        map.on('mouseleave', 'iris-fill', () => hover_(null));
        render();
    });
}

function setHover(idx, on) {
    map.setFeatureState({ source: 'iris', sourceLayer: 'iris', id: idx }, { hover: on });
}

function hover_(feature, ev) {
    const idx = feature ? feature.id : null;
    if (idx !== hovered) {
        if (hovered != null) setHover(hovered, false);
        if (idx != null) setHover(idx, true);
        hovered = idx;
        markPoint();
    }
    const tip = $('tooltip');
    if (idx == null) return tip.classList.remove('visible');
    const p = feature.properties;
    const line = id => cache.has(id) ? `<span>${byId[id].label} : <b>${fmt(cache.get(id)[idx], byId[id])}</b></span>` : '';
    tip.innerHTML = `<b>${p.nom_iris === p.nom_commune ? p.nom_commune : `${p.nom_iris}, ${p.nom_commune}`}</b>
        ${line(state.a)}${state.b ? line(state.b) : ''}`;
    tip.classList.add('visible');
    const r = tip.getBoundingClientRect();
    tip.style.left = Math.min(ev.clientX + 14, innerWidth - r.width - 8) + 'px';
    tip.style.top = Math.min(ev.clientY + 14, innerHeight - r.height - 8) + 'px';
}

async function render() {
    const a = byId[state.a];
    $('a').value = state.a;
    $('partial').checked = state.mode === 'rho_partial';
    history.replaceState(null, '', '#' + new URLSearchParams(
        { a: state.a, ...(state.b && { b: state.b }), ...(state.mode === 'rho' && { mode: 'rho' }) }));

    renderPairs();
    let va;
    try {
        va = await values(state.a);
        if (state.b) await values(state.b);
    } catch (e) {
        console.error(e);
        $('legend').textContent = 'Indicateur indisponible. Rechargez la page.';
        return;
    }
    if (a.id !== state.a) return;   // l'utilisateur a changé d'indicateur pendant le chargement

    const br = breaks(a.id);
    for (let i = 0; i < va.length; i++) {
        map.setFeatureState({ source: 'iris', sourceLayer: 'iris', id: i },
            { c: Number.isNaN(va[i]) ? -1 : colorIndex(va[i], br) });
    }
    map.setPaintProperty('iris-fill', 'fill-color',
        ['match', ['coalesce', ['feature-state', 'c'], -1], ...ramp(a).flatMap((c, i) => [i, c]), NODATA]);
    renderLegend(a, br);
    $('note').textContent = a.source + (a.note ? `. ${a.note}` : '');
    renderPlot();
}

function renderLegend(a, br) {
    const n = br.length + 1;
    const swatches = Array.from({ length: n }, (_, k) => `<i style="background:${ramp(a)[Math.round(k * 4 / br.length)]}"></i>`).join('');
    $('legend').innerHTML = `
        <div class="scale">
            <div class="ramp">${swatches}</div>
            ${br.length === 1 && br[0] === 0
                ? '<div class="ticks" style="--n:1e9"><span>aucun</span><span>au moins un</span></div>'   // équipement rare : deux classes nommées
                : `<div class="ticks" style="--n:${n}">${br.map(b => `<span>${num(b, a)}</span>`).join('')}</div>`}
        </div>
        <span>${a.unit}</span>
        ${a.coverage < 0.98 ? '<span class="nodata"><i></i>sans donnée</span>' : ''}`;
}

function renderPairs() {
    const list = $('pairs');
    list.innerHTML = '';
    partners(state.a, state.mode).slice(0, TOP).forEach(({ ind, rho }) => {
        const li = document.createElement('li');
        li.innerHTML = `<button aria-pressed="${ind.id === state.b}">
            <span class="name">${ind.label}</span>
            <span class="bar-rho ${rho < 0 ? 'neg' : ''}"><i style="width:${Math.abs(rho) * 100}%"></i></span>
            <span class="rho">${rhoText(rho)}</span></button>`;
        li.firstChild.addEventListener('click', () => { state.b = ind.id; render(); });
        list.append(li);
    });
    if (!list.children.length) list.innerHTML = '<li class="note">Trop peu d\'IRIS en commun</li>';
}

// bornes d'un axe : du 1er au 99e centile, pour que quelques valeurs extrêmes n'écrasent pas le nuage
function extent(v) {
    const s = Float32Array.from(v).filter(Number.isFinite).sort();
    return [s[Math.floor(s.length * 0.01)], s[Math.floor(s.length * 0.99)]];
}

const PLOT = { l: 74, r: 14, t: 14, b: 62 };
function scale(v, [lo, hi], size, pad0, pad1, flip) {
    const t = (v - lo) / (hi - lo || 1);
    return pad0 + (flip ? 1 - t : t) * (size - pad0 - pad1);
}

function renderPlot() {
    const section = $('plot');
    section.hidden = !state.b;
    plotBase = null;
    if (!state.b) return;
    const a = byId[state.a], b = byId[state.b];
    const x = cache.get(a.id), y = cache.get(b.id);
    const cv = $('scatter'), ctx = cv.getContext('2d');
    const ex = extent(x), ey = extent(y);
    cv._geom = { x, y, ex, ey };

    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = ramp(a)[4] + '26';   // teinte du thème, très transparente
    for (let i = 0; i < x.length; i++) {
        if (!(x[i] >= ex[0] && x[i] <= ex[1] && y[i] >= ey[0] && y[i] <= ey[1])) continue;
        ctx.fillRect(scale(x[i], ex, cv.width, PLOT.l, PLOT.r) - 1.5, scale(y[i], ey, cv.height, PLOT.t, PLOT.b, true) - 1.5, 3, 3);
    }
    ctx.fillStyle = '#5E6478';
    ctx.font = '22px Hanken, system-ui, sans-serif';
    ctx.textBaseline = 'top';
    ctx.textAlign = 'left';  ctx.fillText(num(ex[0], a), PLOT.l, cv.height - PLOT.b + 8);
    ctx.textAlign = 'right'; ctx.fillText(num(ex[1], a), cv.width - PLOT.r, cv.height - PLOT.b + 8);
    ctx.textBaseline = 'middle';
    ctx.fillText(num(ey[0], b), PLOT.l - 8, cv.height - PLOT.b - 10);
    ctx.fillText(num(ey[1], b), PLOT.l - 8, PLOT.t + 10);
    ctx.fillStyle = '#1A1F36';
    ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
    ctx.fillText(short(a.label) + ' →', (PLOT.l + cv.width - PLOT.r) / 2, cv.height - 4);
    ctx.save();
    ctx.translate(22, (PLOT.t + cv.height - PLOT.b) / 2); ctx.rotate(-Math.PI / 2);
    ctx.textBaseline = 'middle';
    ctx.fillText(short(b.label) + ' →', 0, 0);
    ctx.restore();
    plotBase = ctx.getImageData(0, 0, cv.width, cv.height);

    const i = corr.ids.indexOf(a.id), j = corr.ids.indexOf(b.id);
    const raw = corr.rho[i]?.[j], partial = corr.rho_partial[i]?.[j];
    $('plot-caption').textContent = `ρ ${rhoText(raw)}` + (partial != null ? ` (${rhoText(partial)} à densité égale)` : '')
        + `, ${corr.n[i][j].toLocaleString('fr-FR')} IRIS`;
    markPoint();
}
const short = label => label.length > 34 ? label.slice(0, 33) + '…' : label;

// repère dans le nuage l'IRIS survolé sur la carte
function markPoint() {
    if (!plotBase) return;
    const cv = $('scatter'), ctx = cv.getContext('2d'), { x, y, ex, ey } = cv._geom;
    ctx.putImageData(plotBase, 0, 0);
    if (hovered == null || !Number.isFinite(x[hovered]) || !Number.isFinite(y[hovered])) return;
    const clamp = (v, [lo, hi]) => Math.min(hi, Math.max(lo, v));
    ctx.beginPath();
    ctx.arc(scale(clamp(x[hovered], ex), ex, cv.width, PLOT.l, PLOT.r), scale(clamp(y[hovered], ey), ey, cv.height, PLOT.t, PLOT.b, true), 9, 0, 2 * Math.PI);
    ctx.fillStyle = '#E0457B'; ctx.fill();
    ctx.lineWidth = 3; ctx.strokeStyle = '#fff'; ctx.stroke();
}

if (new URLSearchParams(location.search).has('selftest')) {
    console.assert(colorIndex(0, [0]) === 0 && colorIndex(2, [0]) === 4, 'colorIndex : aucun / au moins un');
    console.assert(colorIndex(1, [1, 2, 3, 4]) === 0 && colorIndex(2.5, [1, 2, 3, 4]) === 2 && colorIndex(9, [1, 2, 3, 4]) === 4, 'colorIndex 5 classes');
    console.assert(scale(5, [0, 10], 100, 10, 10) === 50 && scale(0, [0, 10], 100, 10, 10, true) === 90, 'scale');
    console.assert(rhoText(-0.456) === '−0,46', 'rhoText');
    console.log('selftest terminé');
}

init();
