/** Balans Energie – standalone Home Assistant card. */
const tag = "balans-energie-card";
const defaults = { mode: "standard", show_summary: true, show_market: true, show_results: true, show_battery: true, show_periods: true, show_quality: true, show_earnings: true, show_audit: true };
const quarter = 900000;
const clock = new Intl.DateTimeFormat("nl-NL", {
  timeZone: "Europe/Amsterdam", hour: "2-digit", minute: "2-digit",
});
const period = t => clock.format(t) + " – " + clock.format(t + quarter);
const numeric = value => value != null && value !== "" && Number.isFinite(+value) ? +value : null;

function sources(hass) {
  const groups = new Map();
  for (const entity of Object.values(hass?.states || {})) {
    const { balans_entry: id, balans_key: key } = entity.attributes;
    if (!id || !key) continue;
    if (!groups.has(id)) groups.set(id, new Map());
    groups.get(id).set(key, entity);
  }
  return groups;
}

function sourceName(id, groups) {
  return groups.size > 1 ? "Dashboard " + ([...groups.keys()].indexOf(id) + 1) : "Live · onbalans";
}

function imbalanceView(data, chart, label, now) {
  const selected = data.get("selected_import");
  const estimate = selected?.attributes.source === "Tenergy";
  const current = estimate ? selected : data.get("onbalans_import"), last = data.get("last_import");
  const start = Date.parse(current?.attributes.period_start);
  const recent = Date.parse(last?.attributes.period_start);
  const value = start <= now && now < start + quarter ? numeric(current.state) : null;
  const previous = numeric(last?.state), age = numeric(data.get("price_age")?.state);
  const raw = v => v === null ? "—" : v.toFixed(5).replace(".",",");
  const status = [];
  if (data.get("connection")?.state === "off") status.push("Verbinding verbroken");
  else if (value === null) status.push("Geen waarde voor dit kwartier");
  else if (estimate) status.push("Tenergy · indicatief");
  else {
    status.push("Balans");
    if (current.attributes.provisional === true) status.push("Voorlopig");
    if (current.attributes.fresh === false) status.push("Niet recent");
  }
  const end = Math.floor(now/quarter)*quarter + quarter;
  const from = end - 96*quarter;
  const feed = data.get("indicative_export");
  const exportValue = Date.parse(feed?.attributes.period_start) === end-quarter ? numeric(feed.state) : null;
  const history = data.get("import_source")?.attributes.history ?? data.get("price_count")?.attributes.history ?? [];
  const rows = history.map(p=>({t:Date.parse(p.start),v:numeric(p.value),market:p.source==="Tenergy"}))
    .filter(p=>p.t>=from && p.t<end && p.v!==null);
  const scale = rows.map(p=>p.v);
  const max = Math.max(0,...scale), min = Math.min(0,...scale);
  const y = v => 124-112*(v-min)/(max-min||1);
  const bars = rows.map(({t,v,market})=>
    `<rect x="${(t-from)/quarter*10+1}" width="8" y="${Math.min(y(v),y(0))}"
      height="${Math.max(1,Math.abs(y(v)-y(0)))}" fill="var(--${market?"market":"accent"})">
      <title>${period(t)} · ${market?"Tenergy (indicatief)":"Balans"} · ${raw(v)}</title></rect>`).join("");
  const plot = !chart ? "" : `<div class="detail">Afgelopen 24 uur · ${rows.length} van 96 kwartieren</div>
    <small class="legend">Balans</small>
    ${rows.some(p=>p.market)?'<small class="legend market">Tenergy · indicatief</small>':""}
    <svg viewBox="0 0 960 136" preserveAspectRatio="none" role="img" aria-label="Onbalans van de afgelopen 24 uur">
    <path d="M0 ${y(0)}H960" stroke="currentColor" opacity=".4"/>${bars}</svg>
    <div class="axis">${[0,6,12,18,24].map(h=>`<span>${clock.format(from+h*3600000)}</span>`).join("")}</div>`;
  return `<header><span class="title">Balans Energie</span><small class="badge">${label}</small></header>
    <div class="prices"><div><small>Afname nu · ${period(end-quarter)}</small><strong>${raw(value)}</strong>
    <small>${status.join(" · ")}</small></div>
    <div><small>Laatste Balans-waarde</small><strong>${raw(previous)}</strong>
    <small>${Number.isFinite(recent)?period(recent):""}${age===null?"":" · "+age+" min oud"}</small></div></div>
    ${feed ? `<div class="detail">Teruglevering nu <b>${exportValue===null?"—":raw(exportValue)+" €/kWh"}</b></div>
    <small>Tenergy · indicatief</small>` : ""}
    ${plot}<p><small>Afname · ruwe Balans-waarde of Tenergy-indicatie · Geen contracttarief</small></p>`;
}

function marketView(data) {
  const signal = data.get("market_mode");
  if (!signal) return "";
  const attrs = signal.attributes;
  const start = Date.parse(attrs.period_start);
  const now = Date.now();
  const live = start <= now && now < start + quarter && signal.state !== "unavailable";
  const flag = key => live && attrs[key] === true ? "ja" : live && attrs[key] === false ? "nee" : "—";
  const price = key => {
    const row = data.get(key);
    const value = numeric(row?.state);
    if (!live || value === null || row.attributes.period_start !== attrs.period_start) return "—";
    return value.toFixed(5).replace(".", ",") + " · Tenergy";
  };
  return `<section class="summary signals"><h3>Markt · indicatief in €/kWh</h3>
    <div class="summary-grid">${["import","export"].map(d =>
      `<div>${d === "import" ? "Afname" : "Teruglevering"}<b>${price("market_"+d)}</b>
       aFRR ${flag("afrr_"+d)} · plan ${flag("dynamic_"+d)}</div>`).join("")}
       <div>— = onbekend · geen afrekening</div></div></section>`;
}

function periodView(periods, key, config, money, en) {
  if (!periods?.[key] || !(config.show_periods || config.show_quality)) return "";
  const t = (nl,english) => en ? english : nl;
  const item = periods[key];
  const options = [["day",t("Dag","Day")],["month",t("Maand","Month")],["year",t("Jaar","Year")]];
  const title = t("Batterijwinst","Battery earnings");
  const format = s => /^\d{4}-\d{2}-\d{2}$/.test(s) ?
    new Intl.DateTimeFormat(en?"en-GB":"nl-NL",{day:"numeric",month:"short",year:"numeric",
      timeZone:"Europe/Amsterdam"}).format(new Date(s+"T12:00Z")) : "—";
  const n = v => Number.isSafeInteger(v) && v>=0 ? v : 0;
  const partial = n(item.days) < n(item.expected);
  const c = item.counts || {};
  const kinds = [
    ["final",t("Definitief · Balans","Final · Balans"),"var(--accent)"],
    ["settlement",t("Vastgesteld · TenneT","Settled · TenneT"),"var(--spot)"],
    ["provisional",t("Voorlopig","Provisional"),"var(--market)"],
    ["missing",t("Ontbrekend","Missing"),"var(--error-color,#d04747)"],
    ["unused",t("Geen prijs nodig","No price needed"),"var(--muted)"]
  ].filter(([k])=>k!=="unused" || n(c[k]));
  const total = kinds.reduce((a,[k])=>a+n(c[k]),0);
  return `<div class="periods">
    <div class="ranges" role="group" aria-label="${title}">
      ${options.map(([k,label])=>`<button type="button" data-range="${k}" aria-pressed="${key===k}">
        ${label}${config.show_periods?`<b>${money(periods[k]?.result)}</b>`:""}</button>`).join("")}
    </div>
    ${config.show_periods?`<small>${partial?t("Deeltotaal · ","Partial · "):""}${format(item.first)}${item.last!==item.first?" – "+format(item.last):""} · ${n(item.days)}/${n(item.expected)} ${t("dagen","days")}</small>
      <div class="breakdown"><span>${t("Handel","Trading")} <b>${money(item.trading)}</b></span>
      <span>${t("Besparing","Savings")} <b>${money(item.savings)}</b></span></div>
      ${item.reference?`<small>${t("Bevat voorbeeldtarieven","Includes example tariffs")}</small>`:""}`:""}
    ${config.show_quality && total?`<div class="quality">
      <b>${t("Prijsstatus","Price status")} · ${total} ${t("kwartieren","quarters")}</b>
      <div class="segments" aria-hidden="true">${kinds.map(([k,,color])=>`<i style="flex:${n(c[k])};background:${color}"></i>`).join("")}</div>
      ${kinds.map(([k,name,color])=>`<div class="kind"><i style="background:${color}"></i>${name}<b>${n(c[k])}</b></div>`).join("")}
      <small>${t("TenneT bevestigt de marktprijs. De batterijwinst blijft een schatting.","TenneT confirms market prices. Earnings remain estimates.")}</small>
    </div>`:""}
  </div>`;
}

function earningsView(a, money, label, en) {
  const rows = Array.isArray(a.trend) ? a.trend.slice(-31).filter(r=>Array.isArray(r) &&
    /^\d{4}-\d{2}-\d{2}$/.test(r[0]) && numeric(r[1])!==null && numeric(r[2])!==null) : [];
  if (!rows.length) return "";
  const t = (nl,english)=>en?english:nl;
  const graph = (field,name) => {
    const values = rows.map(r=>+r[field]);
    const lo = Math.min(0,...values), hi = Math.max(0,...values);
    const y = v => 8+72*(hi-v)/(hi-lo || 1);
    const width = 300/rows.length;
    const x = i => (i+.5)*width;
    const base = y(0);
    return `<div class="detail">${name}<b>${money(values.at(-1))}</b></div>
      <svg viewBox="0 0 300 94" role="img" aria-label="${name}">
      <path d="M0 ${base}H300" stroke="currentColor" opacity=".35"/>
      ${rows.map(([date,,,pending],i)=>{
        const value = values[i], top = y(value), color = pending?"var(--market)":"var(--accent)";
        const w = Math.min(width*.64,32);
        const line = i && Date.parse(date)-Date.parse(rows[i-1][0])===86400000 ?
          `<line x1="${x(i-1)}" y1="${y(values[i-1])}" x2="${x(i)}" y2="${top}" stroke="${color}" stroke-width="2"/>`:"";
        return `<g fill="${color}"><title>${label(date)} · ${money(value)}</title>${field===1?
          `<rect x="${x(i)-w/2}" y="${Math.min(base,top)}" width="${w}" height="${Math.max(1,Math.abs(top-base))}" rx="2"/>`:
          line+`<circle cx="${x(i)}" cy="${top}" r="3.3"/>`}</g>`;
      }).join("")}</svg>
      <small class="scale"><span>${label(rows[0][0])}</span><span>${label(rows.at(-1)[0])}</span></small>`;
  };
  return `<div class="earnings">${graph(1,t("Per dag","Daily"))}${graph(2,t("Sinds contractstart","Since contract start"))}
    <small><i></i>${t("Vastgestelde prijzen","Settled prices")} · <i></i>${t("Voorlopige prijzen","Provisional prices")}</small></div>`;
}

function auditView(a,money,label) {
  if (!Array.isArray(a.checks) || !a.checks.length) return "";
  return `<details class="audit"><summary>Controle met Balans · ${a.checks.length} dagen</summary>
    <small>Netkosten = afname min teruglevering. Balans vergelijkt het hele contract met vast. De lokale winst betreft alleen de batterij.</small>
    ${a.checks.slice(-7).reverse().map(v=>`<div class="auditday"><b>${label(v.date)}</b>
    <div>Netkosten lokaal / Balans <b>${money(v.grid_cost)} / ${money(v.provider_net)}</b></div>
    <div>Laadkosten / vrijgevallen kosten <b>${money(v.spent)} / ${money(v.released)}</b></div>
    <div>Handel / besparing <b>${money(v.trading)} / ${money(v.savings)}</b></div>
    <div>Batterijresultaat <b>${money(v.result)}</b></div>
    <div>Balans t.o.v. vast <b>${money(v.provider_fixed)}</b></div></div>`).join("")}</details>`;
}

function batteryView(data, config, range, en) {
  const item = data.get("battery_result");
  if (!item) return "";
  const a = item.attributes;
  const stamp = Date.parse(a.through);
  const priceGap = numeric(a.missing_quarters) > 0;
  const meterGap = a.measurement_gap;
  const waiting = priceGap || meterGap;
  const last = waiting ? numeric(a.result) : numeric(item.state);
  const updated = priceGap ? numeric(a.meter_end)*1000 : stamp;
  let gapNote = "";
  if (meterGap) {
    const quarter = Date.parse(meterGap.quarter);
    const dateTime = new Intl.DateTimeFormat(en ? "en-GB" : "nl-NL", {
      timeZone: "Europe/Amsterdam", day: "numeric", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit"
    });
    const meters = (Array.isArray(meterGap.meters) ? meterGap.meters : [])
      .filter(id => typeof id === "string" && /^[a-z0-9_]+\.[a-z0-9_]+$/.test(id));
    const interval = Number.isFinite(quarter) ? dateTime.format(quarter) : "—";
    const source = meters.join(", ") || (en ? "meter unknown" : "meter onbekend");
    gapNote = en ? `<small>Measurement gap from ${interval} · ${source}</small>` :
      `<small>Meetgat vanaf ${interval} · ${source}</small>`;
  }
  if (item.state === "unavailable" || last === null || !Number.isFinite(stamp) ||
      (!meterGap && Date.now()-updated > 35*60000))
    return `<section class="summary battery"><h3>Batterijresultaat</h3>${gapNote}Geen actuele berekening</section>`;
  const cash = new Intl.NumberFormat(en?"en-GB":"nl-NL",{style:"currency",currency:"EUR"});
  const money = n => numeric(n) === null ? "—" : cash.format(Math.abs(+n)<0.005 ? 0 : +n);
  const number = (v,places=1) => numeric(v) === null ? "—" : (+v).toFixed(places).replace(".",",");
  const percent = v => numeric(v) === null ? "—" : number(v*100)+"%";
  const label = v => typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) ?
    new Intl.DateTimeFormat("nl-NL",{day:"numeric",month:"short",timeZone:"Europe/Amsterdam"}).format(new Date(v+"T12:00Z")) : "—";
  const days = Array.isArray(a.history) ? a.history.slice(-7) : [];
  return `<section class="summary battery">
    <h3>Batterijresultaat · indicatief</h3>
    ${a.price_sources?.Tenergy ? "<small>Inclusief voorlopige onbalansprijzen van Tenergy</small>" : ""}
    ${gapNote}
    ${Number.isFinite(Date.parse(a.resumed_at)) ? `<small>Hervat op ${new Intl.DateTimeFormat("nl-NL", {
      timeZone: "Europe/Amsterdam", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    }).format(new Date(a.resumed_at))} · openingskosten geschat</small>` : ""}
    ${priceGap ? `<small>Actueel resultaat onbekend · voor ${number(a.missing_quarters,0)} kwartieren ontbreken prijzen</small>` : ""}
    <div class="detail"><span>${waiting ? "Laatst betrouwbaar · " : ""}${label(a.date)}${a.complete ? "" : " tot "+clock.format(stamp)}</span>
      <strong>${money(last)}</strong></div>
    ${a.contract_start ? `<small>Contractstart · ${label(a.contract_start)} ${/^\d{4}-/.test(a.contract_start)?a.contract_start.slice(0,4):""}</small>` : ""}
    ${periodView(a.periods,range,config,money,en)}
    ${config.show_earnings ? earningsView(a,money,label,en):""}
    ${config.show_audit ? auditView(a,money,label):""}
    <div class="summary-grid">
      ${a.periods && config.show_periods ? "" : `<div>Handel<b>${money(a.trading)}</b></div>
      <div>Besparing<b>${money(a.savings)}</b></div>`}
      <div>Voorraad (DC)<b>${number(a.stock)} kWh</b></div>
      <div>Voorraadkosten<b>${money(a.cost)}</b></div>
      <div>Laadrendement<b>${percent(a.eta_in)}</b></div>
      <div>Ontlaadrendement<b>${percent(a.eta_out)}</b></div>
      <div>Cyclus incl. opslag · ${percent(a.cycle)}</div>
    </div>
    <div class="battery-days">${days.map(d=>`<div><small>${label(d.date)}</small><b>${money(d.result)}</b></div>`).join("")}</div>

    <small>Meetdekking ${percent(a.coverage)}</small>
    <small>Gemeten lading · ${number(a.observed_soc,0)}% · voorraad geschat</small>
    ${a.reference ? "<small>Rekenvoorbeeld met historische tariefcomponenten</small>" : ""}
    <small>Mijnbatterij · ${a.mijnbatterij === "offline" ? "lokale proef, geen verzending" :
      a.mijnbatterij === "sync" ? "synchronisatie" : "uit, geen verzending"}</small>
    ${a.mijnbatterij === "sync" ? `<small>${a.last_error ? "Controleer de synchronisatiefout in de sensor" :
      a.last_upload ? "Laatst verzonden " + new Date(a.last_upload).toLocaleString("nl-NL") :
      "Nog niets verzonden"}</small>` : ""}
  </section>`;
}

function resultView(data) {
  const month = data.get("provider_month");
  if (!month) return "";
  const money = new Intl.NumberFormat("nl-NL",{style:"currency",currency:"EUR"});
  const line = (key,label) => {
    const item = data.get("provider_"+key);
    const value = numeric(item?.state);
    const date = item?.attributes.period;
    const period = /^\d{4}(-\d{2}){0,2}$/.test(date) ? date : "—";
    return `<div>${label} · ${period}<b>${value === null ? "—" : money.format(value)}</b></div>`;
  };
  const count = numeric(month.attributes.completed_rows);
  const audit = data.get("provider_day")?.attributes;
  const compared = numeric(audit?.tennet_compared), matched = numeric(audit?.tennet_matched);
  const check = compared > 0 && matched !== null ?
    `<div>Laatste dag · ${matched}/${compared} onbalansprijzen gelijk aan TenneT</div>` : "";
  return `<section class="summary results"><h3>Balans · voordeel t.o.v. vast</h3>
    <div class="summary-grid">${line("day","Laatste dag")}${line("month","Maand")}
    ${line("year","Jaar")}<div>${count ?? "—"} verwerkte dagen deze maand · incl. btw en leveringskosten</div>${check}</div></section>`;
}

function summaryView(data) {
  const value = key => numeric(data.get(key + "_24h")?.state);
  const number = new Intl.NumberFormat("nl-NL", {minimumFractionDigits:2, maximumFractionDigits:5});
  const item = (label, key, energyKey) => {
    const price = value(key);
    const energy = energyKey ? value(energyKey) : null;
    return `<div><small>${label}</small>
      <b>${price === null ? "—" : "€ " + number.format(price) + "/kWh"}</b>
      ${energyKey ? "<small>" + (energy === null ? "—" : number.format(energy) + " kWh") + "</small>" : ""}
    </div>`;
  };
  return `<section class="summary"><h3>Prijzen afgelopen 24 uur</h3>
    <div class="summary-grid">
      ${item("Gemiddelde inkoopprijs","average_import","import_energy")}
      ${item("Gemiddelde exportprijs","average_export","export_energy")}
      ${item("Laagste inkoopprijs","lowest_import")}
      ${item("Hoogste exportprijs","highest_export")}
      ${item("Inkoopprijs verkochte stroom","matched_price","matched_energy")}
    </div></section>`;
}

const css = `
:host{display:block;--muted:var(--secondary-text-color,#777);--soft:color-mix(in srgb,currentColor 6%,transparent);
 --accent:var(--primary-color,#0789aa);--market:#cb7919}
ha-card{display:block;padding:18px;color:var(--primary-text-color);font-variant-numeric:tabular-nums;container-type:inline-size}
header,.prices,.detail{display:flex;align-items:center;gap:8px}
header,.detail{justify-content:space-between}
header{margin-bottom:16px;font-weight:600;font-size:17px}
.title{display:flex;gap:6px;align-items:center}
ha-icon{color:var(--accent)}
small,.muted,.axis{font-size:12px;color:var(--muted);font-weight:400}
.badge{background:var(--soft);border-radius:8px;padding:4px 8px}
.prices>div{flex:1;min-width:0}
.prices>div+div{border-left:1px solid var(--divider-color,#8884);padding-left:14px}
strong{font-size:clamp(18px,7cqw,30px);display:block;line-height:1.55;letter-spacing:-.03em}
.detail{margin:16px 0 6px;font-size:13px;min-height:20px}
.detail{flex-wrap:wrap}
.legend{display:inline-flex;align-items:center;gap:5px;margin-right:10px}
.legend::before{content:"";width:9px;height:9px;border-radius:2px;background:var(--accent)}
.legend.market::before{background:var(--market)}
.summary{margin-top:16px;border-top:1px solid var(--divider-color,#8884)}
.ranges{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;margin:12px 0 6px}
.ranges button{cursor:pointer;background:var(--soft);border:1px solid transparent;color:inherit;font:inherit;font-size:13px;border-radius:10px;padding:9px 2px;overflow-wrap:anywhere}
.ranges button[aria-pressed=true]{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent)}
.ranges b{display:block;font-size:clamp(13px,4cqw,18px);margin-top:4px}
.breakdown{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px;margin:10px 0;font-size:13px}
.periods,.earnings,.audit{margin-bottom:16px}
.earnings svg{display:block;width:100%;max-height:140px}
.earnings .scale,.auditday div{display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px}
.earnings .scale{margin-bottom:10px}
.earnings i{display:inline-block;background:var(--accent);height:9px;width:9px;border-radius:50%;margin-right:4px}
.earnings i+i{background:var(--market)}
.audit{background:var(--soft);border-radius:10px;padding:12px;font-size:13px}
.audit summary{cursor:pointer;font-weight:600}
.auditday,.audit small{display:block;margin-top:10px;line-height:1.55}
.quality{padding:12px;background:var(--soft);border-radius:10px;font-size:13px}
.segments{display:flex;height:8px;overflow:hidden;border-radius:4px;margin:10px 0}
.kind{display:flex;align-items:center;gap:8px;margin:5px 0}
.kind i{height:9px;width:9px;border-radius:50%}
.kind b{margin-left:auto}
.battery .detail{margin:0 0 12px}
.battery strong{color:var(--accent);font-size:23px}
.battery>small{display:block;line-height:1.55}
.battery-days{display:grid;grid-template-columns:repeat(auto-fit,minmax(78px,1fr));gap:8px;margin:12px 0}
.battery-days div{padding:7px;background:var(--soft);border-radius:8px}
.battery-days b{display:block;margin-top:3px;font-size:13px;overflow-wrap:anywhere}
.summary h3{font-size:14px;margin:14px 0}
.summary-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.summary-grid b{display:block;font-size:16px;margin:3px 0;overflow-wrap:anywhere}
.summary-grid>div:last-child{grid-column:1/-1}
@container(max-width:290px){.summary-grid{grid-template-columns:1fr}}
svg{display:block;width:100%;height:136px}
.axis{display:flex;justify-content:space-between;margin-top:6px;gap:4px;flex-wrap:wrap}
p{margin:14px 0 0;color:var(--muted)}
`;

class BalansCard extends HTMLElement {
  static getConfigElement() { return document.createElement(tag + "-editor"); }
  static getStubConfig() { return { ...defaults }; }
  constructor() {
    super();
    this.attachShadow({mode:"open"});
  }
  setConfig(config) {
    this.range = "day";
    this.selected = null;
    this.config = {...defaults, ...config};
    this.render();
  }
  set hass(hass) {
    const groups = sources(hass);
    if (!groups.has(this.selected)) this.selected = null;
    const en = hass?.language?.startsWith("en") || false;
    const languageChanged = en !== this.en;
    this.en = en;
    const changed = languageChanged || [...groups.keys()].join(",") !== [...(this.groups?.keys() || [])].join(",");
    this.groups = groups;
    const next = groups.get(this.sourceId) || new Map();
    if (!changed && this.data && next.size === this.data.size &&
        [...next].every(([key,v]) => this.data.get(key) === v)) {
      return;
    }
    this.data = next;
    this.render();
  }
  get sourceId() { return this.config?.entry || this.selected || this.groups.keys().next().value; }
  get chart() { return this.config?.show_chart ?? this.config?.mode !== "compact"; }
  getCardSize() { return 3 + (this.chart ? 6 : 0) + (this.config?.show_summary ? 5 : 0); }
  getGridOptions() { return {columns:12, min_columns:6, rows:"auto"}; }
  render() {
    if (!this.config || !this.groups) return;
    const id = this.sourceId;
    const data = this.groups.get(id);
    const root = this.shadowRoot;
    const content = html => {
      const openAudit = root.querySelector(".audit")?.open;
      root.innerHTML = '<style>' + css + '</style><ha-card>' + html + '</ha-card>';
      if (openAudit && root.querySelector(".audit")) root.querySelector(".audit").open=true;
      root.querySelectorAll("button[data-range]").forEach(button => {
        button.onclick = () => {
          this.range = button.dataset.range;
          this.render();
          root.querySelector('button[aria-pressed="true"]')?.focus({preventScroll:true});
        };
      });
      if (this.groups.size < 2 || this.config.entry) return;
      const picker = document.createElement("select");
      picker.setAttribute("aria-label","Prijsbron");
      picker.style.cssText = "font:inherit;color:inherit;background:var(--card-background-color);border:1px solid var(--divider-color,#8884);border-radius:8px;padding:6px;margin-bottom:12px;max-width:100%";
      for (const key of this.groups.keys()) picker.add(new Option(sourceName(key,this.groups),key));
      picker.value = id;
      picker.onchange = () => { this.selected = picker.value; this.data = null; this.render(); };
      root.querySelector("ha-card").prepend(picker);
    };
    if (!data) return content("Balans Energie · Geen prijsbron beschikbaar");
    content(imbalanceView(data,this.chart,sourceName(id,this.groups),Date.now()) +
      (this.config.show_battery ? batteryView(data,this.config,this.range,this.en) : "") +
      (this.config.show_market ? marketView(data) : "") +
      (this.config.show_results ? resultView(data) : "") +
      (this.config.show_summary ? summaryView(data) : ""));
  }
}

class BalansEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.addEventListener("change", ({target}) => {
      const key = target.name;
      const config = {...this.config};
      if (target.type === "checkbox") config[key] = target.checked;
      else if (!target.value) delete config[key];
      else config[key] = target.value;
      this.setConfig(config);
      this.dispatchEvent(new CustomEvent("config-changed", {
        detail:{config}, bubbles:true, composed:true,
      }));
    });
  }
  set hass(hass) {
    const groups = sources(hass);
    this.groups = groups;
    const ids = [...groups.keys()];
    if (JSON.stringify(ids) === JSON.stringify(this.ids)) return;
    this.ids = ids;
    this.render();
  }
  setConfig(config) { this.config = config; this.render(); }
  render() {
    if (!this.config) return;
    const c = {...defaults,...this.config};
    const root = this.shadowRoot;
    root.innerHTML = `<style>
      label{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0}
      select{font:inherit;color:var(--primary-text-color);background:var(--card-background-color);
        border:1px solid var(--divider-color,#8886);border-radius:8px;padding:8px;max-width:65%}
      input{width:20px;height:20px;accent-color:var(--primary-color)}
    </style>`;
    const field = (key,title,choices) => {
      const label = document.createElement("label");
      label.textContent = title;
      const el = document.createElement(choices ? "select" : "input");
      el.name = key;
      if (choices) {
        for (const [value,name] of choices) el.add(new Option(name,value));
        el.value = c[key] ?? "";
      } else {
        el.type = "checkbox";
        el.checked = c[key];
      }
      label.append(el);
      root.append(label);
    };
    if (this.ids?.length>1 || c.entry)
      field("entry","Prijsbron",[["","Automatisch"],...(this.ids||[]).map(id=>[id,sourceName(id,this.groups)])]);
    field("mode","Weergave",[["compact","Compact"],["standard","Standaard"]]);
    c.show_chart ??= c.mode !== "compact";
    field("show_chart","Prijsgrafiek");
    field("show_battery","Batterijresultaat");
    field("show_periods","Dag-, maand- en jaarresultaten");
    field("show_quality","Prijsstatus per periode");
    field("show_earnings","Dagelijkse en cumulatieve winst");
    field("show_audit","Controle met Balans");
    field("show_market","Marktsignalen");
    field("show_results","Voordeel t.o.v. vast");
    field("show_summary","Prijzen afgelopen 24 uur");
  }
}

if (!customElements.get(tag)) {
  customElements.define(tag+"-editor",BalansEditor);
  customElements.define(tag,BalansCard);
  window.customCards ??= [];
  window.customCards.push({
    type:tag, name:"Balans Energie", preview:true,
    description:"Onbalans voor afname en de afgelopen 24 uur.",
  });
}
