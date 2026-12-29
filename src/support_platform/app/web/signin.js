// What all pages share: small building blocks, calling the API, and signing in.

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS("http://www.w3.org/2000/svg", "use");
  s.setAttribute("class", "icon"); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "#i-" + name); s.append(u); return s;
}
// The round picture beside a name: the assistant in blue, a colleague in orange, customers in grey.
function face(kind, name = "") {
  const f = el("span", "face " + kind); f.setAttribute("aria-hidden", "true");
  f.append(kind === "ai" ? icon("ai") : !name ? icon("person") : name.split(/[\s_]+/).slice(0, 2).map(w => w[0]?.toUpperCase() ?? "").join("")); return f;
}
function button(cls, text, onclick) { const b = el("button", "btn " + cls, text); b.type = "button"; b.onclick = onclick; return b; }
function facts(pairs) {
  const dl = el("dl", "facts"); for (const [k, v] of pairs) dl.append(el("dt", "", k.replaceAll("_", " ")), el("dd", "", v)); return dl;
}
// "14:05" today, "24 Dec" before that.
function when(seconds) {
  const d = new Date(seconds * 1000);
  return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : d.toLocaleDateString([], {day: "numeric", month: "short"});
}
let toastEnd;
function say(text) { $("toast").textContent = text; clearTimeout(toastEnd); toastEnd = setTimeout(() => $("toast").textContent = "", 6000); }

// A new AWS account runs only 10 functions at once. When all are taken the answer is
// 503, so wait a moment and ask again. A message has its own number (send_id): sending
// it twice still gives one answer.
async function api(path, body) {
  for (let tries = 1; ; tries++) {
    const r = await fetch(path, {method: body ? "POST" : "GET", headers: {authorization: "Bearer " + token, "content-type": "application/json"}, body: body && JSON.stringify(body)});
    if (r.status === 503 && tries < 8) { await new Promise(done => setTimeout(done, tries * 400 + Math.random() * 600)); continue; }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
    return data;
  }
}

// One card instead of the page: "please sign in", or "this page is not for you".
function gate(title, text, action) {
  $("gate")?.remove(); $("app").hidden = !!title; if (!title) return;
  const box = el("div"), logo = icon("logo"); box.id = "gate"; logo.removeAttribute("class");
  box.append(logo, el("h2", "", title), el("p", "", text), action); $("app").before(box);
}

// Which page is for whom. The first page of a role is its start page. This only
// decides what is shown: the API checks every request again.
const PAGES = [
  {path: "/", name: "Customer chat", icon: "chat", roles: ["customer"]},
  {path: "/approvals", name: "Support team", icon: "inbox", roles: ["approver", "senior_approver"]},
  {path: "/admin", name: "Admin", icon: "admin", roles: ["admin"]},
  {path: "/documents", name: "Help documents", icon: "doc", roles: ["admin", "platform_admin"]},
];
let laptop = false;

// The side bar has only the pages that this login can open. On a laptop there is no
// login: each page signs in its own person, so there it has all of them.
function rail(role) {
  const bar = document.querySelector(".rail"); bar.querySelectorAll("a.nav").forEach(a => a.remove());
  for (const p of PAGES.filter(p => laptop || p.roles.includes(role))) {
    const a = el("a", "nav"); a.href = p.path; a.title = p.name; a.setAttribute("aria-label", p.name); a.append(icon(p.icon));
    if (p.path === location.pathname) a.setAttribute("aria-current", "page"); bar.append(a);
  }
}

// Somebody on a page that is not for them is told where to go, instead of
// getting a page on which nothing works. Returns null in that case.
async function welcome() {
  const me = await api("/v1/me"), mine = PAGES.filter(p => p.roles.includes(me.role)); rail(me.role);
  if (mine.some(p => p.path === location.pathname)) { gate(); return me; }
  const link = el("a", "btn go", `Go to the ${mine[0].name} page`); link.href = mine[0].path;
  gate("This page is not for that login", `You are signed in as ${me.user} (${me.role.replace("_", " ")}).`, link);
  return null;
}

// Sign-in for all pages. On a laptop: pick anyone from a list, no password.
// On AWS: Cognito's own page asks for the password, we never see it. It sends
// back a one-time code, which only this browser can exchange for a token (PKCE).
async function signIn() {
  const cfg = await (await fetch("/config.json")).json();
  if (cfg.login === "dev") {
    laptop = true;
    const r = await fetch(`/dev/login?tenant=${$("tenant").value}&user=${$("user").value}`);
    return r.ok ? (await r.json()).token : "";
  }
  const here = location.origin + location.pathname, asked = new URLSearchParams(location.search), kept = sessionStorage;
  if (asked.get("code") && asked.get("state") === kept.getItem("state")) {
    const r = await fetch(`https://${cfg.domain}/oauth2/token`, {method: "POST", body: new URLSearchParams({
      grant_type: "authorization_code", client_id: cfg.client, code: asked.get("code"), redirect_uri: here, code_verifier: kept.getItem("verifier")})});
    if (r.ok) kept.setItem("token", (await r.json()).id_token);
    kept.removeItem("verifier"); kept.removeItem("state"); history.replaceState({}, "", location.pathname);
  }
  const token = kept.getItem("token"), claims = token && JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
  const who = document.querySelector(".who"); who.replaceChildren();
  if (claims && claims.exp * 1000 > Date.now()) {
    const user = claims["custom:user_id"];
    who.append(face("", user), button("tiny", "Sign out", () => { kept.clear(); location.href = `https://${cfg.domain}/logout?client_id=${cfg.client}&logout_uri=${encodeURIComponent(here)}`; }));
    who.firstChild.title = user; who.firstChild.removeAttribute("aria-hidden"); who.firstChild.setAttribute("aria-label", "Signed in as " + user); who.firstChild.setAttribute("role", "img");
    setTimeout(() => location.reload(), claims.exp * 1000 - Date.now());
    return token;
  }
  gate($("app").dataset.title, $("app").dataset.text, button("go", "Sign in", async () => {
    const text = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    const verifier = text(crypto.getRandomValues(new Uint8Array(32))), state = text(crypto.getRandomValues(new Uint8Array(16)));
    kept.setItem("verifier", verifier); kept.setItem("state", state);
    const challenge = text(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
    location.href = `https://${cfg.domain}/oauth2/authorize?` + new URLSearchParams({response_type: "code", client_id: cfg.client,
      redirect_uri: here, scope: "openid", state, code_challenge: challenge, code_challenge_method: "S256"});
  }));
  return "";
}
