// Runs before the page is drawn, so a dark theme never flashes light first.
// Until you choose a theme, aret follows your computer.
const systemDark = matchMedia("(prefers-color-scheme: dark)");

function applyTheme() {
  const saved = localStorage.getItem("theme");
  const chosen = saved === "light" || saved === "dark";
  document.documentElement.dataset.theme = chosen ? saved : systemDark.matches ? "dark" : "light";
  document.dispatchEvent(new Event("theme-changed"));
}

systemDark.addEventListener("change", applyTheme);
applyTheme();
