// Settings: switches, Google connection, your rules, and saved data.

import { $, announce, api, listen, setStatus, toast } from "./core.js";

export let settings = { paused: false, demo: false, notifications: true };

const SWITCHES = ["paused", "demo", "notifications"];
const LISTS = ["allowed_chats", "allowed_email_senders", "important_email_senders", "blocked_senders", "blocked_terms", "keywords", "priority_senders",
  "internship_words", "award_words"];
const NAME_NOT_SET = "Your name in the export";
let rules = null;

function showSettings() {
  SWITCHES.forEach((name) => ($(`set-${name}`).checked = settings[name]));
  $("paused-badge").hidden = !settings.paused;
  $("demo-badge").hidden = !settings.demo;
}

async function changeSwitch(name) {
  try {
    settings = await api("/api/settings", "PATCH", { [name]: $(`set-${name}`).checked });
    announce(name === "demo" ? "mode-changed" : "settings-changed");
  } catch (error) {
    toast(error.message);
  }
  showSettings();
}

async function loadRules() {
  try {
    rules = await api("/api/rules");
    $("rule-my_name").value = rules.my_name === NAME_NOT_SET ? "" : rules.my_name;
    LISTS.forEach((name) => ($(`rule-${name}`).value = rules[name].join("\n")));
    setStatus($("rules-status"), "");
  } catch (error) {
    setStatus($("rules-status"), error.message, "error");
  }
}

async function saveRules(event) {
  event.preventDefault();
  const changed = { ...rules, my_name: $("rule-my_name").value };
  for (const name of LISTS) {
    changed[name] = $(`rule-${name}`).value.split("\n").map((line) => line.trim()).filter(Boolean);
  }
  try {
    rules = await api("/api/rules", "PUT", changed);
    setStatus($("rules-status"), "");
    toast("Rules saved");
    announce("rules-changed");
  } catch (error) {
    const wrongSender = Array.isArray(error.detail) && error.detail.some((d) => d.loc.some((part) => String(part).endsWith("_email_senders")));
    setStatus($("rules-status"), wrongSender
      ? "Each email sender must be an address or a domain, such as office@school.org or school.org."
      : error.message, "error");
  }
}

async function loadGoogle() {
  try {
    const { client_file, calendar, gmail, busy } = await api("/api/google");
    const word = (on) => (on ? "connected" : "not connected");
    setStatus($("google-status"), client_file || calendar || gmail
      ? `Calendar ${word(calendar)}. Gmail ${word(gmail)}.${calendar && !busy ? " Press Connect again and tick every box, so aret can avoid times already taken in your main calendar." : ""}`
      : "Add google_client.json first. See docs/google-setup.md.");
    $("settings-connect").textContent = calendar && gmail ? "Connect again" : "Connect Google";
  } catch (error) {
    setStatus($("google-status"), error.message, "error");
  }
}

async function connectGoogle() {
  const buttons = document.querySelectorAll(".connect-google");
  buttons.forEach((b) => (b.disabled = true));
  toast("Finish signing in on the Google page that opens");
  try {
    await api("/api/google/connect", "POST");
    toast("Google connected");
    announce("google-changed");
  } catch (error) {
    toast(error.message);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    loadGoogle();
  }
}

async function clearSaved() {
  if (!confirm("Clear all saved results? Your rules and reminders are kept.")) return;
  try {
    await api("/api/saved", "DELETE");
    toast("Saved data cleared");
    announce("mode-changed");
  } catch (error) {
    toast(error.message);
  }
}

// Other pages need the settings before they start, so main.js waits for this.
export async function startSettings() {
  try {
    settings = await api("/api/settings");
  } catch (error) {
    toast(error.message);
  }
  showSettings();
  SWITCHES.forEach((name) => $(`set-${name}`).addEventListener("change", () => changeSwitch(name)));
  $("rules-form").addEventListener("submit", saveRules);
  $("clear-saved").addEventListener("click", clearSaved);
  document.querySelectorAll(".connect-google").forEach((b) => b.addEventListener("click", connectGoogle));
  listen("rules-changed", loadRules);
  loadRules();
  loadGoogle();
}
