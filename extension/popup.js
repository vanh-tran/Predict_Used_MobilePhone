const SERVER = "http://127.0.0.1:8600";
const APP = "http://127.0.0.1:8501";
const model = document.getElementById("model");
const date = document.getElementById("date");
const status = document.getElementById("status");

// en-CA writes dates as YYYY-MM-DD.
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Ho_Chi_Minh" }).format(new Date());

function show(text, error = false) {
  status.textContent = text;
  status.classList.toggle("error", error);
}

async function serverRuns() {
  try {
    const response = await fetch(`${SERVER}/health`, { signal: AbortSignal.timeout(3000) });
    return response.ok;
  } catch {
    return false;
  }
}

async function check(success) {
  if (await serverRuns()) show(success);
  else show("Chưa chạy máy chủ G17 (python run_g17.py)", true);
}

chrome.storage.local.get(["model", "date"]).then((saved) => {
  if (saved.model) model.value = saved.model;
  date.value = saved.date || today();
  check("");
});

document.getElementById("save").addEventListener("click", async () => {
  if (!date.value) date.value = today();
  // Today is stored as empty, so tomorrow the price is for tomorrow.
  await chrome.storage.local.set({
    model: model.value,
    date: date.value === today() ? "" : date.value,
    stamp: Date.now(), // open tabs recalculate even when nothing changed
  });
  check("Đã lưu. Các trang Chợ Tốt đang tính lại.");
});

document.getElementById("full").addEventListener("click", (event) => {
  event.preventDefault();
  chrome.tabs.create({ url: APP });
});

document.getElementById("close").addEventListener("click", () => window.close());
