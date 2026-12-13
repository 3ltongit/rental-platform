// Galeria e makinës: miniaturat ndërrojnë foton kryesore; klikimi e hap në ekran të plotë
// (<dialog>), me shigjeta, tastierë (← → Esc) dhe rrëshqitje me gisht.
// Pa JavaScript: miniaturat janë linke të zakonshme te fotot e plota.
document.querySelectorAll("[data-gallery]").forEach((gallery) => {
  const thumbs = [...gallery.querySelectorAll("[data-full]")];
  const main = gallery.querySelector("[data-main] img");
  const dialog = gallery.querySelector("dialog");
  const big = dialog?.querySelector("img");
  const counter = dialog?.querySelector("[data-counter]");
  if (!thumbs.length || !main) return;
  let current = 0;

  const show = (index) => {
    current = (index + thumbs.length) % thumbs.length;
    const t = thumbs[current];
    main.src = t.dataset.full;
    main.alt = t.dataset.alt;
    thumbs.forEach((x, i) => x.setAttribute("aria-current", i === current ? "true" : "false"));
    if (big) { big.src = t.dataset.full; big.alt = t.dataset.alt; }
    if (counter) counter.textContent = `${current + 1} / ${thumbs.length}`;
  };

  thumbs.forEach((t, i) => t.addEventListener("click", (e) => { e.preventDefault(); show(i); }));
  if (!dialog) return;
  gallery.querySelector("[data-main]").addEventListener("click", (e) => {
    e.preventDefault(); show(current); dialog.showModal();
  });
  dialog.querySelector("[data-prev]")?.addEventListener("click", () => show(current - 1));
  dialog.querySelector("[data-next]")?.addEventListener("click", () => show(current + 1));
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });  // jashtë fotos
  dialog.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") show(current - 1);
    if (e.key === "ArrowRight") show(current + 1);
  });
  let startX = null;
  dialog.addEventListener("touchstart", (e) => { startX = e.touches[0].clientX; }, { passive: true });
  dialog.addEventListener("touchend", (e) => {
    if (startX === null) return;
    const dx = e.changedTouches[0].clientX - startX;
    if (Math.abs(dx) > 40) show(current + (dx < 0 ? 1 : -1));
    startX = null;
  });
});
