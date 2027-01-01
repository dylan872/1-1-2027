// The frame around every page: navigation, sidebar, theme and notifications.

import { $, api, el, icon, listen } from "./core.js";

// ---------- navigation: the part after # in the address picks the page ----------

function showPage() {
  const sections = [...document.querySelectorAll("[data-section]")];
  const wanted = location.hash.slice(1);
  const page = sections.some((s) => s.dataset.section === wanted) ? wanted : "overview";
  sections.forEach((s) => (s.hidden = s.dataset.section !== page));
  document.querySelectorAll("[data-page]").forEach((link) => {
    if (link.dataset.page === page) {
      link.setAttribute("aria-current", "page");
      $("page-title").textContent = link.title;
    } else {
      link.removeAttribute("aria-current");
    }
  });
  closeBell();
  scrollTo(0, 0);
}

// ---------- sidebar: drag the edge, use arrow keys, or collapse ----------

const MIN = 170, MAX = 340;

function setWidth(width) {
  const value = Math.round(Math.min(MAX, Math.max(MIN, width || 220)));
  document.body.style.setProperty("--side", `${value}px`);
  $("resizer").setAttribute("aria-valuenow", value);
  localStorage.setItem("sidebar", value);
}

function setCollapsed(collapsed) {
  document.body.classList.toggle("collapsed", collapsed);
  $("collapse").setAttribute("aria-pressed", String(collapsed));
  const words = collapsed ? "Expand sidebar" : "Collapse sidebar";
  $("collapse").title = words;
  $("collapse").setAttribute("aria-label", words);
  localStorage.setItem("collapsed", collapsed ? "yes" : "no");
}

function startSidebar() {
  const resizer = $("resizer");
  resizer.setAttribute("aria-valuemin", MIN);
  resizer.setAttribute("aria-valuemax", MAX);
  setWidth(Number(localStorage.getItem("sidebar")));
  setCollapsed(localStorage.getItem("collapsed") === "yes");
  $("collapse").addEventListener("click", () => setCollapsed(!document.body.classList.contains("collapsed")));
  resizer.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    resizer.setPointerCapture(event.pointerId);
    resizer.onpointermove = (move) => setWidth(move.clientX);
  });
  resizer.addEventListener("lostpointercapture", () => (resizer.onpointermove = null));
  resizer.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -10, ArrowRight: 10 }[event.key];
    if (step) setWidth(Number(localStorage.getItem("sidebar")) + step);
  });
}

// ---------- theme: one switch in the top bar, and the same one in Settings ----------

function showTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  const words = dark ? "Switch to light theme" : "Switch to dark theme";
  $("theme").replaceChildren(icon(dark ? "sun" : "moon"));
  $("theme").title = words;
  $("theme").setAttribute("aria-label", words);
  $("set-dark").checked = dark;
}

function chooseTheme(dark) {
  localStorage.setItem("theme", dark ? "dark" : "light");
  window.applyTheme();
}

function startTheme() {
  $("theme").addEventListener("click", () => chooseTheme(document.documentElement.dataset.theme !== "dark"));
  $("set-dark").addEventListener("change", () => chooseTheme($("set-dark").checked));
  listen("theme-changed", showTheme);
  showTheme();
}

// ---------- notifications ----------

let notes = [];

async function loadNotes() {
  if (document.hidden) return;
  try {
    notes = await api("/api/notifications");
  } catch {
    notes = [{ id: "offline", title: "aret is not running", detail: "Start it again, then reload.", page: "overview", unread: true }];
  }
  const unread = notes.filter((n) => n.unread).length;
  $("unread").textContent = unread;
  $("unread").hidden = !unread;
  $("bell").setAttribute("aria-label", unread ? `Notifications, ${unread} unread` : "Notifications");
  $("mark-read").hidden = !unread;
  $("notes").replaceChildren(...(notes.length ? notes.map(noteRow) : [el("li", { className: "empty", textContent: "You are all caught up." })]));
}

function noteRow(note) {
  const link = el("a", { href: `#${note.page}`, className: note.unread ? "unread" : "" },
    el("b", { textContent: note.title }), el("span", { textContent: note.detail }));
  link.addEventListener("click", () => { markRead([note.id]); closeBell(); });
  return el("li", {}, link);
}

async function markRead(ids) {
  await api("/api/notifications/seen", "POST", { ids }).catch(() => {});
  loadNotes();
}

function closeBell() {
  $("notifications").hidden = true;
  $("bell").setAttribute("aria-expanded", "false");
}

function startBell() {
  $("bell").addEventListener("click", () => {
    const open = $("notifications").hidden;
    $("notifications").hidden = !open;
    $("bell").setAttribute("aria-expanded", String(open));
  });
  $("mark-read").addEventListener("click", () => markRead(notes.map((n) => n.id)));
  document.addEventListener("click", (event) => { if (!event.target.closest(".bell")) closeBell(); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeBell(); });
  ["results-changed", "mode-changed", "settings-changed", "rules-changed", "reminders-changed", "google-changed"]
    .forEach((name) => listen(name, loadNotes));
  setInterval(loadNotes, 60000);
  loadNotes();
}

export function startShell() {
  addEventListener("hashchange", showPage);
  startSidebar();
  startTheme();
  startBell();
  showPage();
}
