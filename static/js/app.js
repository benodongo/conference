(() => {
  const themeButton = document.querySelector(".theme-toggle");
  let savedTheme = null;
  try {
    savedTheme = localStorage.getItem("dsa-theme");
  } catch (error) {
    console.warn("Theme preference storage is unavailable.", error);
  }
  const setTheme = (dark) => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    themeButton?.setAttribute("aria-pressed", String(dark));
  };
  setTheme(savedTheme === "dark");
  themeButton?.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    setTheme(dark);
    try {
      localStorage.setItem("dsa-theme", dark ? "dark" : "light");
    } catch (error) {
      console.warn("Theme preference could not be saved.", error);
    }
  });
  const menuButton = document.querySelector(".mobile-toggle");
  const closeMenu = () => {
    document.body.classList.remove("nav-open");
    menuButton?.setAttribute("aria-expanded", "false");
  };
  document.querySelector(".sidebar-close")?.addEventListener("click", () => {
    closeMenu();
    menuButton?.focus();
  });
  menuButton?.addEventListener("click", () => {
    const open = document.body.classList.toggle("nav-open");
    menuButton.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMenu();
    const editing = ["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName);
    if (event.key === "/" && !editing && !event.ctrlKey && !event.metaKey) {
      const input = document.querySelector(".global-search input");
      if (input) {
        event.preventDefault();
        input.focus();
      }
    }
  });
  document.querySelectorAll(".print-button").forEach((button) => {
    button.addEventListener("click", () => window.print());
  });
  document.querySelectorAll('form[action$="/logout/"]').forEach((form) => {
    form.addEventListener("submit", () => {
      try {
        Object.keys(sessionStorage).filter(key => key.startsWith("dsa-checkin-")).forEach(key => sessionStorage.removeItem(key));
      } catch (error) {
        console.warn("Local check-in queue could not be cleared. Close this tab after signing out.", error);
      }
    });
  });
})();
