/* Free-pack ads with one-time tickets (works with any ad network: Monetag, GigaPub, ...).
   The SERVER decides when the ad started, so a script cannot claim instantly.
   Usage (after betting_app.js):
     OLAds.watch(() => show_YOUR_ZONE(), "pearls", "monetag").then(r => alert(r.message || "Reward added"))
   `showAd` must return a Promise that resolves when the ad finished. */
window.OLAds = {
  async _post(path, body) {
    const r = await fetch("/api/bet" + path, { method: "POST", headers: BetApp.headers(), body: JSON.stringify(body || {}) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "Request failed");
    return d;
  },
  async watch(showAd, resource, provider) {
    const t = await this._post("/ads/start");
    const startedAt = Date.now();
    await showAd();
    const wait = Math.max(0, t.wait_seconds * 1000 - (Date.now() - startedAt));
    if (wait) await new Promise(res => setTimeout(res, wait + 300));
    return this._post("/ads/claim", { resource_type: resource || "pearls", provider: provider || "ads", ticket: t.ticket });
  }
};
