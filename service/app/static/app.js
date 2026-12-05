(() => {
  // Copy buttons
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-copy]");
    if (!btn) return;
    const text = btn.getAttribute("data-copy");
    if (!text || !navigator.clipboard) return;
    navigator.clipboard.writeText(text).then(() => {
      const orig = btn.textContent;
      btn.textContent = "已复制";
      setTimeout(() => { btn.textContent = orig; }, 1200);
    });
  });

  // Live autocomplete on search box
  const input = document.getElementById("search-q");
  const prov = document.getElementById("search-province");
  const box = document.getElementById("suggest-box");
  if (!input || !box) return;

  let timer = null;
  const hide = () => { box.hidden = true; box.innerHTML = ""; };

  const escapeHtml = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { hide(); return; }
    timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ q, limit: "8" });
        if (prov && prov.value) params.set("province", prov.value);
        const resp = await fetch(`/v1/suggest?${params.toString()}`);
        if (!resp.ok) { hide(); return; }
        const data = await resp.json();
        if (!data.items || data.items.length === 0) { hide(); return; }
        box.innerHTML = data.items.map((item) => {
          const hit = item.matched_name !== item.name ? ` (${escapeHtml(item.matched_name)})` : "";
          return `<div class="suggest-item" data-val="${escapeHtml(item.matched_name)}" data-id="${escapeHtml(item.id)}">` +
            `<span><strong>${escapeHtml(item.name)}</strong><span class="muted">${hit}</span></span>` +
            `<span class="suggest-sub">${escapeHtml(item.province)} · ${escapeHtml(item.id)}</span>` +
            `</div>`;
        }).join("");
        box.hidden = false;
      } catch (_) {
        hide();
      }
    }, 180);
  });

  box.addEventListener("mousedown", (e) => {
    const item = e.target.closest(".suggest-item");
    if (!item) return;
    e.preventDefault();
    input.value = item.getAttribute("data-val") || "";
    hide();
    input.form.submit();
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-input-wrap")) hide();
  });
})();
