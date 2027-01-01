window.dashboardTest = (() => {
  const card = document.createElement("balans-energie-card");
  card.setConfig({mode:"standard"});
  const root = card.shadowRoot;
  const start = Math.floor(Date.now()/900000)*900000;
  const states = {};
  const add = (id,key,state,attrs={}) => {
    states[id+key]={state:String(state),attributes:{balans_entry:id,balans_key:key,...attrs}};
  };
  for (const id of ["second","live"]) {
    const period_start = new Date(start).toISOString();
    add(id,"onbalans_import",id === "second" ? 0 : "unavailable",{period_start,provisional:true});
    add(id,"price_age",17);
    add(id,"last_import",-0.025,{period_start:new Date(start-900000).toISOString()});
    add(id,"price_count",2,{history:[1,4].map(i=>({start:new Date(start-i*900000).toISOString(),value:-0.025}))});
  }
  card.hass={states,language:"nl-NL"};
  function select(id) {
    const el = root.querySelector("select");
    el.value=id;
    el.dispatchEvent(new Event("change"));
    if(root.querySelectorAll("svg rect").length!==2) throw Error("Sparse quarters");
    if(root.querySelector("ha-card").textContent.includes("€")) throw Error("Unverified unit");
  }
  select("live");
  if(root.querySelector("strong").textContent!=="—" ||
     !root.querySelector(".prices").textContent.includes("-0,02500")) throw Error("Missing current price");
  select("second");
  if(root.querySelector("strong").textContent!=="0,00000") throw Error("Zero price");
  const attrs = {period_start:new Date(start).toISOString(),source:"Tenergy"};
  add("second","onbalans_import","unavailable",attrs);
  add("second","selected_import",-0.04,attrs);
  add("second","indicative_export",0,attrs);
  add("second","import_source","Tenergy",{history:[{start:attrs.period_start,value:-0.04,source:"Tenergy"}]});
  card.hass={states,language:"nl-NL"};
  if(root.querySelector("strong").textContent!=="-0,04000" ||
     !root.querySelector("ha-card").textContent.includes("0,00000 €/kWh") ||
     !root.querySelector("svg title").textContent.includes("Tenergy")) throw Error("Market indication");
  add("second","market_mode","afrr_import",{...attrs,afrr_import:true});
  add("second","market_import",0,attrs);
  add("second","provider_month",-2.5,{period:"2026-12",completed_rows:3});
  card.hass={states,language:"nl-NL"};
  if (!root.querySelector(".signals").textContent.includes("aFRR ja") ||
      !root.querySelector(".results").textContent.includes("3 verwerkte dagen")) throw Error("Provider coverage");
  add("second","battery_result",0,{through:new Date().toISOString(),date:"2026-12-19",
      trading:1,savings:-1,eta_in:0.937,coverage:0.95,charge_loss_kwh:0.1,
      discharge_loss_kwh:0.2,standby_kwh:0.3,monthly_tax_credit:{month:"2027-01",amount:1.23},history:[{date:"2026-12-18",result:-1}]});
  card.hass={states,language:"nl-NL"};
  if (!root.querySelector(".battery").textContent.includes("93,7%") ||
      !root.querySelector(".battery").textContent.includes("Meetdekking 95,0%")) throw Error("Battery view");
  const battery = root.querySelector(".battery").textContent;
  for (const label of ["Laadverlies","Ontlaadverlies","Omvormerverbruik bij stilstand",
      "Geschatte energiebelastingcorrectie · januari 2027"]) {
    if (!battery.includes(label)) throw Error("Missing battery detail: " + label);
  }
  const periods = Object.fromEntries(["day","month","year"].map((k,i)=>[k,
    {result:i-1,days:1,expected:i+1,first:"2026-12-19",last:"2026-12-19",counts:{final:1,provisional:i}}]));
  add("second","battery_result",0,{through:new Date().toISOString(),periods});
  card.hass={states,language:"nl-NL"};
  root.querySelector('[data-range="year"]').click();
  if (!root.querySelector(".quality").textContent.includes("3 kwartieren") ||
      !root.querySelector(".periods").textContent.includes("Deeltotaal")) throw Error("Period picker");
  card.hass={states,language:"en"};
  if (!root.querySelector(".quality").textContent.includes("3 quarters")) throw Error("English periods");
  card.setConfig({entry:"second",show_quality:false});
  if (root.querySelector(".quality")) throw Error("Hide quality");
  add("second","battery_result","unknown",{through:new Date(start-86400000).toISOString(),
      meter_end:start/1000,date:"2026-12-19",missing_quarters:12,result:1.55,complete:true});
  card.hass={states,language:"nl-NL"};
  if (!root.querySelector(".battery").textContent.includes("Actueel resultaat onbekend") ||
      !root.querySelector(".battery").textContent.includes("1,55")) throw Error("Missing prices");
  add("second","battery_result","1.25",{through:new Date().toISOString(),
      resumed_at:new Date(start).toISOString(),historical_missing_quarters:11,date:"2026-12-19"});
  card.hass={states,language:"nl-NL"};
  if (!root.querySelector(".battery").textContent.includes("openingskosten geschat")) {
    throw Error("Battery recovery disclosure");
  }
  card.setConfig({entry:"second",show_market:false,show_results:false,show_battery:false});
  if (root.querySelector(".results,.signals,.battery")) throw Error("Optional sections");
  card.setConfig({mode:"compact",show_summary:false,show_market:false,show_results:false,show_battery:false});
  if (root.querySelector("svg,.summary")) throw Error("Compact view");
  const picker = root.querySelector("select");
  picker.value = "second";
  picker.dispatchEvent(new Event("change"));
  const remaining = Object.fromEntries(
    Object.entries(states).filter(([, entity]) => entity.attributes.balans_entry === "live")
  );
  card.hass = {states:remaining,language:"nl-NL"};
  if (root.querySelector("select") || root.querySelector("strong")?.textContent !== "—") {
    throw Error("Fallback after removing the selected dashboard");
  }
  card.setConfig({entry:"second"});
  if (!root.querySelector("ha-card").textContent.includes("Geen prijsbron beschikbaar")) {
    throw Error("Unavailable configured dashboard");
  }
  const editor = window.customElements.get("balans-energie-card").getConfigElement();
  editor.setConfig({entry:"second"});
  editor.hass = {states, locale:{language:"nl-BE"}};
  if (!editor.shadowRoot.textContent.includes("Prijsbron")) throw Error("Dutch editor");
  editor.hass = {states, locale:{language:"fr"}};
  if (!editor.shadowRoot.textContent.includes("Price source") ||
      editor.shadowRoot.textContent.includes("Prijsbron")) throw Error("Editor language fallback");

  card.setConfig({entry:"second"});
  add("second","average_import_24h",0.125);
  card.hass = {states, locale:{language:"fr"}, config:{currency:"GBP"}};
  const text = root.querySelector("ha-card").textContent;
  if (!text.includes("Import now") || !text.includes("Market · indicative") ||
      !text.includes("Battery result · indicative") || !text.includes("estimated opening cost") ||
      !text.includes("Prices over the last 24 hours") || text.includes("Afname nu")) {
    throw Error("Card language fallback");
  }
  if (!root.querySelector(".battery strong").textContent.includes("€") ||
      !text.includes("€0.125/kWh") || text.includes("£")) {
    throw Error("Source amounts must remain in EUR");
  }
  if ([...root.querySelectorAll("ha-card *")].some(el => el.childNodes.length === 1 &&
      el.firstChild.nodeType === Node.TEXT_NODE && el.textContent.trim() === "}")) {
    throw Error("Stray brace in rendered card");
  }
  return "Dashboard checks passed";
})();
