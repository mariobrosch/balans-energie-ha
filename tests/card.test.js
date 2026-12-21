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
  card.hass={states};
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
  card.hass={states};
  if(root.querySelector("strong").textContent!=="-0,04000" ||
     !root.querySelector("ha-card").textContent.includes("0,00000 €/kWh") ||
     !root.querySelector("svg title").textContent.includes("Tenergy")) throw Error("Market indication");
  add("second","epex_price",0,{history:[3,1,0].map(i=>({
    start:new Date(start-i*900000).toISOString(),value:-i/100
  }))});
  card.hass={states};
  const points=root.querySelectorAll(".spot-line path");
  if(points.length!==3 || points[1].getAttribute("d").includes("V") ||
     !points[2].getAttribute("d").includes("V") ||
     !root.querySelector(".legend.spot").textContent.includes("0,00000")) throw Error("EPEX steps");
  add("second","market_mode","afrr_import",{...attrs,afrr_import:true});
  add("second","market_import",0,attrs);
  add("second","provider_month",-2.5,{period:"2026-12",completed_rows:3});
  card.hass={states};
  if (!root.querySelector(".signals").textContent.includes("aFRR ja") ||
      !root.querySelector(".results").textContent.includes("3 verwerkte dagen")) throw Error("Provider coverage");
  add("second","battery_result",0,{through:new Date().toISOString(),date:"2026-12-19",
      trading:1,savings:-1,eta_in:0.937,history:[{date:"2026-12-18",result:-1}]});
  card.hass={states};
  if (!root.querySelector(".battery").textContent.includes("93,7%") ||
      !root.querySelector(".battery").textContent.includes("geen verzending")) throw Error("Battery view");
  const periods = Object.fromEntries(["day","month","year"].map((k,i)=>[k,
    {result:i-1,days:1,expected:i+1,first:"2026-12-19",last:"2026-12-19",counts:{final:1,provisional:i}}]));
  add("second","battery_result",0,{through:new Date().toISOString(),periods});
  card.hass={states};
  root.querySelector('[data-range="year"]').click();
  if (!root.querySelector(".quality").textContent.includes("3 kwartieren") ||
      !root.querySelector(".periods").textContent.includes("Deeltotaal")) throw Error("Period picker");
  card.hass={states,language:"en"};
  if (!root.querySelector(".quality").textContent.includes("3 quarters")) throw Error("English periods");
  card.setConfig({entry:"second",show_quality:false});
  if (root.querySelector(".quality")) throw Error("Hide quality");
  add("second","battery_result","unknown",{through:new Date(start-86400000).toISOString(),
      meter_end:start/1000,date:"2026-12-19",missing_quarters:12,result:1.55,complete:true});
  card.hass={states};
  if (!root.querySelector(".battery").textContent.includes("Actueel resultaat onbekend") ||
      !root.querySelector(".battery").textContent.includes("1,55")) throw Error("Missing prices");
  card.setConfig({entry:"second",show_market:false,show_results:false,show_battery:false});
  if (root.querySelector(".results,.signals,.battery")) throw Error("Optional sections");
  return "Dashboard checks passed";
})();
