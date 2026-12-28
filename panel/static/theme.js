// The theme of the page: the choice of the person or, by default, the one of the system. A classic script of the head,
// so that the first paint already has it.
(() => {
  const KEY = "flexus-tema";
  const system = matchMedia("(prefers-color-scheme: dark)");
  let chosen = null;
  try {
    chosen = localStorage.getItem(KEY);
  } catch {
    // Without storage, the choice lasts until the page is closed.
  }
  if (chosen !== "light" && chosen !== "dark") chosen = "system";

  const apply = () => document.documentElement.setAttribute("data-theme",
    chosen !== "system" ? chosen : system.matches ? "dark" : "light");
  apply();
  system.addEventListener("change", apply);

  document.addEventListener("DOMContentLoaded", () => {
    const field = document.getElementById("theme");
    field.value = chosen;
    field.addEventListener("change", () => {
      chosen = field.value;
      apply();
      try {
        if (chosen === "system") localStorage.removeItem(KEY);
        else localStorage.setItem(KEY, chosen);
      } catch {
        // The same: the choice stays only in this page.
      }
    });
  });
})();
