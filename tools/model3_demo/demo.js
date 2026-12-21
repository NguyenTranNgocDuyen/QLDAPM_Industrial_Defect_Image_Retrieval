"use strict";

const element = (id) => document.getElementById(id);
const samples = [...document.querySelectorAll("[data-sample]")];
const upload = element("image-file");
const scope = element("scope");
scope.addEventListener("change", () => clearResults("Bấm Kiểm tra ảnh để chạy phạm vi vừa chọn."));
const analyze = element("analyze");
const swapCount = element("swap-count");
const randomize = element("randomize");
const preview = element("preview");
const showSource = element("show-source");
const showSlots = element("show-slots");
const showOverlay = element("show-overlay");
const showUnread = element("show-unread");
const unreadKey = element("unread-key");
const defaultSample = samples[0].dataset.sample;
const sampleUrl = (sample) => `/demo/samples/${sample}.png`;
const maxSize = 25 * 1024 * 1024;

let loaded = { url: sampleUrl(defaultSample), file: null, answer: null };
let overlayUrl = "";
let slotsUrl = "";
let unreadKeys = null;
let activity = "";
let ready = false;

function updateControls() {
  const busy = activity !== "";
  analyze.disabled = busy || !ready;
  analyze.textContent = activity === "analyze" ? "Đang kiểm tra…" : "Kiểm tra ảnh";
  randomize.textContent = activity === "randomize" ? "Đang tạo ảnh…" : "Đổi phím ngẫu nhiên";
  randomize.disabled = busy;
  swapCount.disabled = busy;
  upload.disabled = busy;
  scope.disabled = busy;
  for (const button of samples) button.disabled = busy;
}

function error(message = "") {
  element("error").textContent = message;
  element("error").hidden = !message;
}

function status(message, tone = "") {
  const target = element("outcome");
  target.textContent = message;
  target.dataset.tone = tone;
}

function showImage(view) {
  const urls = { source: loaded.url, slots: slotsUrl, overlay: overlayUrl };
  const alts = {
    source: "Ảnh gốc của bàn phím",
    slots: "Ảnh bàn phím khoanh màu theo trạng thái từng ô",
    overlay: "Ảnh bàn phím đã khoanh các phím sai",
  };
  const current = view === "unread" && unreadKeys !== null ? view : urls[view] ? view : "source";
  element("image-surface").hidden = current === "unread";
  element("unread-panel").hidden = current !== "unread";
  if (current === "unread") {
    renderUnreadKey();
  } else {
    preview.src = urls[current];
    preview.alt = alts[current];
  }
  for (const [name, button] of Object.entries({
    source: showSource, slots: showSlots, overlay: showOverlay, unread: showUnread,
  })) {
    button.setAttribute("aria-pressed", String(name === current));
  }
  showSlots.disabled = !slotsUrl;
  showOverlay.disabled = !overlayUrl;
  showUnread.disabled = unreadKeys === null;
}

function renderUnreadKey() {
  const key = unreadKeys?.[unreadKey.value];
  const stageNames = {
    crop: "Ảnh xám cắt từ ô phím",
    filtered: "Sau làm mượt và chỉnh gamma",
    mask: "Mặt nạ nét từ ảnh xám",
    filtered_mask: "Mặt nạ nét sau lọc",
    local: "Sau lọc nền cục bộ",
    local_mask: "Mặt nạ sau lọc nền cục bộ",
    contrast: "Sau tăng tương phản CLAHE",
    glyph: "Nét tách từ ảnh xám",
    contrast_glyph: "Nét tách sau tăng tương phản",
  };
  element("unread-picker").hidden = !key;
  element("unread-empty").hidden = !!key;
  element("unread-unavailable").hidden = !key || key.views.length > 0;
  const figures = (key?.views ?? []).map(({ stage, url }) => {
    const figure = document.createElement("figure");
    const image = document.createElement("img");
    const caption = document.createElement("figcaption");
    caption.textContent = stageNames[stage];
    image.src = url;
    image.alt = stageNames[stage] + " · Ô " + key.keyLabel;
    figure.append(caption, image);
    return figure;
  });
  element("unread-views").replaceChildren(...figures);
}

function clearResults(message) {
  overlayUrl = "";
  slotsUrl = "";
  unreadKeys = null;
  showUnread.textContent = "Ô vàng";
  unreadKey.replaceChildren();
  element("unread-views").replaceChildren();
  showImage("source");
  status(message);
  for (const id of ["wrong-count", "located-count", "checked-count", "elapsed"]) element(id).textContent = "—";
  for (const id of ["reasons", "quality-warnings", "defects", "raw", "answer-score", "legend-case", "key-map"]) {
    element(id).hidden = true;
  }
  element("raw").open = false;
}

function loadImage(url, name, file = null, answer = null) {
  if (loaded.file) URL.revokeObjectURL(loaded.url);
  loaded = { url, file, answer };
  element("image-name").textContent = name;
  const answerPanel = element("random-answer");
  answerPanel.hidden = answer === null;
  answerPanel.open = false;
  if (answer) {
    element("answer-letters").textContent = Object.entries(answer)
      .filter(([first, second]) => first < second)
      .sort(([first], [other]) => first.localeCompare(other))
      .map(([first, second]) => `${first} ↔ ${second}`)
      .join(" · ");
  }
  error();
  clearResults("Ảnh đã sẵn sàng.");
}

for (const button of samples) {
  button.addEventListener("click", () => {
    for (const other of samples) other.setAttribute("aria-pressed", String(button === other));
    upload.value = "";
    if (button.dataset.sample === "four-rows") scope.value = "53";
    if (button.dataset.sample === "function-row") scope.value = "66";
    loadImage(sampleUrl(button.dataset.sample), button.querySelector("span").textContent);
  });
}

randomize.addEventListener("click", async () => {
  if (!swapCount.reportValidity()) return;
  const pairs = swapCount.valueAsNumber;
  activity = "randomize";
  updateControls();
  error();
  try {
    const response = await fetch("/demo/random", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pairs }),
    });
    const sample = await response.json();
    if (!response.ok) throw new Error(sample.error || "Không tạo được ảnh ngẫu nhiên.");
    const pixels = Uint8Array.from(atob(sample.imageBase64), (character) => character.charCodeAt(0));
    const file = new Blob([pixels], { type: "image/png" });
    for (const button of samples) button.setAttribute("aria-pressed", "false");
    upload.value = "";
    loadImage(URL.createObjectURL(file), `Ảnh ngẫu nhiên · ${pairs} cặp`, file, sample.answer);
  } catch (failure) {
    error(failure instanceof TypeError ? "Không kết nối được worker." : failure.message);
  } finally {
    activity = "";
    updateControls();
  }
});

upload.addEventListener("change", () => {
  const file = upload.files[0];
  if (!file) return;
  if (file.size <= 0 || file.size > maxSize) {
    error("Chọn một ảnh có dung lượng lớn hơn 0 và không quá 25 MB.");
    upload.value = "";
    return;
  }
  if (!/\.(jpe?g|png|webp)$/i.test(file.name) && !["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    error("Chọn tệp JPG, PNG hoặc WebP.");
    upload.value = "";
    return;
  }
  for (const button of samples) button.setAttribute("aria-pressed", "false");
  loadImage(URL.createObjectURL(file), file.name, file);
});

showSource.addEventListener("click", () => showImage("source"));
showSlots.addEventListener("click", () => showImage("slots"));
showOverlay.addEventListener("click", () => showImage("overlay"));
showUnread.addEventListener("click", () => showImage("unread"));
unreadKey.addEventListener("change", renderUnreadKey);

function renderList(id, values, createItem) {
  const list = element(id);
  list.replaceChildren(...values.map(createItem));
  list.hidden = values.length === 0;
}

function renderKeyMap(slots) {
  if (!slots.length) return;
  const states = {
    read: ["✓", "Đọc đúng vị trí"],
    unread: ["?", "Tìm được ô, chưa xác nhận chữ"],
    wrong_keycap: ["×", "Lắp sai"],
    unmatched: ["–", "Chưa tìm được ô"],
  };
  const byLabel = new Map(slots.map((slot) => [slot.keyLabel, slot]));
  const full = slots.length >= 53;
  element("key-map-rows").classList.toggle("full-block", full);
  const layout = full ? [
    ["Grave", ..."1234567890-=", "Backspace"], ["Tab", ..."QWERTYUIOP[]", "Backslash"],
    ["Caps Lock", ..."ASDFGHJKL;'", "Enter"], ["Left Shift", ..."ZXCVBNM,./", "Right Shift"],
  ] : ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"];
  if (slots.length === 66) {
    layout.unshift(["Esc", ...Array.from({ length: 12 }, (_, index) => "F" + (index + 1))]);
  }
  const rows = layout.map((letters) => {
    const row = document.createElement("ul");
    row.className = "key-map-row";
    for (const letter of letters) {
      const slot = byLabel.get(letter);
      const state = slot?.state ?? "unmatched";
      const [symbol, name] = states[state];
      const text = state === "wrong_keycap" ? `${letter}→${slot.observedKeyLabel}` : letter;
      const key = document.createElement("li");
      key.dataset.state = state;
      key.title = state === "wrong_keycap" ? `Ô ${letter} đọc được ${slot.observedKeyLabel}` : `Ô ${letter} · ${name}`;
      key.setAttribute("aria-label", key.title);
      key.textContent = `${text} ${symbol}`;
      row.append(key);
    }
    return row;
  });
  element("key-map-rows").replaceChildren(...rows);
  element("key-map").hidden = false;
}

function render(result) {
  const defects = result.defects.filter((item) => item.type === "wrong_keycap");
  const position = result.keyboard.positionCheck;
  const requiresReview = result.summary.needsReview;
  if (defects.length) {
    const suffix = requiresReview ? " · Còn phím cần xem lại" : "";
    status(`Phát hiện ${defects.length} phím lắp sai${suffix}`, "warn");
  } else if (requiresReview) {
    status("Cần kiểm tra lại", "warn");
  } else {
    status("Không phát hiện phím lắp sai", "good");
  }
  element("wrong-count").textContent = String(defects.length);
  const slots = position.slots ?? [];
  const located = slots.filter(({ state }) => state !== "unmatched").length;
  element("located-count").textContent = slots.length ? `${located}/${slots.length}` : "—";
  element("checked-count").textContent = `${position.checkedKeys}/${slots.length || scope.value}`;
  renderKeyMap(slots);
  const legendCase = { upper: "In hoa", lower: "In thường", uncertain: "Chưa xác định" }[position.legendCase];
  element("legend-case").textContent = legendCase ? `Kiểu chữ · ${legendCase}` : "";
  element("legend-case").hidden = !legendCase;
  element("elapsed").textContent = `${(result.processing.totalMs / 1000).toLocaleString("vi-VN", {
    maximumFractionDigits: 2,
  })} s`;

  renderList("reasons", result.summary.reasons, (reason) => {
    const item = document.createElement("li");
    item.textContent = reason;
    return item;
  });
  renderList("quality-warnings", result.keyboard.quality.warnings ?? [], (warning) => {
    const item = document.createElement("li");
    item.textContent = warning;
    return item;
  });
  renderList("defects", defects, (defect) => {
    const item = document.createElement("li");
    const label = document.createElement("strong");
    label.textContent = `Ô ${defect.keyLabel} → ${defect.observedKeyLabel}`;
    const note = document.createElement("small");
    note.textContent = `Điểm OCR ${Math.round(defect.confidence * 100)}%`;
    item.append(label, note);
    return item;
  });
  if (loaded.answer) {
    const expected = Object.keys(loaded.answer).length;
    const matched = defects.filter(({ keyLabel, observedKeyLabel }) => loaded.answer[keyLabel] === observedKeyLabel).length;
    const score = element("answer-score");
    score.textContent = `Khớp đáp án ${matched}/${expected} ô · Bỏ sót ${expected - matched} · Báo sai ${defects.length - matched}`;
    score.hidden = false;
  }

  overlayUrl = result.assets.annotatedImage || "";
  slotsUrl = result.assets.keyPositionDebugImage || "";
  const cropsByKey = new Map((result.assets.unreadKeyCrops ?? []).map(({ keyLabel, views }) => [keyLabel, views]));
  unreadKeys = slots.filter(({ state }) => state === "unread").map(({ keyLabel }) => ({
    keyLabel,
    views: cropsByKey.get(keyLabel) ?? [],
  }));
  showUnread.textContent = "Ô vàng (" + unreadKeys.length + ")";
  unreadKey.replaceChildren(...unreadKeys.map(({ keyLabel }, index) => new Option("Ô " + keyLabel, index)));
  showImage(slotsUrl ? "slots" : defects.length ? "overlay" : "source");
  element("json").textContent = JSON.stringify(result, null, 2);
  element("raw").hidden = false;
}

analyze.addEventListener("click", async () => {
  activity = "analyze";
  updateControls();
  error();
  clearResults("Đang ghép vị trí phím và đọc ký tự…");
  try {
    let image = loaded.file;
    if (!image) {
      const sample = await fetch(loaded.url);
      if (!sample.ok) throw new Error("Không tải được ảnh kiểm thử.");
      image = await sample.blob();
    }
    const response = await fetch("/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream", "X-Keyboard-Scope": scope.value },
      body: image,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(response.status === 422 ? (result.message || result.error) : "Worker không xử lý được ảnh.");
    render(result);
  } catch (failure) {
    clearResults("Chưa có kết quả.");
    error(failure instanceof TypeError ? "Không kết nối được worker. Kiểm tra cửa sổ demo còn mở." : failure.message);
  } finally {
    activity = "";
    updateControls();
  }
});

async function checkWorker() {
  const label = element("worker-state");
  try {
    const response = await fetch("/health");
    if (!response.ok) throw new Error("Không kết nối được worker.");
    const state = await response.json();
    ready = state.models.keyPosition?.ocr === "ready";
  } catch {
    ready = false;
  }
  label.textContent = ready ? "● EasyOCR sẵn sàng" : "Worker chưa sẵn sàng";
  label.dataset.ready = String(ready);
  updateControls();
}

checkWorker();
