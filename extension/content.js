// Puts G17's verdict on Chợ Tốt phone pages. Every change is made by reconcile(), which
// compares the page with what it should look like, so it can run again at any time.
// Text from Chợ Tốt or the server only goes in through textContent and attributes.
(() => {
  const HIDDEN = "data-g17-hidden";
  const PRICE = /^(\d{1,3}(\.\d{3})+\s*đ|Thỏa thuận)$/;
  const PRICE_LABEL = /^(Rẻ hơn|Giá tốt|Giá rẻ|Giá hời|Giá hợp lý|Hợp lý|Giá cao|Cao hơn|Đắt hơn|Ngang giá)$/;
  const MARKET_TITLE = "Khoảng giá thị trường";
  const OURS = ".g17-box, .g17-badge";
  const RETRY_MS = 10000;

  const cache = new Map(); // key -> { data, at, tries }
  const pending = new Set();
  let generation = 0; // goes up when the settings change
  let downUntil = 0; // server not running: leave the page alone until then
  let timer = null;

  // ---------- data ----------

  const key = (kind, id) => `${generation}:${kind}:${id}`;

  function cached(kind, id) {
    const entry = cache.get(key(kind, id));
    return entry && entry.data;
  }

  // "No data" may only mean Chợ Tốt was slow, so ask again twice.
  function wanted(kind, id) {
    const k = key(kind, id);
    if (pending.has(k)) return false;
    const entry = cache.get(k);
    if (!entry) return true;
    return entry.data.status !== "ok" && entry.tries < 3 && Date.now() - entry.at > 30000;
  }

  async function request(kind, ids) {
    const sent = generation;
    const keys = ids.map((id) => key(kind, id));
    keys.forEach((k) => pending.add(k));
    let reply;
    try {
      reply = await chrome.runtime.sendMessage(
        kind === "ad" ? { type: "ad", id: ids[0] } : { type: "score", ids });
    } catch (error) {
      reply = null; // the extension was reloaded or removed
    }
    keys.forEach((k) => pending.delete(k));
    if (sent !== generation) return;
    if (reply && !reply.ok && reply.down) {
      downUntil = Date.now() + RETRY_MS;
      cache.clear();
    } else {
      ids.forEach((id, i) => {
        const data = reply?.ok && (kind === "ad" ? reply.data : reply.data[id]);
        const tries = (cache.get(keys[i])?.tries || 0) + 1;
        cache.set(keys[i], { data: data || { status: "nodata" }, at: Date.now(), tries });
      });
    }
    schedule();
  }

  // ---------- small helpers ----------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  const million = (value, digits) =>
    (value / 1e6).toLocaleString("vi-VN", { maximumFractionDigits: digits, minimumFractionDigits: digits });
  const barPrice = (value) => `${(value / 1e6).toFixed(2)} tr`;
  const markerPrice = (value) => `${Number((value / 1e6).toFixed(2))} tr`;
  const dong = (value) => `${value.toLocaleString("de-DE")} đ`;
  const signed = (value) => (value > 0 ? `+${value}%` : `${value}%`);
  const NAMES = { bargain: "Giá hời", fair: "Giá hợp lý", over: "Giá cao" };

  const own = (node) => node.closest(OURS) !== null;

  // Elements without children whose whole text matches, outside our own.
  function leaves(root, pattern) {
    return [...root.querySelectorAll("*")].filter(
      (node) => node.children.length === 0 && pattern.test(node.textContent.trim()) && !own(node));
  }

  // Chợ Tốt's "Rẻ hơn" / "Giá tốt" chips inside root, with their wrappers. The chip holds an
  // arrow icon beside the text, so it is found by its text, not as a childless element.
  function priceLabels(root) {
    const chips = [...root.querySelectorAll("*")].filter(
      (node) => PRICE_LABEL.test(node.textContent.trim()) && !own(node));
    return chips.map((node) => {
      while (node.parentElement !== root &&
             node.parentElement.textContent.trim() === node.textContent.trim()) {
        node = node.parentElement;
      }
      return node;
    });
  }

  // ---------- ad page ----------

  function mainPrice(title) {
    let node = title;
    for (let depth = 0; node && node !== document.body && depth < 8; depth++, node = node.parentElement) {
      const found = leaves(node, PRICE)[0];
      if (found) return found;
    }
    return null;
  }

  function marketBoxes(title, price) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const boxes = [];
    for (let text = walker.nextNode(); text; text = walker.nextNode()) {
      if (text.nodeValue.trim() !== MARKET_TITLE) continue;
      let node = text.parentElement;
      if (node.closest(`${OURS}, script, noscript`)) continue;
      // Climb to the whole box: stop before the ancestor that also holds the title or price.
      for (let depth = 0; depth < 6; depth++) {
        const parent = node.parentElement;
        if (!parent || parent === document.body || (title && parent.contains(title)) ||
            (price && parent.contains(price))) break;
        node = parent;
      }
      boxes.push(node);
    }
    return boxes;
  }

  function bar(data) {
    const start = 0.6 * data.predicted;
    const width = 0.75 * data.predicted; // the axis ends at 1.35 x predicted
    const at = (value) => Math.min(100, Math.max(0, (100 * (value - start)) / width));
    const wrap = el("div", "g17-right");

    const markers = el("div", "g17-markers");
    const marker = el("span", "g17-marker", markerPrice(data.price));
    const position = at(data.price);
    marker.style.left = `${position}%`;
    // Keep the label inside the bar, with its tip on the price.
    marker.style.setProperty("--g17-shift", `${position}%`);
    markers.append(marker);

    const segments = el("div", "g17-bar");
    const edges = [0, at(data.low), at(data.high), 100];
    ["bargain", "fair", "over"].forEach((name, i) => {
      const part = el("span", `g17-seg g17-seg-${name}`, data.count ? `${data.shares[name]}%` : "");
      part.style.width = `${edges[i + 1] - edges[i]}%`;
      segments.append(part);
    });

    const limits = el("div", "g17-limits");
    [data.low, data.high].forEach((value, i) => {
      const label = el("span", "", barPrice(value));
      label.style.left = `${edges[i + 1]}%`;
      limits.append(label);
    });
    wrap.append(markers, segments, limits);
    return wrap;
  }

  function similarCards(data) {
    const row = el("div", "g17-cards");
    for (const ad of data.similar) {
      if (!String(ad.url).startsWith("https://www.chotot.com/")) continue;
      const card = el("a", "g17-card");
      card.href = ad.url;
      const image = el("img");
      if (String(ad.image).startsWith("https://")) image.src = ad.image;
      image.alt = "";
      card.append(image, el("span", "g17-card-price", dong(ad.price)),
                  el("span", "g17-card-region", ad.region));
      row.append(card);
    }
    return row;
  }

  function fillBox(box, data) {
    const top = el("div", "g17-top");
    const left = el("div", "g17-left");
    const heading = el("div", "g17-title", "Khoảng giá hợp lý");
    heading.append(el("span", "g17-chip", "G17"));
    left.append(heading);
    top.append(left);
    box.replaceChildren(top);
    if (data.status !== "ok") {
      left.append(el("div", "g17-sub", "Chưa đủ dữ liệu"));
      return;
    }
    const gap = data.gap_pct;
    const verdict = {
      bargain: `Giá hời · rẻ hơn dự đoán ${Math.abs(gap)}%`,
      fair: `Giá hợp lý · ${signed(gap)} so với dự đoán`,
      over: `Giá cao · đắt hơn dự đoán ${gap}%`,
    }[data.verdict];
    left.append(el("div", "g17-sub", `Mô hình dự đoán: ${million(data.predicted, 2)} tr`));
    if (data.count) left.append(el("div", "g17-sub", "% trên thanh: tỉ lệ tin tương tự"));
    left.append(el("div", `g17-verdict g17-${data.verdict}`, verdict));
    top.append(bar(data));

    const similar = el("div", "g17-simhead");
    similar.append(el("b", "", "Sản phẩm tương tự"),
                   el("span", "", ` · ${data.count.toLocaleString("vi-VN")} tin trong ${data.days} ngày`));
    box.append(similar, similarCards(data));
  }

  function reconcileAd(id, hide) {
    let box = document.querySelector(".g17-box");
    if (box && box.dataset.g17Id !== id) {
      box.remove(); // left over from the previous ad
      box = null;
    }
    const data = cached("ad", id);
    if (wanted("ad", id)) request("ad", [id]);
    if (!data && !box) return;

    const title = document.querySelector("h1");
    const price = title && mainPrice(title);
    const theirs = marketBoxes(title, price);
    if (!title && !theirs.length) return;

    if (!box) {
      box = el("div", "g17-box");
      box.dataset.g17Id = id;
    }
    const signature = data && `${generation}:${JSON.stringify(data)}`;
    if (data && box.g17Signature !== signature) {
      fillBox(box, data);
      box.g17Signature = signature;
    }

    if (theirs.length) {
      if (box.nextElementSibling !== theirs[0]) theirs[0].before(box);
      theirs.forEach((node) => hide.add(node));
    } else {
      // Under the price row (price and its label), or under the title when there is no price.
      const anchor = price ? price.parentElement : title.parentElement;
      if (box.previousElementSibling !== anchor) anchor.after(box);
    }
    if (price) priceLabels(price.parentElement).forEach((node) => hide.add(node));
  }

  // ---------- list page ----------

  function adId(link) {
    const match = /^\/(?:[^/]+\/)*mua-ban-dien-thoai[^/]*\/(\d{6,})\.htm$/.exec(link.pathname);
    return link.hostname === location.hostname && match ? match[1] : null;
  }

  // The row the price sits in, so the badge goes beside it; otherwise under the price.
  function placeBadge(card, price, badge) {
    let node = price;
    for (let depth = 0; depth < 2 && node.parentElement !== card; depth++) {
      node = node.parentElement;
      const style = getComputedStyle(node);
      if (style.display.endsWith("flex") && style.flexDirection === "row") {
        node.setAttribute("data-g17-row", "");
        node.append(badge);
        return;
      }
    }
    price.after(badge);
  }

  function badgeText(data) {
    if (data.status !== "ok") return "G17 · Chưa đủ dữ liệu";
    return `G17 · ${NAMES[data.verdict]} ${signed(data.gap_pct)} · dự đoán ${million(data.predicted, 1)}tr`;
  }

  function reconcileList(hide) {
    const missing = new Set();
    const kept = new Set();
    for (const card of document.querySelectorAll('a[href*=".htm"]')) {
      const id = adId(card);
      if (!id || own(card)) continue;
      const price = leaves(card, PRICE)[0];
      if (!price) continue;
      let badge = card.querySelector(".g17-badge");
      if (badge && badge.dataset.g17Id !== id) {
        badge.remove(); // the page reused this card for another ad
        badge = null;
      }
      const data = cached("score", id);
      if (wanted("score", id)) missing.add(id);
      if (!data && !badge) continue;
      if (!badge) {
        badge = el("span", "g17-badge");
        badge.dataset.g17Id = id;
        placeBadge(card, price, badge);
      }
      if (data) {
        const name = `g17-badge g17-badge-${data.status === "ok" ? data.verdict : "nodata"}`;
        if (badge.className !== name) badge.className = name;
        if (badge.textContent !== badgeText(data)) badge.textContent = badgeText(data);
      }
      kept.add(badge);
      priceLabels(card).forEach((node) => hide.add(node));
    }
    for (const badge of document.querySelectorAll(".g17-badge")) {
      if (!kept.has(badge)) badge.remove();
    }
    const ids = [...missing];
    for (let i = 0; i < ids.length; i += 10) request("score", ids.slice(i, i + 10));
  }

  // ---------- page ----------

  function syncHidden(hide) {
    for (const node of document.querySelectorAll(`[${HIDDEN}]`)) {
      if (!hide.has(node)) node.removeAttribute(HIDDEN);
    }
    for (const node of hide) {
      if (!node.hasAttribute(HIDDEN)) node.setAttribute(HIDDEN, "");
    }
  }

  function removeOurs() {
    document.querySelectorAll(OURS).forEach((node) => node.remove());
    document.querySelectorAll("[data-g17-row]").forEach((node) => node.removeAttribute("data-g17-row"));
  }

  function reconcile() {
    timer = null;
    if (!chrome.runtime?.id) return; // extension reloaded: a new copy takes over
    const hide = new Set();
    const phones = /^\/(?:[^/]+\/)?mua-ban-dien-thoai/.test(location.pathname);
    const ad = /\/(\d{6,})\.htm$/.exec(location.pathname);
    if (!phones || Date.now() < downUntil) {
      removeOurs();
    } else if (ad) {
      document.querySelectorAll(".g17-badge").forEach((node) => node.remove());
      reconcileAd(ad[1], hide);
    } else {
      document.querySelector(".g17-box")?.remove();
      reconcileList(hide);
    }
    syncHidden(hide);
  }

  function schedule() {
    if (timer === null) timer = setTimeout(reconcile, 150);
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local") return;
    // Old results stay on screen until the new ones arrive.
    generation += 1;
    cache.clear();
    pending.clear();
    downUntil = 0;
    schedule();
  });

  // Chợ Tốt bug: once the ad's column is taller than theirs, one of their hint bubbles
  // ("Trả giá") can re-position itself forever after a big scroll jump and freeze the tab.
  // It closes on an outside click, so close it as soon as it shows. This cannot wait for
  // reconcile(): the freeze starts before any timer runs.
  const clicks = new WeakMap();
  function closeBubbles() {
    if (!document.querySelector(".g17-box")) return;
    for (const bubble of document.querySelectorAll('[data-clad="Tooltip"]')) {
      const count = clicks.get(bubble) || 0;
      if (count >= 20) continue;
      clicks.set(bubble, count + 1);
      document.body.click();
    }
  }

  new MutationObserver(() => {
    closeBubbles();
    schedule();
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
  setInterval(schedule, 1000); // the address can change before the page does
  schedule();
})();
