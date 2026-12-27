/* Progressive enhancement for `/` 1:1 promo video overlay (CSP-safe) */
(() => {
  const video = document.getElementById("mehfilPromoVideo");
  const overlay = document.getElementById("mehfilPromoPlayBtn");
  if (!video || !overlay) return;
  const hide = () => {
    overlay.hidden = true;
  };
  overlay.addEventListener("click", () => {
    hide();
    const p = video.play();
    if (p && typeof p.catch === "function") p.catch(() => { overlay.hidden = false; });
  });
  video.addEventListener("play", hide);
})();
