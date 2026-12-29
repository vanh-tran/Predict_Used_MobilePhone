// The only part that talks to the local G17 server.
const SERVER = "http://127.0.0.1:8600";

async function call(path, ids) {
  const { model, date } = await chrome.storage.local.get(["model", "date"]);
  const url = new URL(SERVER + path);
  if (ids) url.searchParams.set("ids", ids.join(","));
  if (model) url.searchParams.set("model", model);
  if (date) url.searchParams.set("date", date);
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(25000) });
    if (!response.ok) return { ok: false, down: false };
    return { ok: true, data: await response.json() };
  } catch (error) {
    // Slow is not the same as not running.
    return { ok: false, down: error.name !== "TimeoutError" };
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const isId = (id) => /^[0-9]{1,12}$/.test(id);
  if (message.type === "score" && message.ids.every(isId)) {
    call("/score", message.ids.slice(0, 30)).then(sendResponse);
  } else if (message.type === "ad" && isId(message.id)) {
    call(`/ad/${message.id}`).then(sendResponse);
  } else {
    return false;
  }
  return true;
});
