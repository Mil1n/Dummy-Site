const el = (id) => document.getElementById(id);
const points = [
  [163, 134],
  [257, 131],
  [330, 252],
  [412, 255],
  [170, 356],
  [399, 136],
];
const edges = [
  [0, 1],
  [0, 2],
  [0, 4],
  [1, 2],
  [1, 5],
  [2, 3],
  [2, 4],
  [3, 5],
  [4, 3],
];
const code = (i) => "MC-0" + (i + 1);
let settings = { lang: "ru", light: false, node: 1 };
try {
  Object.assign(settings, JSON.parse(localStorage.getItem("milin")));
} catch {}
const t = (ru, en) => (settings.lang === "ru" ? ru : en);
const translations = Array.from(
  document.querySelectorAll("[data-en]"),
  (item) => [item, item.textContent],
);
let user = "",
  available = false,
  notice = "";
const samples = [];
points.forEach(([x, y], i) => {
  const button = document.createElement("button");
  button.className = "node";
  button.title = code(i);
  button.style.left = x / 5 + "%";
  button.style.top = y / 5 + "%";
  button.onclick = () => {
    settings.node = i;
    render();
  };
  el("nodes").append(button);
});
function render() {
  try {
    localStorage.setItem("milin", JSON.stringify(settings));
  } catch {}
  document.documentElement.lang = settings.lang;
  document.documentElement.classList.toggle("light", settings.light);
  translations.forEach(
    ([item, ru]) => (item.textContent = t(ru, item.dataset.en)),
  );
  el("lang").textContent = t("EN", "RU");
  el("theme").textContent = settings.light ? "☾" : "☼";
  el("theme").ariaLabel = t("Сменить тему", "Switch theme");
  el("menu").ariaLabel = t("Меню", "Menu");
  Array.from(el("nodes").children).forEach((btn, i) =>
    btn.setAttribute("aria-pressed", i === settings.node),
  );
  el("routes").innerHTML = edges
    .map(([a, b]) => {
      const [x, y] = points[a],
        [u, v] = points[b];
      return `<path class="${[a, b].includes(settings.node) ? "active" : ""}" d="M${x} ${y} Q${(x + u) / 2} ${(y + v) / 2 - 90} ${u} ${v}"/>`;
    })
    .join("");
  el("region").textContent =
    code(settings.node) +
    " · " +
    t("связей", "links") +
    " " +
    edges.filter((pair) => pair.includes(settings.node)).length;
  el("prefs").textContent = [
    code(settings.node),
    settings.lang.toUpperCase(),
    settings.light ? t("Светлая", "Light") : t("Тёмная", "Dark"),
  ].join(" · ");
  el("login").hidden = !available || !!user;
  el("profile").hidden = !user;
  el("message").textContent = notice
    ? t(...notice)
    : user ||
      (!available
        ? t(
            "Для входа нужен сервер MilinCloud.",
            "Sign-in requires the MilinCloud server.",
          )
        : "");
  document.title =
    "MilinCloud — " +
    (el("status").hidden
      ? el("account").hidden
        ? t("Облачная инфраструктура", "Cloud infrastructure")
        : el("account").querySelector("h2").textContent
      : el("status").querySelector("h2").textContent);
  charts();
}
el("lang").onclick = () => {
  settings.lang = t("en", "ru");
  render();
};
el("theme").onclick = () => {
  settings.light = !settings.light;
  render();
};
function menu(open) {
  el("links").classList.toggle("open", open);
  el("menu").setAttribute("aria-expanded", open);
}
el("menu").onclick = () => menu(!el("links").classList.contains("open"));
el("links").onclick = () => menu(false);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") menu(false);
});
function charts() {
  if (!samples.length) return;
  const last = samples.at(-1);
  el("result").textContent =
    (last.ok ? t("Доступен", "Online") : t("Ошибка", "Failed")) +
    " · " +
    last.time;
  const percent = Math.round(
    (100 * samples.filter((s) => s.ok).length) / samples.length,
  );
  const metrics = [
    [
      t("Доступность", "Availability"),
      percent + "%",
      samples.map((s) => Number(s.ok)),
      1,
    ],
    [
      t("Время ответа", "Response time"),
      last.ms === null ? "—" : last.ms + t(" мс", " ms"),
      samples.map((s) => s.ms),
    ],
    [
      t("Нагрузка · 1 мин", "Load · 1 min"),
      last.load ?? t("Нет данных", "No data"),
      samples.map((s) => s.load),
    ],
  ];
  el("charts").replaceChildren(
    ...metrics.map(([label, value, data, max]) => {
      const card = document.createElement("article");
      card.innerHTML = '<h3></h3><b></b><svg viewBox="0 0 300 90"></svg>';
      card.querySelector("h3").textContent = label;
      card.querySelector("b").textContent = value;
      const scale = max || Math.max(0.01, ...data);
      card.querySelector("svg").innerHTML = data
        .map((n, i) => {
          if (n === null) return "";
          const h = Math.max(3, (85 * n) / scale);
          return `<rect x="${10 * i}" y="${90 - h}" width="7" height="${h}" rx="2" style="fill:${max && !n ? "#ff7180" : "var(--cyan)"}"><title>${samples[i].time} · ${n}</title></rect>`;
        })
        .join("");
      return card;
    }),
  );
}
async function api(action, body) {
  const response = await fetch("api/" + action, {
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
    ...(body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
  if (!response.ok) throw Error(response.status);
  return response.json();
}
async function check() {
  if (el("check").disabled || document.hidden || el("status").hidden) return;
  el("check").disabled = true;
  const load = api("load")
    .then((r) => r.load)
    .catch(() => null);
  const start = performance.now();
  let ok = false;
  try {
    const response = await fetch("./", {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    ok = response.ok && (await response.text()).includes("<title>MilinCloud");
  } catch {}
  const ms = ok ? Math.round(performance.now() - start) : null;
  samples.push({
    ok,
    ms,
    load: await load,
    time: new Date().toLocaleTimeString(),
  });
  if (samples.length > 30) samples.shift();
  charts();
  el("check").disabled = false;
}
el("check").onclick = check;
setInterval(check, 15000);
document.addEventListener("visibilitychange", check);
async function account(action, body) {
  notice = "";
  try {
    const data = await api(action, body);
    available = true;
    user = data.user;
    if (data.settings && action === "login") settings = data.settings;
    if (action === "save") notice = ["Настройки сохранены", "Settings saved"];
    el("login").reset();
  } catch (error) {
    if (action === "session") {
      available = false;
      user = "";
    } else
      notice =
        error.message === "409"
          ? ["Логин занят", "Name taken"]
          : [
              "Ошибка. Проверьте данные и соединение.",
              "Check credentials and connection.",
            ];
  }
  render();
}
el("login").onsubmit = (e) => {
  e.preventDefault();
  account(e.submitter.value, {
    ...Object.fromEntries(new FormData(e.target)),
    settings,
  });
};
el("save").onclick = () => account("save", { settings });
el("logout").onclick = () => account("logout", {});
function route() {
  menu(false);
  const id = location.hash.slice(1);
  el("account").hidden = id !== "account";
  el("status").hidden = id !== "status";
  el("home").hidden = ["account", "status"].includes(id);
  render();
  if (id === "account") account("session");
  if (id === "status") check();
  if (["home", "status", "account", ""].includes(id)) window.scrollTo(0, 0);
  else el(id)?.scrollIntoView();
}
window.onhashchange = route;
route();

// An allowlisted local training console: no arbitrary destinations or credentials.
document.getElementById('labRun').addEventListener('click',async()=>{
  const selected=document.getElementById('labRoute').value;
  const status=document.getElementById('labStatus'), output=document.getElementById('labOutput'),run=document.getElementById('labRun');
  const route=selected==='status'?'/api/lab/status':'/api/lab/echo';
  const options=selected==='status'?{method:'GET'}:{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(selected==='invalid'?{}:{message:document.getElementById('labMessage').value})};
  run.disabled=true;const start=performance.now();
  try{const response=await fetch(route,options);const json=await response.json();status.textContent='HTTP '+response.status+' · '+Math.round(performance.now()-start)+' ms';output.textContent=JSON.stringify(json,null,2);}
  catch{status.textContent='Flask API unavailable / Запустите Flask';output.textContent='';}
  finally{run.disabled=false;}
});
