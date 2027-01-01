// The cards for chat messages and emails, used on their own pages and on Overview.

import { el, icon, showTime } from "./core.js";
import { asLines, needsList, openReminder } from "./reminders.js";
import { LABELS, askAboutOne, isOpportunity, researchButton } from "./research.js";

// Every card has the same order: label, what to do, who sent it, the text, actions.
function card({ badges = [], when, reason, meta, details, reminder }) {
  const bell = el("button", { type: "button", className: "icon", title: "Add a reminder" }, icon("bell"));
  bell.setAttribute("aria-label", "Add a reminder for this");
  bell.addEventListener("click", () => openReminder(reminder.title, reminder.time, bell, reminder.details));
  return el("li", {},
    el("div", { className: "card-top" },
      el("div", {},
        el("div", { className: "tags" }, ...badges, when),
        el("p", { className: "reason", textContent: reason }),
        el("p", { className: "meta", textContent: meta })),
      bell),
    ...details);
}

export function chatCard(item, chatName) {
  return card({
    badges: chatName ? [el("span", { className: "badge", textContent: chatName })] : [],
    reason: item.reason,
    meta: `${item.sender}, ${showTime(item.time)}`,
    details: [el("p", { className: "text quote", textContent: item.text })],
    reminder: { title: item.text.split("\n")[0] },
  });
}

export function emailCard(item) {
  const urgent = item.label === "urgent";
  const received = item.received ? `, ${showTime(item.received)}` : "";
  return card({
    badges: [
      el("span", { className: urgent ? "badge strong" : "badge", textContent: urgent ? "Urgent" : "Important" }),
      ...item.tags.map((tag) => el("span", { className: "badge", textContent: LABELS[tag] })),
    ],
    when: item.deadline && el("span", {
      className: "deadline", textContent: `${item.passed ? "Passed" : "Due"} ${showTime(item.deadline)}`,
    }),
    reason: item.reason,
    meta: item.sender + received,
    details: [
      item.summary && el("p", { className: "text", textContent: item.summary }),
      needsList(item.requirements),
      el("details", {},
        el("summary", { textContent: item.subject || "(no subject)" }),
        el("p", { className: "text quote", textContent: item.body }),
        item.deadline && el("p", { className: "hint", textContent: `Deadline found in: "${item.quote}"` }),
        item.link && el("a", {
          className: "secondary", href: item.link, target: "_blank", rel: "noopener noreferrer", textContent: "Open in Gmail",
        })),
      isOpportunity(item.tags) && el("div", { className: "row" },
        researchButton("Research in Claude", () => askAboutOne(item.subject, item.important_sender))),
    ].filter(Boolean),
    reminder: { title: item.subject, time: item.deadline, details: asLines(item.requirements) },
  });
}

// An email from a sender you have not allowed. Only its subject was looked at.
export function leadCard(lead, allow) {
  const button = allow && el("button", { type: "button", className: "secondary", textContent: "Allow this sender" });
  button?.addEventListener("click", () => allow(lead.address, button));
  return el("li", {},
    el("div", { className: "tags" }, ...lead.tags.map((tag) => el("span", { className: "badge", textContent: LABELS[tag] }))),
    el("p", { className: "reason", textContent: lead.subject }),
    el("p", { className: "meta", textContent: lead.address + (lead.received ? `, ${showTime(lead.received)}` : "") }),
    el("div", { className: "row" },
      lead.link && el("a", { className: "secondary", href: lead.link, target: "_blank", rel: "noopener noreferrer", textContent: "Open in Gmail" }),
      button,
      isOpportunity(lead.tags) ? researchButton("Research in Claude", () => askAboutOne(lead.subject, lead.address.split("@")[1])) : null));
}
