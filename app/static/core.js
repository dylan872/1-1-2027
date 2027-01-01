// Small helpers shared by every page.

export const $ = (id) => document.getElementById(id);

// Make an element. Text is always added as text, so a message can never run as code.
export function el(tag, props = {}, ...children) {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return element;
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "i");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

export async function api(path, method = "GET", body) {
  const isFile = body instanceof File;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": isFile ? "application/octet-stream" : "application/json" } : {},
      body: isFile ? body : body && JSON.stringify(body),
    });
  } catch {
    throw new Error("Could not reach aret. Is it still running?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const text = typeof data.detail === "string" ? data.detail : data.detail?.message ?? "Something is not right. Check what you entered.";
    throw Object.assign(new Error(text), { connected: data.connected, code: response.status, detail: data.detail });
  }
  return data;
}

export function setStatus(element, text, kind = "") {
  element.textContent = text;
  element.className = `status ${kind}`;
}

export function showTime(value) {
  return new Date(value).toLocaleString([], {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

// Date boxes need "2027-01-02T10:00" in local time.
export function toInputValue(date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

export function showCounts(element, counts) {
  element.replaceChildren(...counts.map(([label, value]) =>
    el("div", {}, el("dt", { textContent: label }), el("dd", { textContent: value }))));
  element.hidden = false;
}

export function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => ($("toast").hidden = true), 3500);
}

// Pages tell each other that something changed, such as settings or reminders.
export const announce = (name) => document.dispatchEvent(new Event(name));
export const listen = (name, action) => document.addEventListener(name, action);
