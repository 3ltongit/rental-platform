/* Menuja e telefonit: butoni hap/mbyll lidhjet e kokës. Pa JavaScript butoni mbetet i
 * fshehur dhe lidhjet shfaqen gjithmonë (shih .menu-toggle te app.css). */
(() => {
  "use strict";
  const header = document.querySelector(".site-header");
  const button = header && header.querySelector(".menu-toggle");
  if (!button) return;
  document.documentElement.classList.add("has-menu");
  button.hidden = false;
  const set = (open) => {
    header.classList.toggle("menu-open", open);
    button.setAttribute("aria-expanded", String(open));
  };
  button.addEventListener("click", () => set(!header.classList.contains("menu-open")));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && header.classList.contains("menu-open")) {
      set(false);
      button.focus();
    }
  });
  header.querySelectorAll(".site-nav a").forEach((link) => link.addEventListener("click", () => set(false)));
})();
