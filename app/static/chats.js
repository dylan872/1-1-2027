// Chats: list exports (or samples in demo mode), run one, show what needs action.

import { chatCard } from "./cards.js";
import { $, announce, api, el, listen, setStatus, showCounts, showTime, toInputValue, toast } from "./core.js";
import { settings } from "./settings.js";

let busy = false;
let shown = ""; // what the list shows now, so it is only redrawn when it changes
let lastRun = null; // so a chat can run again after you allow it

const chatName = (filename) => filename.replace(/^WhatsApp Chat (with|-) /, "").replace(/\.(txt|zip)$/i, "");
const chosenDates = () => ({ start: $("start").value, end: $("end").value });

function setBusy(value) {
  busy = value;
  document.querySelectorAll('[data-section="chats"] :is(button, input)').forEach((e) => (e.disabled = value));
}

async function run(name, request) {
  lastRun = () => run(name, request);
  $("chat-name").textContent = name;
  $("chat-counts").hidden = $("allow-chat").hidden = true;
  $("chat-items").replaceChildren();
  setBusy(true);
  setStatus($("chat-status"), "Filtering, then asking Claude…", "loading");
  try {
    showResult(await request());
    announce("results-changed");
  } catch (error) {
    setStatus($("chat-status"), error.message, "error");
  } finally {
    setBusy(false);
  }
}

function showResult(result) {
  const { total, blocked, skipped, sent, matched } = result.counts;
  showCounts($("chat-counts"), [["Total", total], ["Blocked", blocked], ["Skipped by rules", skipped], ["Sent to Claude", sent]]);
  $("chat-items").replaceChildren(...result.items.map((item) => chatCard(item)));

  const status = $("chat-status");
  if (result.error) {
    const waiting = sent < matched ? ` Messages ready to send: ${matched}.` : "";
    setStatus(status, result.error + waiting, "error");
  } else if (!result.chat_allowed) {
    setStatus(status, `"${result.chat}" is not on your allowed list, so nothing was sent.`, "empty");
    $("allow-chat").hidden = settings.demo;
    $("allow-chat").onclick = () => allowChat(result.chat);
  } else if (!total) {
    setStatus(status, "There are no messages from those dates in this chat.", "empty");
  } else if (!sent) {
    setStatus(status, "No messages matched your rules, so nothing was sent.", "empty");
  } else if (!result.items.length) {
    setStatus(status, "Nothing in this chat needs action from you.", "empty");
  } else {
    setStatus(status, result.cached ? "Loaded from saved results. Nothing new was sent." : "");
  }
}

async function allowChat(name) {
  try {
    const rules = await api("/api/rules");
    rules.allowed_chats.push(name);
    await api("/api/rules", "PUT", rules);
    toast(`${name} is now allowed`);
    announce("rules-changed");
    lastRun();
  } catch (error) {
    setStatus($("chat-status"), error.message, "error");
  }
}

// If the server does not know which sender is you (409), nothing has been sent yet.
// Ask, save the answer, then carry on.
async function askIfNameMissing(send) {
  try {
    return await send(false);
  } catch (error) {
    if (error.code !== 409) throw error;
    const answer = await askWhoIsYou(error.detail.senders);
    if (answer === "") throw new Error("Cancelled. Nothing was sent.");
    if (answer === NOT_LISTED) return send(true);
    const rules = await api("/api/rules");
    await api("/api/rules", "PUT", { ...rules, my_name: answer });
    announce("rules-changed");
    toast(`Got it, you are ${answer}`);
    return send(false);
  }
}

const NOT_LISTED = "\nnot listed"; // a sender name can never contain a new line

function askWhoIsYou(senders) {
  const dialog = $("name-dialog");
  const choice = (label, value, className) => {
    const button = el("button", { type: "button", className, textContent: label });
    button.addEventListener("click", () => dialog.close(value));
    return button;
  };
  $("name-choices").replaceChildren(...senders.map((name) => el("li", {}, choice(name, name, ""))));
  $("name-actions").replaceChildren(
    choice("Cancel", "", "secondary"), choice("I am not listed", NOT_LISTED, "secondary"));
  dialog.returnValue = ""; // pressing Escape counts as Cancel
  dialog.showModal();
  return new Promise((done) => dialog.addEventListener("close", () => done(dialog.returnValue), { once: true }));
}

function runExport(name) {
  run(name, () => askIfNameMissing((confirmed) =>
    api("/api/exports/run", "POST", { chat: name, ...chosenDates(), confirmed })));
}

function runFile() {
  const file = $("file").files[0];
  if (!file) return; // the file window was cancelled
  clearChosen();
  run(chatName(file.name), () => askIfNameMissing((confirmed) =>
    api(`/api/import?${new URLSearchParams({ filename: file.name, ...chosenDates(), confirmed })}`, "POST", file)));
}

function clearChosen() {
  document.querySelectorAll("#exports [aria-current]").forEach((b) => b.removeAttribute("aria-current"));
}

function chatButton(name, detail, action) {
  const button = el("button", { type: "button" }, name, el("span", { textContent: detail }));
  button.addEventListener("click", () => {
    clearChosen();
    button.setAttribute("aria-current", "true");
    action();
  });
  return el("li", {}, button);
}

async function loadList() {
  if (document.hidden || busy) return;
  const { demo } = settings;
  try {
    const found = demo ? await api("/api/chats") : await api("/api/exports");
    const now = JSON.stringify([demo, found]);
    if (now === shown || busy || demo !== settings.demo) return;
    shown = now;
    $("chat-dates").hidden = $("how-to").hidden = demo;
    $("exports-title").textContent = demo ? "Sample chats" : "Your exported chats";
    if (demo) {
      $("exports").replaceChildren(...found.map((file) => chatButton(chatName(file), "Invented",
        () => run(chatName(file), () => api("/api/run", "POST", { chat: file })))));
      setStatus($("exports-status"), "");
    } else {
      $("exports").replaceChildren(...found.chats.map((c) => chatButton(c.name, showTime(c.saved), () => runExport(c.name))));
      setStatus($("exports-status"), found.chats.length ? "" : `No exported chats in ${found.folder} yet.`);
      if (!found.chats.length) $("how-to").open = true;
    }
  } catch (error) {
    shown = "";
    $("exports").replaceChildren();
    setStatus($("exports-status"), error.message, "error");
  }
}

function setLastDays(days) {
  const today = new Date();
  const first = new Date();
  first.setDate(today.getDate() - days);
  $("start").value = toInputValue(first).slice(0, 10);
  $("end").value = toInputValue(today).slice(0, 10);
}

function reset() {
  lastRun = null;
  clearChosen();
  $("chat-name").textContent = "Needs your attention";
  $("chat-counts").hidden = $("allow-chat").hidden = true;
  $("chat-items").replaceChildren();
  setStatus($("chat-status"), "Choose a chat to see what needs you.", "empty");
  loadList();
}

export function startChats() {
  document.querySelectorAll("[data-days]").forEach((b) => b.addEventListener("click", () => setLastDays(Number(b.dataset.days))));
  setLastDays(7);
  $("file").addEventListener("change", runFile);
  $("file").addEventListener("click", () => ($("file").value = "")); // so the same file can run twice
  listen("mode-changed", reset);
  document.addEventListener("visibilitychange", loadList);
  setInterval(loadList, 5000); // notice new downloads
  loadList();
}
