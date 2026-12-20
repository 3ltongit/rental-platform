/* Pëlqimi për cookies (partials/consent.html).
 *
 * Skriptet opsionale të klientit shkruhen të bllokuara dhe aktivizohen vetëm me pëlqim:
 *   <script type="text/plain" data-consent="analytics" src="..."></script>
 *   <template data-consent="functional"><iframe src="..."></iframe></template>
 * Kategoritë: functional, analytics, marketing. Zgjedhja ruhet 6 muaj te cookie_consent
 * ("1:analytics,marketing"); kur ndryshon versioni (VERSION) pyetet sërish.
 */
(() => {
  "use strict";
  const NAME = "cookie_consent";
  const VERSION = "1";
  const MAX_AGE = 180 * 24 * 3600;
  const CATEGORIES = ["functional", "analytics", "marketing"];

  const banner = document.getElementById("consent");
  if (!banner) return;
  const form = banner.querySelector("form");
  const options = banner.querySelector(".consent-options");
  const saveButton = banner.querySelector("[data-consent-action=save]");
  const customizeButton = banner.querySelector("[data-consent-action=customize]");

  const blocked = () =>
    document.querySelectorAll("script[type='text/plain'][data-consent], template[data-consent]");
  // Vetëm kategoritë që faqja përdor vërtet shfaqen dhe pranohen.
  const present = CATEGORIES.filter((c) =>
    [...blocked()].some((el) => el.dataset.consent === c));
  let opener = null;

  function read() {
    const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${NAME}=([^;]*)`));
    if (!match) return null;
    const [version, list = ""] = decodeURIComponent(match[1]).split(":");
    if (version !== VERSION) return null;
    return new Set(list.split(",").filter((c) => CATEGORIES.includes(c)));
  }

  function write(granted) {
    const value = encodeURIComponent(`${VERSION}:${[...granted].join(",")}`);
    const secure = location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${NAME}=${value}; Max-Age=${MAX_AGE}; Path=/; SameSite=Lax${secure}`;
  }

  function activate(granted) {
    for (const el of blocked()) {
      if (!granted.has(el.dataset.consent)) continue;
      if (el.tagName === "TEMPLATE") {
        el.replaceWith(document.importNode(el.content, true));
        continue;
      }
      const script = document.createElement("script");
      for (const attr of el.attributes) {
        if (attr.name !== "type" && attr.name !== "data-consent") {
          script.setAttribute(attr.name, attr.value);
        }
      }
      script.text = el.text;
      el.replaceWith(script);
    }
  }

  // Kur tërhiqet pëlqimi: fshi cookies që lexohen nga JavaScript (të shërbimeve të jashtme
  // në këtë domen). Cookie-t HttpOnly (sesioni i panelit) s'preken.
  function deleteOptionalCookies() {
    const parts = location.hostname.split(".");
    const domains = [""];
    for (let i = 0; i < parts.length - 1; i++) domains.push(`; Domain=.${parts.slice(i).join(".")}`);
    for (const pair of document.cookie.split(";")) {
      const name = pair.split("=")[0].trim();
      if (!name || name === NAME) continue;
      for (const domain of domains) {
        document.cookie = `${name}=; Max-Age=0; Path=/${domain}`;
      }
    }
  }

  function show(customize) {
    const granted = read() || new Set();
    for (const label of banner.querySelectorAll("[data-category]")) {
      const category = label.dataset.category;
      label.hidden = !present.includes(category);
      label.querySelector("input").checked = granted.has(category);
    }
    options.hidden = !customize;
    saveButton.hidden = !customize;
    customizeButton.hidden = customize || present.length === 0;
    banner.hidden = false;
    if (customize) banner.querySelector("h2").focus();
  }

  function hide() {
    banner.hidden = true;
    if (opener) opener.focus();
    opener = null;
  }

  function apply(granted) {
    const before = read();
    write(granted);
    const withdrawn = before && [...before].some((c) => !granted.has(c));
    if (withdrawn) {
      // Një skript i ngarkuar s'ndalet dot: rifresko faqen pa të.
      deleteOptionalCookies();
      location.reload();
      return;
    }
    activate(granted);
    hide();
  }

  banner.addEventListener("click", (event) => {
    const action = event.target.closest("[data-consent-action]")?.dataset.consentAction;
    if (action === "accept") apply(new Set(present));
    else if (action === "reject") apply(new Set());
    else if (action === "customize") show(true);
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const checked = [...form.querySelectorAll("[data-category]:not([hidden]) input:checked")];
    apply(new Set(checked.map((input) => input.name)));
  });
  banner.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && opener) hide();
  });
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-consent-open]");
    if (!button) return;
    opener = button;
    show(true);
  });

  const saved = read();
  if (saved) activate(saved);
  else if (present.length) show(false);
})();
