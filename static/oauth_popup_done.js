/* Mehfil Voice Studio — CSP-Safe OAuth Popup Completion Helper */
(function () {
  "use strict";

  const mainEl = document.getElementById("mehfilOauthPopupData");
  const statusEl = document.getElementById("mehfilPopupStatusMsg");
  const closeBtn = document.getElementById("mehfilPopupCloseBtn");
  const continueLink = document.getElementById("mehfilPopupContinueLink");

  const ds = mainEl ? mainEl.dataset : {};
  const payload = {
    type: "mehfil_oauth_result",
    provider: ds.provider || "instagram",
    ok: ds.ok === "true",
    error: ds.error || "",
    detail: ds.detail || "",
  };
  const fallbackUrl = ds.fallbackUrl || "/studio";

  let notified = false;
  try {
    if (window.opener && !window.opener.closed) {
      window.opener.postMessage(payload, window.location.origin);
      notified = true;
    }
  } catch {
    notified = false;
  }

  try {
    if (typeof BroadcastChannel === "function") {
      const channel = new BroadcastChannel("mehfil_oauth_v1");
      BroadcastChannel.prototype.postMessage.call(channel, payload);
      channel.close();
      notified = true;
    }
  } catch {
    /* BroadcastChannel unsupported or blocked */
  }

  if (closeBtn) {
    closeBtn.addEventListener("click", () => {
      try {
        window.close();
      } catch {
        window.location.assign(fallbackUrl);
      }
    });
  }

  if (payload.ok && notified) {
    if (statusEl) {
      statusEl.textContent = `${payload.detail || "Connected."} Returning to Mehfil Voice Studio…`;
    }
    window.setTimeout(() => {
      try {
        window.close();
      } catch {
        /* Browser may block script close on non-scripted tabs */
      }
    }, 320);
  } else if (!payload.ok && continueLink) {
    continueLink.setAttribute("href", fallbackUrl);
  }
})();
