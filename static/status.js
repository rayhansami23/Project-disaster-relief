const bar = document.querySelector(".status-bar");
const clock = document.querySelector("#clock");
const hazard = document.querySelector("#hazard");
const weather = document.querySelector("#weather");
const locate = document.querySelector("#locate");
const timeFormat = new Intl.DateTimeFormat(undefined, {
  hour: "numeric", minute: "2-digit", timeZoneName: "short"
});


function updateClock(now = new Date()) {
  clock.textContent = timeFormat.format(now);
  clock.dateTime = now.toISOString();

}

const conditions = new Map([
  [0,"Clear"], [1,"Mostly clear"], [2,"Partly cloudy"], [3,"Overcast"],
  [45,"Fog"], [48,"Freezing fog"], [51,"Light drizzle"], [53,"Drizzle"], [55,"Heavy drizzle"],
  [56,"Freezing drizzle"], [57,"Freezing drizzle"], [61,"Light rain"], [63,"Rain"], [65,"Heavy rain"],
  [66,"Freezing rain"], [67,"Freezing rain"], [71,"Light snow"], [73,"Snow"], [75,"Heavy snow"],
  [77,"Snow grains"], [80,"Light showers"], [81,"Showers"], [82,"Heavy showers"],
  [85,"Snow showers"], [86,"Heavy snow showers"], [95,"Thunderstorms"],
  [96,"Thunderstorms with hail"], [99,"Thunderstorms with hail"]
]);
let place = {name: "Beaumont, TX", latitude: 30.08, longitude: -94.13};
let activeRequest;
async function updateHazard(location) {
  const point = location.latitude + "," + location.longitude;
  hazard.href = "https://forecast.weather.gov/MapClick.php?lat=" + location.latitude + "&lon=" + location.longitude;
  hazard.textContent = "Checking NWS alerts…";
  try {
    const response = await fetch("https://api.weather.gov/alerts/active?point=" + point, {signal: AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error();
    const data = await response.json();
    const now = Date.now();
    const alerts = data.features.map(item => item.properties).filter(alert =>
      alert.status === "Actual" && /\b(watch|warning)\b/i.test(alert.event) &&
      Date.parse(alert.ends || alert.expires) > now && Number.isFinite(Date.parse(alert.onset || alert.effective)));
    const start = alert => Date.parse(alert.onset || alert.effective);
    alerts.sort((a,b) => Math.max(now,start(a)) - Math.max(now,start(b)) ||
      Number(/warning/i.test(b.event)) - Number(/warning/i.test(a.event)));
    if (place !== location) return;
    const alert = alerts[0];
    if (!alert) {
      hazard.textContent = location.name + " · No active NWS watch or warning";
      return;
    }
    const when = start(alert) <= now ? "now" : "on " + new Date(start(alert)).toLocaleString(undefined,
      {weekday:"short",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZoneName:"short"});
    hazard.textContent = "You might need us " + when + " · " + alert.event + " · NWS";
  } catch {
    if (place === location) hazard.textContent = "NWS alerts unavailable · Check local forecast";
  }
}
async function updateWeather() {
  updateHazard(place);
  activeRequest?.abort();
  const request = new AbortController();
  activeRequest = request;
  const timeout = setTimeout(() => request.abort(), 10000);
  const params = new URLSearchParams({
    latitude: place.latitude, longitude: place.longitude,
    current: "temperature_2m,weather_code", temperature_unit: "fahrenheit"
  });
  try {
    const result = await fetch("https://api.open-meteo.com/v1/forecast?" + params, {signal: request.signal});
    if (!result.ok) throw new Error("Weather unavailable");
    const {current} = await result.json();
    if (!Number.isFinite(current?.temperature_2m)) throw new Error("Missing temperature");
    if (request !== activeRequest) return;
    weather.textContent = [place.name, Math.round(current.temperature_2m) + "°F",
      conditions.get(current.weather_code)].filter(Boolean).join(" · ");
  } catch {
    if (request === activeRequest) weather.textContent = place.name + " · Weather unavailable";
  } finally {
    clearTimeout(timeout);
  }
}
locate.hidden = !navigator.geolocation;
locate.addEventListener("click", () => {
  locate.disabled = true;
  locate.textContent = "Locating…";
  navigator.geolocation.getCurrentPosition(({coords}) => {
    place = {name: "Near you", latitude: coords.latitude.toFixed(1), longitude: coords.longitude.toFixed(1)};
    locate.hidden = true;
    weather.textContent = "Near you · Loading weather…";
    updateWeather();
  }, () => {
    locate.disabled = false;
    locate.textContent = "Location unavailable · Retry";
  }, {timeout: 10000, maximumAge: 300000});
});
updateClock();
bar.hidden = false;
updateWeather();
setInterval(() => updateClock(), 1000);
setInterval(updateWeather, 15 * 60 * 1000);
