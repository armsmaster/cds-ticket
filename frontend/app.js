"use strict";
const $ = id => document.getElementById(id);
const icon = name => '<svg aria-hidden="true"><use href="#' + name + '"/></svg>';
const escapeText = value => String(value).replace(/[&<>"']/g, c =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const date = iso => iso.split("-").reverse().join(".");
function money(raw) {
  const [integer, cents] = String(raw).split(".");
  return integer.replace(/\B(?=(\d{3})+(?!\d))/g, " ").replace("-", "−") + "," + (cents || "00");
}
function rate(raw, shift) {
  const [integer, fraction = ""] = raw.replace("-", "").split(".");
  const whole = (integer + fraction.padEnd(shift,"0").slice(0, shift)).replace(/^0+(?=\d)/, "");
  const tail = fraction.slice(shift).replace(/0+$/, "");
  return (raw.startsWith("-") ? "−" : "") + whole + (tail ? "," + tail : "");
}
// Decimal strings keep the terminal quote exact even beyond Number precision.
function spreadBps(raw) {
  const [whole, fraction = ""] = raw.split(".");
  const digits = fraction.padEnd(10, "0");
  const rounded = BigInt(whole + digits.slice(0, 9)) + BigInt(digits[9] >= "5");
  const scaled = rounded.toString().padStart(6, "0");
  return scaled.slice(0, -5) + "," + scaled.slice(-5).replace(/0$/, "");
}
const download = id => "/api/tickets/" + id + "/download";
let file, preview, archive, offset = 0, searchId = 0, busy = false;
let selected = new Set();

async function api(path, data) {
  const res = await fetch("/api/" + path, data ? {
    method:"POST", body:data, headers:{"X-CDS-Request":"1"}
  } : {});
  if (!res.ok) {
    const info = await res.json().catch(() => ({}));
    throw Error(info.error || "Сервис временно недоступен. Повторите запрос.");
  }
  return res.json();
}
function notice(message = "") {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}
function showError(error) {
  notice(error instanceof TypeError ? "Проверьте соединение с сервером и повторите запрос." : error.message);
}
function lock(state) {
  busy = state;
  for (const id of ["drop","clear","portfolio","dealer","fileInput"]) $(id).disabled = state;
  document.querySelectorAll("#previewTable input").forEach(el => el.disabled = state);
  updateButton();
}
function report() {
  const form = new FormData();
  form.append("file", file);
  return form;
}
function clearFile() {
  $("fileInput").value = "";
  $("importBox").classList.remove("ready");
  $("drop").hidden = false;
  $("loaded").hidden = $("review").hidden = true;
  $("previewTable").replaceChildren();
  $("issues").replaceChildren();
  file = preview = null;
  selected.clear();
  notice();
}
async function loadFile(nextFile) {
  if (!nextFile || busy) return;
  clearFile();
  $("success").hidden = true;
  if (!nextFile.name.toLowerCase().endsWith(".xml")) return notice("Выберите файл XML.");
  if (nextFile.size > 20 * 1024 * 1024) return notice("Допустимый размер XML — до 20 МБ.");
  file = nextFile;
  $("drop").hidden = true;
  $("importBox").classList.add("ready");
  $("loaded").hidden = false;
  $("fileName").textContent = file.name;
  $("fileDesc").textContent = "Проверяем сделки…";
  lock(true);
  try {
    preview = await api("preview", report());
    const fresh = preview.items.filter(i => i.status === "new");
    selected = new Set(fresh.map(i => i.trade.clearing));
    $("found").textContent = preview.items.length + preview.errors.length;
    $("fileDesc").textContent = "Новых сделок — " + fresh.length + " · С ошибками — " + preview.errors.length;
    $("issues").replaceChildren();
    for (const e of preview.errors) {
      const p = document.createElement("p");
      p.textContent = (e.clearing ? "Клиринг " + e.clearing : "Сделка " + e.row) + ". " + e.message;
      $("issues").append(p);
    }
    if (preview.items.some(i => i.status === "conflict")) {
      const p = document.createElement("p");
      p.textContent = "У части сделок изменились параметры. Сохранённые тикеты останутся без изменений.";
      $("issues").prepend(p);
    }
    table("previewTable", preview.items, true);
    $("review").hidden = false;
  } catch (e) { clearFile(); showError(e); }
  finally { lock(false); }
}
function updateButton() {
  $("issue").disabled = busy || !selected.size;
  $("issue").querySelector("span").textContent = busy ? "Обработка…" :
    selected.size ? "Создать тикеты (" + selected.size + ")" : "Создать тикеты";
  const all = $("all");
  if (all) {
    const total = document.querySelectorAll("#previewTable [data-select]").length;
    all.checked = total > 0 && selected.size === total;
    all.indeterminate = selected.size > 0 && selected.size < total;
    all.disabled = busy || !total;
  }
}
async function issue() {
  if (busy || !selected.size) return;
  for (const id of ["portfolio","dealer"]) {
    if (!$(id).value.trim()) {
      $(id).focus();
      return notice(id === "portfolio" ? "Укажите портфель." : "Укажите дилера.");
    }
  }
  lock(true);
  notice();
  try {
    const form = report();
    for (const key of selected) form.append("clearing", key);
    form.append("sha256", preview.sha256);
    for (const field of ["portfolio","dealer"]) form.append(field, $(field).value.trim());
    const {items} = await api("issue", form);
    const single = items.length === 1;
    $("result").textContent = single ? "Тикет № " + items[0].number + " готов" : "Готово тикетов — " + items.length;
    $("bundle").href = single ? download(items[0].id) : "/api/tickets/zip?ids=" + items.map(t => t.id).join(",");
    $("bundle").querySelector("span").textContent = single ? "Скачать DOCX" : "Скачать ZIP";
    $("success").hidden = false;
    const pending = preview.items.some(i => i.status === "new" && !selected.has(i.trade.clearing));
    if (pending || preview.errors.length) {
      for (const item of items) {
        Object.assign(preview.items.find(i => i.trade.clearing === item.clearing), item, {status:"existing"});
      }
      selected.clear();
      table("previewTable", preview.items, true);
      $("fileDesc").textContent = "Осталось новых сделок — " + preview.items.filter(i => i.status === "new").length;
      $("success").scrollIntoView({block:"nearest"});
    } else clearFile();
    $("query").value = "";
    await historyPage(0);
  } catch (e) { showError(e); }
  finally { lock(false); }
}
function table(id, items, review) {
  const box = $(id);
  const headers = review ? ['<input type="checkbox" id="all" aria-label="Выбрать все новые сделки">', "Регистрация",
    "Инструмент","Позиция","Клиринг","Номинал, ₽","Статус"] :
    ["№ тикета","Регистрация","Инструмент","Позиция","Клиринг","Номинал, ₽","Документ"];
  const rows = items.map((item,i) => {
    const t = item.trade, sell = t.side === "Sell";
    const choice = review ? (item.status === "new" ?
      '<input type="checkbox" data-select="' + i + '" aria-label="Выбрать сделку ' + escapeText(t.clearing) + '"' +
      (selected.has(t.clearing) ? " checked" : "") + ">" : "—") : "<b>" + escapeText(item.number) + "</b>";
    let action = '<a class="icon" href="' + download(item.id) + '" aria-label="Скачать тикет ' +
      escapeText(item.number) + '">' + icon("download") + ' DOCX</a>';
    if (review) {
      if (item.status === "new") action = '<span class="badge sell">Новая</span>';
      else action = '<a href="' + download(item.id) + '">' +
        (item.status === "existing" ? "В архиве" : "Данные изменились") + " ↗</a>";
    }
    return '<tr tabindex="0" data-id="' + i + '"><td>' + choice + "</td><td>" + date(t.date) +
      "<small>" + escapeText(t.time) + "</small></td><td><b>" + escapeText(t.ticker) +
      "</b><small>до " + date(t.maturity) + '</small></td><td><span class="badge ' + (sell ? "sell" : "") +
      '">' + (sell ? "Продажа" : "Покупка") + "</span></td><td>" + escapeText(t.clearing) +
      '</td><td class="num">' + money(t.notional) + "</td><td>" + action + "</td></tr>";
  });
  box.innerHTML = '<div class="scroll"><table><thead><tr>' + headers.map((h,i) =>
    '<th' + (i === 5 ? ' class="num"' : "") + ">" + h + "</th>").join("") +
    "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>";
  box.onclick = e => {
    if (e.target.closest("a,input")) return;
    const row = e.target.closest("[data-id]");
    if (row) detail(items[row.dataset.id]);
  };
  box.onkeydown = e => {
    if (e.key === "Enter" && e.target.matches("tr")) detail(items[e.target.dataset.id]);
  };
  box.onchange = e => {
    if (e.target.id === "all") {
      box.querySelectorAll("[data-select]").forEach(el => el.checked = e.target.checked);
    }
    selected = new Set([...box.querySelectorAll("[data-select]:checked")].map(el => items[el.dataset.select].trade.clearing));
    updateButton();
  };
}
function detail(item) {
  const t = item.trade;
  $("subject").textContent = "CDS " + t.ticker + " · " + t.issuer;
  const pairs = [
    ["Тикет", item.status === "conflict" ? "Данные из XML" : item.number || "Новая сделка"],
    ["Владелец",t.owner], ["Счёт",t.account], ["Портфель",item.portfolio || $("portfolio").value || "—"],
    ["Дилер",item.dealer || $("dealer").value || "—"],["Клиринг / торги",t.clearing + " / " + t.trading],
    ["Регистрация",date(t.date) + " в " + t.time],["Ордер",t.order],["Код КЛ",t.entity_code],
    ["Позиция",t.side === "Sell" ? "Продажа защиты" : "Покупка защиты"],
    ["Срок",date(t.start) + " – " + date(t.maturity)],["Прекращение",date(t.termination)],
    ["Номинал",money(t.notional) + " ₽"],["Ставка", rate(t.coupon,2) + "% годовых"],
    ["Спред",spreadBps(t.spread) + " б.п."],["PUF",rate(t.puf,2) + "% · " + money(t.premium) + " ₽"],
    ["Ребейт",money(t.rebate) + " ₽"],["Первый платёж",money(t.initial) + " ₽"],["Комиссия",money(t.fee) + " ₽"]
  ];
  const schedule = t.flows.map(f => "<tr><td>" + date(f.raw) + "</td><td>" + date(f.due) +
    "</td><td>" + f.days + "</td><td>" + money(f.premium) + "</td></tr>").join("");
  $("detail").innerHTML = "<dl>" + pairs.map(([k,v]) => "<dt>" + k + "</dt><dd>" + escapeText(v) + "</dd>").join("") +
    '</dl><h3>Плановый график</h3><p class="note">Начисление с ' + date(t.accrual) +
    '. Минус означает платёж со счёта. Проверьте даты по календарю НКЦ.</p><div class="scroll"><table>' +
    "<thead><tr><th>До переноса</th><th>Платёж</th><th>Дней</th><th>Премия, ₽</th></tr></thead><tbody>" +
    schedule + '</tbody><tfoot><tr><td colspan="3">Сумма премий</td><td>' + money(t.total) +
    '</td></tr><tr><td colspan="3">Итого без комиссии</td><td>' + money(t.aggregate) + "</td></tr></tfoot></table></div>" +
    '<p class="note">Итог включает первоначальный платёж.</p>' + (item.id && item.status !== "conflict" ?
      '<a class="btn primary" href="' + download(item.id) + '">' + icon("download") + "Скачать тикет DOCX</a>" : "");
  $("drawer").showModal();
  $("drawer").scrollTop = 0;
}
async function historyPage(start) {
  const token = ++searchId;
  const query = $("query").value.trim();
  try {
    const data = await api("tickets?q=" + encodeURIComponent(query) + "&offset=" + start);
    if (token !== searchId) return;
    archive = data;
    offset = start;
    $("status").className = "online";
    $("status").textContent = "Архив подключён";
    $("count").textContent = data.count;
    table("historyTable", data.items, false);
    $("empty").hidden = data.items.length > 0;
    $("emptyTitle").textContent = query ? "Тикеты не найдены" : "Архив пока пуст";
    $("emptyText").textContent = query ? "Измените запрос или сбросьте поиск" : "Здесь появятся созданные вами тикеты";
    $("resetSearch").hidden = !query;
    $("pages").hidden = data.count <= data.limit;
    $("prev").disabled = !offset;
    $("next").disabled = offset + data.limit >= data.count;
    $("pages").querySelector("span").textContent = (offset + 1) + "–" + (offset + data.items.length) + " из " + data.count;
  } catch (e) {
    if (token !== searchId) return;
    $("status").className = "offline";
    $("status").textContent = "Архив недоступен";
    $("historyTable").replaceChildren();
    $("count").textContent = "—";
    $("empty").hidden = $("resetSearch").hidden = false;
    $("pages").hidden = true;
    $("emptyTitle").textContent = "Не удалось открыть архив";
    $("emptyText").textContent = "Проверьте соединение с сервером";
    $("resetSearch").textContent = "Повторить";
  }
}
$("drop").onclick = () => $("fileInput").click();
$("fileInput").onchange = e => loadFile(e.target.files[0]);
$("drop").ondragover = e => { e.preventDefault(); $("drop").classList.add("drag"); };
$("drop").ondragleave = () => $("drop").classList.remove("drag");
$("drop").ondrop = e => {
  e.preventDefault();
  $("drop").classList.remove("drag");
  if (e.dataTransfer.files.length !== 1) return notice("Перетащите один XML-файл.");
  loadFile(e.dataTransfer.files[0]);
};
$("clear").onclick = clearFile;
$("issue").onclick = issue;
$("prev").onclick = () => historyPage(offset - archive.limit);
$("next").onclick = () => historyPage(offset + archive.limit);
$("resetSearch").onclick = () => { $("query").value = ""; $("resetSearch").textContent = "Сбросить поиск"; historyPage(0); };
let timer;
$("query").oninput = () => { clearTimeout(timer); timer = setTimeout(() => historyPage(0), 220); };
$("helpBtn").onclick = () => $("guide").showModal();
for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.onclick = e => { if (e.target === dialog && e.clientX < dialog.getBoundingClientRect().left) dialog.close(); };
}
async function init() {
  try {
    const settings = await api("config");
    for (const id of ["portfolio","dealer"]) if (!$(id).value) $(id).value = settings[id];
  } catch (e) { showError(e); }
  await historyPage(0);
}
init();
