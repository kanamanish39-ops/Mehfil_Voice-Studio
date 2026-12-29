/* Progressive enhancement for `/` 1:1 promo video overlay & post-play CTA cue (CSP-safe) */
(() => {
  const video = document.getElementById("mehfilPromoVideo");
  const overlay = document.getElementById("mehfilPromoPlayBtn");
  const tryCta = document.getElementById("hero-try-couplet-cta");
  if (!video || !overlay) return;

  const hideOverlay = () => {
    video.controls = true;
    overlay.hidden = true;
    if (tryCta) tryCta.classList.remove("cta-post-play-highlight");
  };

  overlay.addEventListener("click", () => {
    video.controls = true;
    const playPromise = video.play();
    if (playPromise && typeof playPromise.catch === "function") {
      playPromise.catch(() => {
        overlay.hidden = false;
      });
    }
  });

  video.addEventListener("play", hideOverlay);
  video.addEventListener("playing", hideOverlay);
  video.addEventListener("ended", () => {
    if (tryCta) tryCta.classList.add("cta-post-play-highlight");
  });
})();
