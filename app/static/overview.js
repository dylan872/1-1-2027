// Overview: the latest results from chats and email in one place.

import { chatCard, emailCard } from "./cards.js";
import { $, api, listen, setStatus, showCounts } from "./core.js";
import { openReminder } from "./reminders.js";
import { settings } from "./settings.js";

async function greet() {
  const hour = new Date().getHours();
  const part = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  // Demo mode uses the invented reader, so your own name stays off the screen.
  const name = settings.demo ? "Sam" : await api("/api/rules").then((r) => r.my_name).catch(() => "");
  const known = name && name !== "Your name in the export";
  $("greeting").textContent = known ? `${part}, ${name}` : part;
}

async function loadOverview() {
  try {
    const { chats, email } = await api("/api/overview");
    const emails = email?.items ?? [];
    const urgent = emails.filter((i) => i.label === "urgent");
    const later = emails.filter((i) => i.label !== "urgent");
    const messages = chats.flatMap((c) => c.items.map((item) => [item, c.chat]));
    const blocked = [...chats, ...(email ? [email] : [])].reduce((sum, r) => sum + r.counts.blocked, 0);

    showCounts($("overview-counts"), [
      ["Urgent emails", urgent.length], ["Important emails", later.length],
      ["Chat messages", messages.length], ["Kept private", blocked],
    ]);
    $("overview-items").replaceChildren(
      ...urgent.map(emailCard), ...messages.map(([item, chat]) => chatCard(item, chat)), ...later.map(emailCard));
    const checked = chats.length || email;
    setStatus($("overview-status"), emails.length || messages.length ? ""
      : checked ? "Nothing needs you right now." : "Nothing checked yet. Start with your email or a chat.", "empty");
  } catch (error) {
    setStatus($("overview-status"), error.message, "error");
  }
}

export function startOverview() {
  ["results-changed", "mode-changed", "rules-changed"].forEach((name) => listen(name, loadOverview));
  ["mode-changed", "rules-changed"].forEach((name) => listen(name, greet));
  $("hello-reminder").addEventListener("click", () => openReminder());
  greet();
  loadOverview();
}
