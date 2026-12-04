/* 宝石切磨鉴证台 · facets */
(function () {
  GF.bindPage({
    active: 'facets',
    apiBase: '/api/facets',
    preferredKeys: ['id', 'facet_no', 'stone_no', 'face_count', 'status', 'note'],
    formMap: {
      face_count: (v) => Number(v),
    },
    afterRefresh: async () => {
      const host = document.getElementById("facet-chips");
      if (!host) return;
      try {
        const data = await GF.api("GET", "/api/facets");
        GF.renderChips(host, data.items || []);
      } catch (ex) { GF.flash(String(ex.message || ex), true); }
    },
  });
  const graft = async () => {
    const host = document.getElementById("facet-chips");
    if (!host) return;
    try {
      const data = await GF.api("GET", "/api/facets");
      GF.renderChips(host, data.items || []);
    } catch (ex) { GF.flash(String(ex.message || ex), true); }
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", graft);
  else graft();
})();
