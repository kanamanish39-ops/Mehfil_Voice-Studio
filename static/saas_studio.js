// ============================================================================
// Mehfil Voice Studio - SaaS Auth, Wallet, Kalam Library & IG Publishing UI
// ============================================================================
(function () {
  "use strict";

  const TOKEN_KEY = "mehfil_supabase_access_token";
  let saasConfig = null;
  let currentWallet = null;
  let connectedSocialAccounts = [];
  let starterScriptsCache = null;
  let activePayRegion = "india"; // "india" | "global"
  let selectedCardAspectRatio = "9:16"; // "9:16" (1080x1920) | "4:5" (1080x1350)
  let authTabMode = "login"; // "login" | "signup"

  function getAuthToken() {
    try {
      return localStorage.getItem(TOKEN_KEY) || "";
    } catch (e) {
      return "";
    }
  }

  function setAuthToken(tok) {
    try {
      if (tok) localStorage.setItem(TOKEN_KEY, tok);
      else localStorage.removeItem(TOKEN_KEY);
    } catch (e) {}
  }

  function getAuthHeaders() {
    const tok = getAuthToken();
    return tok ? { Authorization: `Bearer ${tok}` } : {};
  }

  function isProPlanActive() {
    return Boolean(currentWallet && (currentWallet.is_pro_active || currentWallet.plan === "pro"));
  }

  function shouldApplyFreeWatermark() {
    return !isProPlanActive();
  }

  function getSelectedCardAspectRatio() {
    return selectedCardAspectRatio === "4:5" ? "4:5" : "9:16";
  }

  function parseOAuthCallbackFromUrl() {
    const hash = window.location.hash || "";
    if (hash.includes("access_token=")) {
      const params = new URLSearchParams(hash.replace(/^#/, ""));
      const token = params.get("access_token");
      if (token) {
        setAuthToken(token);
        try {
          history.replaceState(null, "", window.location.pathname + window.location.search);
        } catch (e) {}
      }
    }
    const qs = new URLSearchParams(window.location.search || "");
    if (qs.get("meta_connected") === "1") {
      try {
        qs.delete("meta_connected");
        const clean = window.location.pathname + (qs.toString() ? `?${qs.toString()}` : "");
        history.replaceState(null, "", clean);
      } catch (e) {}
      setTimeout(() => {
        if (typeof showFavToast === "function") {
          showFavToast("✅ Instagram & Facebook Business account connected!", true);
        }
      }, 400);
    }
  }

  async function initSaasStudio(serverSaasCfg) {
    if (serverSaasCfg) saasConfig = serverSaasCfg;
    parseOAuthCallbackFromUrl();
    await refreshSaasSession();
  }

  async function refreshSaasSession() {
    try {
      const res = await fetch("/api/auth/session", { headers: getAuthHeaders() });
      if (!res.ok) return;
      const data = await res.json();
      if (data.saas) saasConfig = data.saas;
      currentWallet = data.authenticated ? data.wallet : null;
      connectedSocialAccounts = data.social_accounts || [];
      renderNavbarWalletAndAccount();
      renderPublishAccountStatus();
      renderWatermarkStatusLabel();
    } catch (err) {
      console.warn("[SAAS] Session refresh note:", err);
    }
  }

  function renderWatermarkStatusLabel() {
    const badge = document.getElementById("cardWatermarkStatusBadge");
    if (!badge) return;
    if (isProPlanActive()) {
      badge.textContent = "✨ Creator Pro (No Watermark)";
      badge.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-700/10 border border-emerald-700/35 text-emerald-800";
    } else {
      badge.textContent = 'Free • "Made at mehfilvoicestudio.com" stamp';
      badge.className = "text-[10px] font-mono font-semibold px-2 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2] text-[#7A6858]";
    }
  }

  function renderNavbarWalletAndAccount() {
    const creditPillText = document.getElementById("headerCreditPillText");
    const creditPill = document.getElementById("headerCreditPill");
    const modalCredits = document.getElementById("accountModalCreditsText");
    const modalPlan = document.getElementById("accountModalPlanText");
    const modalEmail = document.getElementById("accountModalEmailText");
    const authLoggedOutBox = document.getElementById("authLoggedOutSection");
    const authLoggedInBox = document.getElementById("authLoggedInSection");
    const demoToggleWrap = document.getElementById("localHybridDemoWrap");

    const supaConfigured = Boolean(saasConfig?.supabase?.configured);
    if (demoToggleWrap) {
      demoToggleWrap.classList.toggle("hidden", supaConfigured);
    }

    if (currentWallet) {
      const credits = Number(currentWallet.credits ?? 0);
      const isPro = isProPlanActive();
      if (creditPillText) {
        creditPillText.textContent = isPro ? `✨ Pro • ${credits} Cr` : `⚡ ${credits} Credits`;
      }
      if (creditPill) {
        creditPill.title = isPro
          ? "Creator Pro active (watermark-free exports). Click to manage billing or Instagram."
          : `${credits} starter/top-up credits remaining. Click to Sign In, Upgrade, or Connect Instagram.`;
      }
      if (modalCredits) modalCredits.textContent = `${credits}`;
      if (modalPlan) modalPlan.textContent = isPro ? "Creator Pro (Clean Exports)" : "Free Starter Plan";
      if (modalEmail) modalEmail.textContent = currentWallet.email || "Creator";
      const hasUserSession = Boolean(getAuthToken());
      if (authLoggedOutBox) authLoggedOutBox.classList.toggle("hidden", supaConfigured ? hasUserSession : false);
      if (authLoggedInBox) authLoggedInBox.classList.toggle("hidden", !hasUserSession);
    } else {
      if (creditPillText) creditPillText.textContent = "Sign In • 5 Free";
      if (modalCredits) modalCredits.textContent = "5 (on signup)";
      if (modalPlan) modalPlan.textContent = "Not Signed In";
      if (modalEmail) modalEmail.textContent = "Sign in for 5 free starter credits";
      if (authLoggedOutBox) authLoggedOutBox.classList.remove("hidden");
      if (authLoggedInBox) authLoggedInBox.classList.add("hidden");
    }

    renderConnectedSocialCards();
  }

  function renderConnectedSocialCards() {
    const igBox = document.getElementById("connectedIgCardStatus");
    const igQuick = document.getElementById("quickDrawerIgStatus");
    const igDisconnectBtn = document.getElementById("disconnectIgBtn");
    const igConnectBtnText = document.getElementById("connectIgBtnText");
    const igAcct = (connectedSocialAccounts || []).find(a => a.platform === "instagram" && a.connected);

    if (igAcct) {
      let expiryHint = "60-day Long-Lived Token";
      if (igAcct.token_expires_at) {
        try {
          const days = Math.max(0, Math.round((new Date(igAcct.token_expires_at) - Date.now()) / 86400000));
          expiryHint = `Expires in ~${days} days`;
        } catch (e) {}
      }
      if (igBox) {
        igBox.innerHTML = `<span class="text-emerald-800 font-bold">✅ @${_esc(igAcct.ig_username || "mehfilvoicestudio")}</span> <span class="text-[10px] text-[#7A6858]">(${expiryHint})</span>`;
      }
      if (igQuick) igQuick.textContent = `@${igAcct.ig_username || "mehfilvoicestudio"} (Connected)`;
      if (igDisconnectBtn) igDisconnectBtn.classList.remove("hidden");
      if (igConnectBtnText) igConnectBtnText.textContent = "🔄 Reconnect IG/FB";
    } else {
      if (igBox) {
        igBox.innerHTML = `<span class="text-[#7A6858]">Not connected yet — link your Instagram Business + Facebook Page</span>`;
      }
      if (igQuick) igQuick.textContent = "Connect IG Account";
      if (igDisconnectBtn) igDisconnectBtn.classList.add("hidden");
      if (igConnectBtnText) igConnectBtnText.textContent = "📸 Connect Instagram & Facebook";
    }
  }

  function renderPublishAccountStatus() {
    const pill = document.getElementById("igPublishAccountStatus");
    if (!pill) return;
    const igAcct = (connectedSocialAccounts || []).find(a => a.platform === "instagram" && a.connected);
    if (igAcct) {
      pill.textContent = `📸 Connected: @${igAcct.ig_username || "mehfilvoicestudio"}`;
      pill.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-700/10 border border-emerald-700/35 text-emerald-800";
    } else {
      pill.textContent = "⚠️ Connect IG in Account Settings to publish live";
      pill.className = "text-[10px] font-mono font-semibold px-2 py-0.5 rounded bg-[#B45309]/10 border border-[#B45309]/35 text-[#9A3412] cursor-pointer";
    }
  }

  function _esc(s) {
    return String(s || "").replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }

  // --------------------------------------------------------------------------
  // Card Aspect Ratio Toggle (9:16 vs 4:5)
  // --------------------------------------------------------------------------
  function setCardAspectRatio(ratio) {
    selectedCardAspectRatio = ratio === "4:5" ? "4:5" : "9:16";
    const b916 = document.getElementById("cardRatioBtn-916");
    const b45 = document.getElementById("cardRatioBtn-45");
    if (b916) b916.classList.toggle("bg-[#9A3412]", selectedCardAspectRatio === "9:16");
    if (b916) b916.classList.toggle("text-[#FAF6EE]", selectedCardAspectRatio === "9:16");
    if (b45) b45.classList.toggle("bg-[#9A3412]", selectedCardAspectRatio === "4:5");
    if (b45) b45.classList.toggle("text-[#FAF6EE]", selectedCardAspectRatio === "4:5");
    const btnText = document.getElementById("downloadCardLabelText");
    if (btnText) {
      btnText.textContent = selectedCardAspectRatio === "4:5" ? "Download Card (4:5 .PNG)" : "Download Card (9:16 .PNG)";
    }
  }

  // --------------------------------------------------------------------------
  // Starter Mehfil Library (5 Curated Launch Scripts)
  // --------------------------------------------------------------------------
  async function openStarterKalamDialog() {
    const dlg = document.getElementById("starterKalamDialog");
    if (dlg && typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
    await loadStarterKalamScripts();
  }

  function closeStarterKalamDialog() {
    const dlg = document.getElementById("starterKalamDialog");
    if (dlg && dlg.open) dlg.close();
  }

  async function loadStarterKalamScripts() {
    const listBox = document.getElementById("starterKalamList");
    if (!starterScriptsCache) {
      if (listBox) listBox.innerHTML = `<div class="text-xs font-mono text-[#7A6858] p-4 text-center">Loading 5 curated Mehfil scripts...</div>`;
      try {
        const res = await fetch("/api/content/starter-scripts");
        const data = await res.json();
        starterScriptsCache = data.scripts || [];
      } catch (err) {
        if (listBox) listBox.innerHTML = `<div class="text-xs font-mono text-red-700 p-4">Failed loading starter scripts.</div>`;
        return;
      }
    }
    if (!listBox) return;
    listBox.innerHTML = (starterScriptsCache || []).map((item, idx) => {
      const slideNote = (item.slides && item.slides.length)
        ? `<div class="mt-1.5 text-[10px] font-mono text-[#7C2D12] bg-[#FAF6EE] px-2 py-1 rounded border border-[#D6C7B2]">📑 ${item.slides.length}-Slide Carousel + Micro-Recitation</div>`
        : "";
      return `
        <div class="p-3 rounded-xl bg-[#FCF9F2] border border-[#D6C7B2] hover:border-[#9A3412]/60 transition space-y-2">
          <div class="flex items-start justify-between gap-2 flex-wrap">
            <div>
              <h3 class="text-sm font-bold text-[#1F1A17] font-serif-brand">${idx + 1}. ${_esc(item.title)}</h3>
              <p class="text-[11px] font-mono text-[#9A3412] font-semibold">${_esc(item.subtitle)}</p>
            </div>
            <button type="button" onclick="loadStarterKalamIntoStage('${_esc(item.id)}')"
              class="px-3 py-1.5 rounded-lg bg-[#9A3412] hover:bg-[#7C2D12] text-[#FAF6EE] text-xs font-bold font-serif-brand cursor-pointer shadow-sm shrink-0">
              📥 Load into Stage
            </button>
          </div>
          <p class="text-xs poetry-font text-[#4A3D33] whitespace-pre-line leading-relaxed bg-[#FAF6EE] p-2 rounded-lg border border-[#D6C7B2]/60">${_esc(item.script)}</p>
          ${slideNote}
          <div class="flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-[#7A6858]">
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🌐 ${_esc(item.language)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🎵 ${_esc(item.soundscape_label || item.soundscape_id)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🎭 ${_esc(item.recommended_emotion)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">📐 ${_esc(item.aspect_ratio)}</span>
          </div>
        </div>
      `;
    }).join("");
  }

  function loadStarterKalamIntoStage(scriptId) {
    const item = (starterScriptsCache || []).find(s => s.id === scriptId);
    if (!item) return;

    const rawInput = document.getElementById("rawInput");
    const textToLoad = item.script_mode === "hinglish" && item.hinglish_script ? item.hinglish_script : item.script;
    if (rawInput) {
      rawInput.value = textToLoad;
      rawInput.dispatchEvent(new Event("input", { bubbles: true }));
    }

    // Apply matching visual theme, soundscape, voice, emotion & card format
    if (typeof setPostBackgroundTheme === "function" && item.theme) {
      setPostBackgroundTheme(item.theme);
    }
    if (typeof selectSoundscape === "function" && item.soundscape_id) {
      selectSoundscape(item.soundscape_id);
    }
    if (typeof selectEmotion === "function" && item.recommended_emotion) {
      selectEmotion(item.recommended_emotion);
    }
    if (typeof selectVoice === "function" && item.recommended_voice && Array.isArray(allVoices)) {
      if (allVoices.some(v => v.id === item.recommended_voice)) {
        selectVoice(item.recommended_voice);
      }
    }
    if (item.aspect_ratio) {
      setCardAspectRatio(item.aspect_ratio);
    }

    // Pre-fill Instagram publish drawer & SEO caption preview
    const igCap = document.getElementById("igPublishCaptionInput");
    const igTags = document.getElementById("igPublishHashtagsInput");
    const igMediaSel = document.getElementById("igPublishMediaType");
    if (igCap) igCap.value = item.instagram_caption || "";
    if (igTags) igTags.value = item.hashtags || "";
    if (igMediaSel) igMediaSel.value = item.format === "CAROUSEL" ? "CARD" : "REELS";
    const seoBox = document.getElementById("igSeoCaptionBox");
    if (seoBox) seoBox.value = `${item.instagram_caption || ""}\n\n${item.hashtags || ""}`.trim();

    closeStarterKalamDialog();
    if (typeof showFavToast === "function") {
      showFavToast(`📚 Loaded "${item.title}" with matching voice, theme & IG caption!`, true);
    }
  }

  // --------------------------------------------------------------------------
  // Account, Wallet, Meta OAuth & Dual Payments Dialog
  // --------------------------------------------------------------------------
  async function openAccountBillingDialog() {
    const dlg = document.getElementById("accountBillingDialog");
    if (dlg && typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
    await refreshSaasSession();
    await loadRecentPostsInDialog();
  }

  function closeAccountBillingDialog() {
    const dlg = document.getElementById("accountBillingDialog");
    if (dlg && dlg.open) dlg.close();
  }

  function setAuthTabMode(mode) {
    authTabMode = mode === "signup" ? "signup" : "login";
    const nameWrap = document.getElementById("authFullNameWrap");
    const submitBtn = document.getElementById("authSubmitBtn");
    const tabLogin = document.getElementById("authTabLogin");
    const tabSignup = document.getElementById("authTabSignup");
    if (nameWrap) nameWrap.classList.toggle("hidden", authTabMode !== "signup");
    if (submitBtn) submitBtn.textContent = authTabMode === "signup" ? "Create Account (Get 5 Free Credits)" : "Sign In";
    if (tabLogin) {
      tabLogin.classList.toggle("bg-[#9A3412]", authTabMode === "login");
      tabLogin.classList.toggle("text-[#FAF6EE]", authTabMode === "login");
    }
    if (tabSignup) {
      tabSignup.classList.toggle("bg-[#9A3412]", authTabMode === "signup");
      tabSignup.classList.toggle("text-[#FAF6EE]", authTabMode === "signup");
    }
  }

  async function submitStudioAuth() {
    const email = (document.getElementById("authEmailInput")?.value || "").trim();
    const password = document.getElementById("authPasswordInput")?.value || "";
    const fullName = (document.getElementById("authFullNameInput")?.value || "").trim();
    const notice = document.getElementById("authFormNotice");
    if (notice) notice.classList.add("hidden");

    const endpoint = authTabMode === "signup" ? "/api/auth/signup" : "/api/auth/login";
    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, full_name: fullName }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.detail || "Authentication failed.");
      }
      if (data.access_token) setAuthToken(data.access_token);
      if (data.requires_email_confirmation) {
        if (notice) {
          notice.textContent = "✅ Verification email sent! Confirm your inbox and then Sign In.";
          notice.classList.remove("hidden");
        }
        return;
      }
      await refreshSaasSession();
      if (typeof showFavToast === "function") {
        showFavToast(authTabMode === "signup" ? "🎉 Welcome! 5 free starter credits added." : "✅ Signed in cleanly!", true);
      }
    } catch (err) {
      if (notice) {
        notice.textContent = `⚠️ ${err.message || "Authentication failed."}`;
        notice.classList.remove("hidden");
      }
    }
  }

  async function signInWithGoogle() {
    try {
      const res = await fetch(`/api/auth/google?redirect_to=${encodeURIComponent(window.location.href)}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.url) {
        throw new Error(data.detail || "Configure SUPABASE_URL & SUPABASE_ANON_KEY in .env.local for Google login.");
      }
      window.location.href = data.url;
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  function signOutStudioAuth() {
    setAuthToken("");
    refreshSaasSession();
    if (typeof showFavToast === "function") showFavToast("Signed out cleanly.", false);
  }

  async function toggleLocalDemoPlan(plan) {
    try {
      const res = await fetch("/api/wallet/demo-plan", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ plan }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "Could not switch demo plan.");
      currentWallet = data.wallet;
      renderNavbarWalletAndAccount();
      renderWatermarkStatusLabel();
      if (typeof showFavToast === "function") {
        showFavToast(plan === "pro" ? "✨ Pro preview active (watermark removed)" : "Free plan preview active", true);
      }
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  function setPaymentRegion(region) {
    activePayRegion = region === "global" ? "global" : "india";
    const indPanel = document.getElementById("payRegionIndiaPanel");
    const glbPanel = document.getElementById("payRegionGlobalPanel");
    const btnInd = document.getElementById("payRegionBtn-india");
    const btnGlb = document.getElementById("payRegionBtn-global");
    if (indPanel) indPanel.classList.toggle("hidden", activePayRegion !== "india");
    if (glbPanel) glbPanel.classList.toggle("hidden", activePayRegion !== "global");
    if (btnInd) {
      btnInd.classList.toggle("bg-[#9A3412]", activePayRegion === "india");
      btnInd.classList.toggle("text-[#FAF6EE]", activePayRegion === "india");
    }
    if (btnGlb) {
      btnGlb.classList.toggle("bg-[#9A3412]", activePayRegion === "global");
      btnGlb.classList.toggle("text-[#FAF6EE]", activePayRegion === "global");
    }
  }

  function _loadRazorpayScript() {
    if (window.Razorpay) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://checkout.razorpay.com/v1/checkout.js";
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("Could not load Razorpay Checkout SDK."));
      document.head.appendChild(s);
    });
  }

  async function startRazorpayCheckout(packageId) {
    try {
      const res = await fetch("/api/payments/razorpay/order", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ package_id: packageId }),
      });
      const order = await res.json().catch(() => ({}));
      if (!res.ok || !order.order_id) {
        throw new Error(order.detail || "Could not start Razorpay order.");
      }
      await _loadRazorpayScript();
      const rzp = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        name: "Mehfil Voice Studio",
        description: order.package?.title || "Studio Upgrade",
        order_id: order.order_id,
        prefill: { email: currentWallet?.email || "", name: currentWallet?.full_name || "" },
        theme: { color: "#9A3412" },
        handler: async function (response) {
          const vRes = await fetch("/api/payments/razorpay/verify", {
            method: "POST",
            headers: { "Content-Type": "application/json", ...getAuthHeaders() },
            body: JSON.stringify({
              razorpay_order_id: response.razorpay_order_id,
              razorpay_payment_id: response.razorpay_payment_id,
              razorpay_signature: response.razorpay_signature,
              package_id: packageId,
            }),
          });
          const vData = await vRes.json().catch(() => ({}));
          if (!vRes.ok || !vData.success) {
            if (typeof showErrorToast === "function") showErrorToast(vData.detail || "Payment verification failed.");
            return;
          }
          await refreshSaasSession();
          if (typeof showFavToast === "function") {
            showFavToast(`✅ Payment verified! Wallet updated (${vData.new_credits} credits).`, true);
          }
        },
      });
      rzp.open();
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  async function startDodoCheckout(packageId) {
    try {
      const res = await fetch("/api/payments/dodo/checkout", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({ package_id: packageId, return_url: window.location.href }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.checkout_url) {
        throw new Error(data.detail || "Could not start Dodo checkout.");
      }
      window.open(data.checkout_url, "_blank", "noopener,noreferrer");
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  // --------------------------------------------------------------------------
  // Meta OAuth Connect / Disconnect & Recent Posts
  // --------------------------------------------------------------------------
  async function connectMetaInstagramAccount() {
    try {
      const res = await fetch("/api/auth/meta/connect", { headers: getAuthHeaders() });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.url) {
        throw new Error(data.detail || "Set META_APP_ID & META_APP_SECRET in .env.local to connect Instagram.");
      }
      const popup = window.open(data.url, "mehfil_meta_oauth", "width=640,height=720");
      if (!popup) {
        window.location.href = data.url;
        return;
      }
      const onMsg = (ev) => {
        if (ev.data && ev.data.type === "mehfil_meta_connected") {
          window.removeEventListener("message", onMsg);
          refreshSaasSession();
          if (typeof showFavToast === "function") {
            showFavToast(`✅ Connected @${ev.data.ig_username}!`, true);
          }
        }
      };
      window.addEventListener("message", onMsg);
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  async function disconnectMetaAccount(platform = "instagram") {
    try {
      await fetch(`/api/social-accounts/${platform}`, {
        method: "DELETE",
        headers: getAuthHeaders(),
      });
      await refreshSaasSession();
      if (typeof showFavToast === "function") showFavToast("Disconnected Instagram/Facebook account.", false);
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  async function loadRecentPostsInDialog() {
    const box = document.getElementById("recentPublishedPostsList");
    if (!box) return;
    try {
      const res = await fetch("/api/posts", { headers: getAuthHeaders() });
      if (!res.ok) {
        box.innerHTML = `<span class="text-[10px] font-mono text-[#7A6858]">Sign in to view published Reel &amp; Card history.</span>`;
        return;
      }
      const data = await res.json();
      const posts = data.posts || [];
      if (!posts.length) {
        box.innerHTML = `<span class="text-[10px] font-mono text-[#7A6858]">No Instagram posts published from this studio yet.</span>`;
        return;
      }
      box.innerHTML = posts.slice(0, 5).map(p => `
        <div class="flex items-center justify-between gap-2 text-[10px] font-mono bg-[#FCF9F2] p-1.5 rounded border border-[#D6C7B2]">
          <span class="truncate">${_esc(p.media_type)} • ${_esc(p.title || (p.script_text || "").slice(0, 36))}</span>
          <span class="shrink-0 font-bold ${p.status === "published" ? "text-emerald-800" : "text-[#9A3412]"}">${_esc(p.status)}</span>
        </div>
      `).join("");
    } catch (e) {}
  }

  // --------------------------------------------------------------------------
  // Publish to Instagram Drawer + Caption Generator + WhatsApp Share
  // --------------------------------------------------------------------------
  function toggleIgPublishDrawer(forceOpen) {
    const drawer = document.getElementById("igPublishDrawer");
    if (!drawer) return;
    const shouldOpen = typeof forceOpen === "boolean" ? forceOpen : drawer.classList.contains("hidden");
    drawer.classList.toggle("hidden", !shouldOpen);
    if (shouldOpen) {
      const capEl = document.getElementById("igPublishCaptionInput");
      if (capEl && !capEl.value.trim()) {
        generateContentStudioCaption({ silent: true });
      }
      renderPublishAccountStatus();
    }
  }

  async function generateContentStudioCaption(opts = {}) {
    const scriptText = (typeof getExportShayariText === "function" ? getExportShayariText() : (document.getElementById("rawInput")?.value || "")).trim();
    if (!scriptText) {
      if (!opts.silent && typeof showErrorToast === "function") showErrorToast("Paste or recite a shayari first.");
      return;
    }
    const preset = document.getElementById("igPublishPresetSelect")?.value || "late_night";
    const emotion = (typeof currentEmotion !== "undefined" && currentEmotion) || "neutral";
    const poet = document.getElementById("poetHandleInput")?.value || "";
    const voiceObj = (typeof allVoices !== "undefined" ? allVoices : []).find(v => v.id === (typeof selectedVoiceId !== "undefined" ? selectedVoiceId : ""));

    try {
      const res = await fetch("/api/content/generate-caption", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          script: scriptText,
          emotion,
          voice_name: voiceObj?.name || "",
          poet_handle: poet,
          preset,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || "Caption generation failed.");

      const capEl = document.getElementById("igPublishCaptionInput");
      const tagsEl = document.getElementById("igPublishHashtagsInput");
      if (capEl) capEl.value = data.caption_body || "";
      if (tagsEl) tagsEl.value = data.hashtags_str || "";
      if (!opts.silent && typeof showFavToast === "function") {
        showFavToast(`✨ Generated ${data.language} caption + ${(data.hashtags || []).length} hashtags!`, true);
      }
    } catch (err) {
      if (!opts.silent && typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  async function submitPublishToInstagram() {
    const btn = document.getElementById("igPublishSubmitBtn");
    const statusBox = document.getElementById("igPublishProgressText");
    const resultCard = document.getElementById("igPublishResultCard");
    if (resultCard) resultCard.classList.add("hidden");

    const mediaType = document.getElementById("igPublishMediaType")?.value || "REELS";
    const caption = (document.getElementById("igPublishCaptionInput")?.value || "").trim();
    const hashtags = (document.getElementById("igPublishHashtagsInput")?.value || "").trim();
    const scheduledFor = (document.getElementById("igPublishScheduleInput")?.value || "").trim();
    const scriptText = (typeof getExportShayariText === "function" ? getExportShayariText() : "").trim();
    const aspect = getSelectedCardAspectRatio();

    if (mediaType === "REELS" && !(typeof currentAudioUrl !== "undefined" && currentAudioUrl)) {
      if (typeof showErrorToast === "function") showErrorToast("Recite the shayari first so voice + BGM audio exists for the Reel.");
      return;
    }

    if (btn) btn.disabled = true;
    if (statusBox) {
      statusBox.textContent = "⏳ 1/3 Rendering canvas & staging to Cloudflare R2...";
      statusBox.classList.remove("hidden");
    }

    try {
      const W = 1080;
      const H = mediaType === "REELS" ? 1920 : (aspect === "4:5" ? 1350 : 1920);
      const offscreen = document.createElement("canvas");
      await renderSocialCardCanvas(offscreen, W, H, mediaType === "REELS" ? "reel" : "card");
      const frameDataUrl = offscreen.toDataURL("image/png");

      if (statusBox) {
        statusBox.textContent = scheduledFor
          ? "🗓️ Saving scheduled post & staging media..."
          : "📤 2/3 Pushing Meta container & polling FINISHED status...";
      }

      const res = await fetch("/api/instagram/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        body: JSON.stringify({
          media_type: mediaType,
          frame_data_url: frameDataUrl,
          audio_url: mediaType === "REELS" ? currentAudioUrl : "",
          aspect_ratio: aspect,
          include_waveform: document.getElementById("reelWaveformToggle")?.checked ?? true,
          accent_color: typeof getActiveAccentHex === "function" ? getActiveAccentHex() : "#9A3412",
          caption,
          hashtags,
          script_text: scriptText,
          title: (scriptText.split("\n")[0] || "Mehfil Kalam").slice(0, 60),
          scheduled_for: scheduledFor,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.detail || `Publish failed (HTTP ${res.status})`);
      }

      if (statusBox) {
        statusBox.textContent = data.mode === "scheduled"
          ? `✅ Scheduled for ${scheduledFor}`
          : `✅ Published live to Instagram!`;
      }

      const viewLink = document.getElementById("igPublishViewLink");
      const waLink = document.getElementById("igPublishWaLink");
      const waCopyBtn = document.getElementById("igPublishCopyWaBtn");
      if (viewLink) {
        viewLink.href = data.permalink || "https://www.instagram.com/mehfilvoicestudio/";
        viewLink.textContent = data.mode === "scheduled" ? "📁 View Staged Media" : "🔗 View on Instagram";
        if (data.mode === "scheduled" && data.media_url) viewLink.href = data.media_url;
      }
      if (waLink) waLink.href = data.whatsapp_share_url || "https://wa.me/";
      if (waCopyBtn) waCopyBtn.dataset.waText = data.whatsapp_status_text || caption;
      if (resultCard) resultCard.classList.remove("hidden");

      await refreshSaasSession();
      if (typeof showFavToast === "function") {
        showFavToast(data.mode === "scheduled" ? "🗓️ Post scheduled & media staged!" : "🚀 Published to Instagram!", true);
      }
    } catch (err) {
      if (statusBox) {
        statusBox.textContent = `⚠️ ${err.message || "Publish failed."}`;
      }
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Publish failed.");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function copyPublishedWhatsAppStatus() {
    const btn = document.getElementById("igPublishCopyWaBtn");
    const txt = btn?.dataset?.waText || "";
    if (!txt) return;
    navigator.clipboard?.writeText(txt).then(() => {
      if (typeof showFavToast === "function") showFavToast("📋 Copied WhatsApp Status / Channel caption!", true);
    }).catch(() => {});
  }

  // Expose cleanly for HTML onclicks & app.js hooks
  window.initSaasStudio = initSaasStudio;
  window.refreshSaasSession = refreshSaasSession;
  window.getSaasAuthHeaders = getAuthHeaders;
  window.shouldApplyFreeWatermark = shouldApplyFreeWatermark;
  window.getSelectedCardAspectRatio = getSelectedCardAspectRatio;
  window.setCardAspectRatio = setCardAspectRatio;
  window.openStarterKalamDialog = openStarterKalamDialog;
  window.closeStarterKalamDialog = closeStarterKalamDialog;
  window.loadStarterKalamIntoStage = loadStarterKalamIntoStage;
  window.openAccountBillingDialog = openAccountBillingDialog;
  window.closeAccountBillingDialog = closeAccountBillingDialog;
  window.setAuthTabMode = setAuthTabMode;
  window.submitStudioAuth = submitStudioAuth;
  window.signInWithGoogle = signInWithGoogle;
  window.signOutStudioAuth = signOutStudioAuth;
  window.toggleLocalDemoPlan = toggleLocalDemoPlan;
  window.setPaymentRegion = setPaymentRegion;
  window.startRazorpayCheckout = startRazorpayCheckout;
  window.startDodoCheckout = startDodoCheckout;
  window.connectMetaInstagramAccount = connectMetaInstagramAccount;
  window.disconnectMetaAccount = disconnectMetaAccount;
  window.toggleIgPublishDrawer = toggleIgPublishDrawer;
  window.generateContentStudioCaption = generateContentStudioCaption;
  window.submitPublishToInstagram = submitPublishToInstagram;
  window.copyPublishedWhatsAppStatus = copyPublishedWhatsAppStatus;
})();
