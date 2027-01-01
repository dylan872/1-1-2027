// Email: check the inbox (or the samples in demo mode), show flagged emails and filter them by label.

import { emailCard, leadCard } from "./cards.js";
import { $, announce, api, el, listen, setStatus, showCounts, toast } from "./core.js";
import { LABELS, askAboutInternships, researchButton } from "./research.js";
import { settings } from "./settings.js";

let shown = { items: [], leads: [] };
let senders = []; // important senders from your rules, one filter each
let filter = "all";

async function checkEmail() {
  clear();
  $("check-email").disabled = true;
  setStatus($("email-status"), "Filtering, then asking Claude…", "loading");
  try {
    showResult(await api("/api/email/run", "POST", { days: Number($("email-days").value) }));
    announce("results-changed");
  } catch (error) {
    const old = await showSaved();
    setStatus($("email-status"), old ? `${error.message} Showing your last check.` : error.message, "error");
    $("email-connect").hidden = error.connected !== false;
  } finally {
    $("check-email").disabled = false;
  }
}

function showResult(result) {
  const { total, blocked, sent, ignored } = result.counts;
  const urgent = result.items.filter((i) => i.label === "urgent").length;
  showCounts($("email-counts"), [["Total", total], ["Blocked", blocked], ["Sent to Claude", sent], ["Urgent", urgent]]);
  shown = { items: result.items, leads: result.leads ?? [] };
  showFiltered();

  const parts = [];
  if (result.error) parts.push(result.error);
  else if (!sent) parts.push("No email passed your rules, so nothing was sent.");
  else if (!result.items.length) parts.push("Nothing here needs action from you.");
  else parts.push(`${result.items.length} flagged, ${ignored} ignored.`);
  if (result.note) parts.push(result.note);
  if (result.cached) parts.push("Loaded from saved results. Nothing new was sent.");
  setStatus($("email-status"), parts.join(" "), result.error ? "error" : result.items.length ? "" : "empty");
}

// ---------- filters ----------

const matches = {
  all: () => true,
  urgent: (i) => i.label === "urgent",
  ...Object.fromEntries(Object.keys(LABELS).map((tag) => [tag, (i) => i.tags.includes(tag)])),
};
const test = (name) => matches[name] ?? ((i) => i.important_sender === name);

function showFiltered() {
  const names = [["all", "All"], ["urgent", "Urgent"], ["internship", "Internships"], ["award", "Awards"],
    ["congratulations", "Congratulations"], ...senders.map((s) => [s, s])];
  if (!names.some(([name]) => name === filter)) filter = "all";
  const focused = $("email-filters").contains(document.activeElement);
  $("email-filters").hidden = !shown.items.length && !shown.leads.length;
  $("email-filters").replaceChildren(...names.map(([name, text]) => {
    const count = shown.items.filter(test(name)).length;
    const chip = el("button", { type: "button", className: "chip" }, text, el("span", { textContent: count }));
    chip.setAttribute("aria-pressed", String(name === filter));
    chip.addEventListener("click", () => { filter = name; showFiltered(); });
    return chip;
  }));
  if (focused) $("email-filters").querySelector('[aria-pressed="true"]').focus();

  const items = shown.items.filter(test(filter));
  const leads = shown.leads.filter(test(filter));
  $("email-items").replaceChildren(...items.map(emailCard));
  $("email-none").hidden = items.length > 0 || !shown.items.length;
  $("leads").hidden = !leads.length;
  $("lead-items").replaceChildren(...leads.map((lead) => leadCard(lead, settings.demo ? null : allowSender)));
}

async function allowSender(address, button) {
  button.disabled = true;
  try {
    const rules = await api("/api/rules");
    rules.allowed_email_senders.push(address);
    await api("/api/rules", "PUT", rules);
    button.textContent = "Allowed";
    toast("Sender allowed. Press Check email to include it.");
  } catch (error) {
    button.disabled = false;
    toast(error.message);
  }
}

// ---------- starting and changing mode ----------

function clear() {
  $("email-counts").hidden = $("email-connect").hidden = true;
  shown = { items: [], leads: [] };
  showFiltered();
}

// Show the last check, so the page is useful even without a connection.
async function showSaved() {
  try {
    const { email } = await api("/api/overview");
    if (email) showResult(email);
    return Boolean(email);
  } catch {
    return false;
  }
}

async function loadSenders() {
  senders = await api("/api/important-senders").catch(() => []);
  showFiltered();
}

async function reset() {
  clear();
  $("email-days-label").hidden = settings.demo;
  $("email-demo-note").hidden = !settings.demo;
  setStatus($("email-status"), "Press Check email to see what needs you.", "empty");
  loadSenders();
  if (await showSaved()) setStatus($("email-status"), "This is your last check. Press Check email for anything newer.");
}

export function startEmail() {
  $("check-email").addEventListener("click", checkEmail);
  $("email-research").append(researchButton("Research internships in Claude", () =>
    askAboutInternships([...shown.items, ...shown.leads].filter((i) => i.tags.includes("internship")).map((i) => i.subject))));
  listen("mode-changed", reset);
  listen("google-changed", reset);
  listen("rules-changed", reset);
  reset();
}
