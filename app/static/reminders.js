// Reminders: the board of open and closed events, the details pop-up, and adding or moving a reminder.

import { $, announce, api, el, icon, listen, setStatus, showTime, toInputValue, toast } from "./core.js";
import { LABELS, askAboutOne, isOpportunity, researchButton } from "./research.js";
import { settings } from "./settings.js";

let openedBy = null; // the icon that opened the pop-up stays black while it is open
let opened = 0;
let timeChosen = false; // never replace a time you picked yourself

// `time` is a time to use as it is. Without one, aret looks for a free time before the deadline.
export function openReminder(title = "", deadline = null, button = null, details = "", time = null) {
  $("time").value = toInputValue(time ? new Date(time) : new Date(Date.now() + 60 * 60 * 1000));
  $("title").value = title.slice(0, 200);
  $("details").value = details.slice(0, 2000);
  setStatus($("dialog-status"), "");
  removeClash($("reminder-form"));
  timeChosen = Boolean(time);
  if (!timeChosen) fillFreeTime(++opened, deadline);
  openedBy = button;
  openedBy?.setAttribute("aria-pressed", "true");
  $("reminder-dialog").showModal();
}

async function fillFreeTime(opening, deadline) {
  const status = $("dialog-status");
  setStatus(status, "Looking for a free time…", "loading");
  let text = "";
  try {
    const query = deadline ? `?deadline=${encodeURIComponent(deadline)}` : "";
    const free = await api(`/api/free-time${query}`);
    if (free.time && opening === opened && !timeChosen) {
      $("time").value = toInputValue(new Date(free.time));
      text = `Suggested: ${showTime(free.time)}. ${checkedText(free.main_calendar)}`;
    }
  } catch { /* the form still works without a suggestion; saving shows any problem */ }
  if (opening === opened && status.classList.contains("loading")) setStatus(status, text);
}

const checkedText = (main) => main
  ? "Free in your main Google calendar and your aret reminders."
  : "Only your aret reminders were checked. To check your main calendar too, press Connect again in Settings.";

// ---------- suggested reminders ----------

let latestSuggestions = 0;

async function loadSuggestions(afterCheck = false) {
  const load = ++latestSuggestions;
  let found = { suggestions: [], main_calendar: false };
  try {
    found = await api("/api/suggestions");
  } catch { /* the board below already shows what is wrong */ }
  if (load !== latestSuggestions) return;
  const count = found.suggestions.length;
  $("suggest").hidden = $("suggest-count").hidden = !count;
  $("suggest-count").textContent = count;
  $("suggest-note").textContent = `From your important messages and emails. ${checkedText(found.main_calendar)}`
    + (settings.demo ? " This is demo data, but adding one saves it to your real aret calendar." : "");
  $("suggest-items").replaceChildren(...found.suggestions.map(suggestionRow));
  $("add-all").onclick = () => addAll(found.suggestions);
  if (afterCheck && count) toast(`${count} ${count === 1 ? "reminder" : "reminders"} suggested on the Reminders page`);
}

const addSuggestion = (s) => api("/api/reminders", "POST", { title: s.title, time: s.time, details: s.details });

function suggestionRow(suggestion) {
  const button = (text, className, action) => {
    const b = el("button", { type: "button", className, textContent: text });
    b.setAttribute("aria-label", `${text}: ${suggestion.title}`);
    b.addEventListener("click", () => action(b));
    return b;
  };
  const closes = suggestion.deadline ? `, due ${showTime(suggestion.deadline)}` : "";
  return el("li", {},
    el("div", {},
      el("p", { className: "reason", textContent: suggestion.title }),
      el("p", { className: "meta", textContent: suggestion.from + closes }),
      el("p", { className: "deadline", textContent: `Remind me ${showTime(suggestion.time)}` })),
    el("div", { className: "row" },
      button("Add", "primary", async (b) => {
        b.disabled = true;
        try {
          const saved = await addSuggestion(suggestion);
          toast(`Reminder set for ${showTime(saved.time)}`);
        } catch (error) {
          toast(error.code === 409 ? "That time was just taken. Here is a new one." : error.message);
        }
        announce("reminders-changed");
      }),
      button("Change time", "secondary", (b) => openReminder(suggestion.title, suggestion.deadline, b, suggestion.details, suggestion.time)),
      button("Not needed", "link", async () => {
        await api("/api/notifications/seen", "POST", { ids: [suggestion.key] }).catch((error) => toast(error.message));
        loadSuggestions();
      })));
}

async function addAll(suggestions) {
  $("add-all").disabled = true;
  let added = 0, problem = "";
  for (const suggestion of suggestions) { // one at a time, so each is checked against the last
    try {
      await addSuggestion(suggestion);
      added += 1;
    } catch (error) {
      problem = error.message;
    }
  }
  $("add-all").disabled = false;
  toast(`${added} of ${suggestions.length} reminders added.${problem ? ` ${problem}` : ""}`);
  announce("reminders-changed");
}

// ---------- the board ----------

const GROUPS = ["This week", "Later", "No closing date"];
let board = [];
let tab = "open";
let latestLoad = 0;

const isOpen = (event) => event.group !== "Closed";

export async function loadReminders() {
  const load = ++latestLoad;
  let problem = "";
  try {
    const { events, error, connected } = await api("/api/events");
    if (load !== latestLoad) return; // a newer answer is on its way
    board = events;
    problem = error ?? "";
    $("reminder-connect").hidden = connected;
  } catch (error) {
    if (load !== latestLoad) return;
    problem = error.message; // keep showing what was there
  }
  setStatus($("reminder-status"), problem, "error");
  showBoard();

  const next = board.filter((e) => e.reminder && isOpen(e)).map((e) => e.reminder)
    .filter((r) => new Date(r.time) > new Date()).sort((a, b) => new Date(a.time) - new Date(b.time));
  $("overview-reminders").replaceChildren(...next.slice(0, 3).map(reminderCard));
  setStatus($("overview-reminder-status"), next.length ? "" : problem || "No upcoming reminders.", "empty");
}

function showBoard() {
  const open = board.filter(isOpen), closed = board.filter((e) => !isOpen(e));
  const focused = $("event-tabs").contains(document.activeElement);
  $("event-tabs").replaceChildren(...[["open", "Open", open], ["closed", "Closed", closed]].map(([name, text, events]) => {
    const chip = el("button", { type: "button", className: "chip" }, text, el("span", { textContent: events.length }));
    chip.setAttribute("aria-pressed", String(name === tab));
    chip.addEventListener("click", () => { tab = name; showBoard(); });
    return chip;
  }));
  if (focused) $("event-tabs").querySelector('[aria-pressed="true"]').focus();

  const groups = tab === "open" ? GROUPS.map((name) => [name, open.filter((e) => e.group === name)]) : [["Closed", closed]];
  const filled = groups.filter(([, events]) => events.length);
  $("events").replaceChildren(...filled.flatMap(([name, events]) =>
    [el("h2", { textContent: name }), el("ul", { className: "board" }, ...events.map(eventCard))]));
  if (!filled.length) {
    $("events").append(el("p", { className: "status empty", textContent: tab === "open"
      ? "Nothing open. Check your email or add a reminder, and it will appear here." : "Nothing has closed." }));
  }
}

const kindOf = (event) => event.tags[0] ?? event.kind;
const kindName = (event) => LABELS[kindOf(event)] ?? (event.kind === "email" ? "Email" : "Reminder");

function timeText(event) {
  if (!event.time) return "No closing date given";
  const word = event.kind === "reminder" ? (isOpen(event) ? "Due" : "Was due") : isOpen(event) ? "Closes" : "Closed";
  return `${word} ${showTime(event.time)}`;
}

function banner(event, title) {
  const top = el("div", { className: "banner" },
    el("div", { className: "banner-top" },
      el("span", { textContent: kindName(event) }),
      el("span", { className: "state", textContent: isOpen(event) ? "Open" : "Closed" })),
    title);
  top.dataset.kind = isOpen(event) ? kindOf(event) : "closed";
  return top;
}

function eventCard(event) {
  const title = el("button", { type: "button", textContent: event.title || "(no subject)" });
  title.addEventListener("click", () => openEvent(event));
  const count = event.requirements.length;
  const needs = count ? `${count} ${count === 1 ? "thing" : "things"} required` : event.summary || event.reason || event.details;
  return el("li", {}, banner(event, el("h3", {}, title)),
    el("div", { className: "event-body" },
      el("p", { className: "deadline", textContent: timeText(event) }),
      el("p", { className: "meta clip", textContent: needs || "No details added" }),
      event.kind === "email" && event.reminder
        ? el("p", { className: "meta", textContent: `Reminder ${showTime(event.reminder.time)}` }) : null));
}

export const asLines = (requirements) => requirements.map((r) => `- ${r}`).join("\n");

// What you need to do or bring. Every line is copied from the email.
export function needsList(requirements) {
  return requirements.length ? el("div", { className: "needs" },
    el("h3", { textContent: "What is required" }),
    el("ul", {}, ...requirements.map((r) => el("li", { textContent: r })))) : null;
}

function openEvent(event) {
  const dialog = $("event-dialog");
  const isEmail = event.kind === "email";
  const close = el("button", { type: "button", className: "secondary", textContent: "Close" });
  close.addEventListener("click", () => dialog.close());
  const add = el("button", { type: "button", className: "primary", textContent: "Add a reminder" });
  add.addEventListener("click", () => {
    dialog.close();
    openReminder(event.title, event.time, null, asLines(event.requirements));
  });
  const link = event.link && el("a", {
    className: "secondary", href: event.link, target: "_blank", rel: "noopener noreferrer",
    textContent: isEmail ? "Open in Gmail" : "Open in Calendar",
  });
  const needs = needsList(event.requirements);

  const parts = [
    banner(event, el("h2", { id: "event-title", textContent: event.title || "(no subject)" })),
    el("p", { className: "deadline", textContent: timeText(event) }),
    isEmail && el("p", { className: "meta", textContent: `From ${event.from}` }),
    event.reason && el("p", { className: "reason", textContent: event.reason }),
    event.summary && el("p", { className: "text", textContent: event.summary }),
    needs,
    isEmail && !needs && el("p", { className: "meta", textContent: "No requirements were found. Check the full email below." }),
    event.details && el("h3", { textContent: isEmail ? "Full email" : "Details" }),
    event.details && el("p", { className: "text quote", textContent: event.details }),
    !isEmail && !event.details && el("p", { className: "meta", textContent: "No details were added to this reminder." }),
    isEmail && event.reminder && el("p", { className: "meta", textContent: `Reminder set for ${showTime(event.reminder.time)}` }),
    event.reminder && moveForm(event.reminder, () => dialog.close()),
    el("div", { className: "row end" },
      isOpportunity(event.tags) ? researchButton("Research in Claude", () => askAboutOne(event.title, event.important_sender)) : null,
      link, close, isEmail && !event.reminder && isOpen(event) ? add : null),
  ];
  $("event-body").replaceChildren(...parts.filter(Boolean));
  dialog.showModal();
  dialog.scrollTop = 0;
}

// ---------- adding and moving ----------

async function save(form, status, path, method, body) {
  const button = form.querySelector(".primary");
  button.disabled = true;
  removeClash(form);
  setStatus(status, "Saving to Google Calendar…", "loading");
  try {
    const saved = await api(path, method, body);
    setStatus(status, "");
    toast(`Reminder set for ${showTime(saved.time)}`);
    announce("reminders-changed");
    return true;
  } catch (error) {
    setStatus(status, error.message, "error");
    if (error.code === 409) showClash(form, status, error.detail.suggestion);
    return false;
  } finally {
    button.disabled = false;
  }
}

// The slot is taken: offer a free time, or let you keep both.
function showClash(form, status, suggestion) {
  const choose = (text, className, action) => {
    const b = el("button", { type: "button", className, textContent: text });
    b.addEventListener("click", () => { action(); form.requestSubmit(); });
    return b;
  };
  status.after(el("div", { className: "row clash" },
    suggestion && choose(`Use ${showTime(suggestion)}`, "secondary", () => {
      form.querySelector('[type="datetime-local"]').value = toInputValue(new Date(suggestion));
    }),
    choose("Keep this time anyway", "link", () => (form.dataset.anyway = "yes"))));
  status.textContent += suggestion ? " Use the free time below, or pick another one above." : " Pick another time above.";
}

const removeClash = (form) => form.querySelector(".clash")?.remove();

// True once, straight after you press "Keep this time anyway".
function keepAnyway(form) {
  const anyway = form.dataset.anyway === "yes";
  delete form.dataset.anyway;
  return anyway;
}

function moveForm(reminder, done = () => {}) {
  const input = el("input", { type: "datetime-local", required: true, value: toInputValue(new Date(reminder.time)) });
  const status = el("p", { className: "status" });
  const form = el("form", {},
    el("div", { className: "row" },
      el("label", { className: "grow" }, "New time", input),
      el("button", { className: "primary", textContent: "Move" })),
    status);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const path = `/api/reminders/${encodeURIComponent(reminder.id)}`;
    if (await save(form, status, path, "PATCH", { time: input.value, allow_clash: keepAnyway(form) })) done();
  });
  return form;
}

function reminderCard(reminder) {
  const form = moveForm(reminder);
  form.hidden = true;
  const clock = el("button", { type: "button", className: "icon", title: "Move" }, icon("clock"));
  clock.setAttribute("aria-label", "Move this reminder");
  clock.setAttribute("aria-expanded", "false");
  clock.addEventListener("click", () => {
    form.hidden = !form.hidden;
    clock.setAttribute("aria-expanded", String(!form.hidden));
  });

  return el("li", {},
    el("div", { className: "card-top" },
      el("div", {},
        el("p", { className: "reason", textContent: reminder.title }),
        el("p", { className: "meta", textContent: showTime(reminder.time) })),
      clock),
    form);
}

export function startReminders() {
  $("time").addEventListener("input", () => (timeChosen = true));
  $("new-reminder").addEventListener("click", () => openReminder());
  $("cancel-reminder").addEventListener("click", () => $("reminder-dialog").close());
  $("reminder-dialog").addEventListener("close", () => openedBy?.setAttribute("aria-pressed", "false"));
  $("reminder-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = { title: $("title").value, time: $("time").value, details: $("details").value, allow_clash: keepAnyway(event.target) };
    if (await save(event.target, $("dialog-status"), "/api/reminders", "POST", body)) $("reminder-dialog").close();
  });
  ["reminders-changed", "google-changed", "results-changed", "mode-changed", "rules-changed"]
    .forEach((name) => listen(name, () => { loadReminders(); loadSuggestions(name === "results-changed"); }));
  addEventListener("online", () => { loadReminders(); loadSuggestions(); }); // the internet came back
  loadReminders();
  loadSuggestions();
}
