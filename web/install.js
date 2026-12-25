"use strict";

// Installing AgentHelm as an app. Chrome and Edge offer a prompt; iPhones only have a menu item.
const installer = {
  prompt: null,
  done: window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true,
  apple: /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1),

  draw() {
    document.querySelectorAll("[data-install]").forEach((node) => { node.hidden = !this.prompt; });
    document.querySelectorAll("[data-install-apple]").forEach((node) => { node.hidden = this.done || !this.apple; });
    document.querySelectorAll("[data-install-text]").forEach((node) => { node.textContent = this.text(); });
  },

  text() {
    if (this.done) return "Installed on this device.";
    if (this.prompt) return "Opens in its own window, with an icon on this device.";
    if (this.apple) return "In Safari, tap Share, then Add to Home Screen.";
    return "In Chrome or Edge, open the browser's menu and choose Install or Add to Home screen.";
  },

  async ask() {
    const { prompt } = this;
    if (!prompt) return;
    this.prompt = null; // Browsers allow one use of each prompt, and send a new one later.
    this.draw();
    await prompt.prompt();
  },
};

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault(); // Keeps it for our own button.
  installer.prompt = event;
  installer.draw();
});
window.addEventListener("appinstalled", () => {
  installer.prompt = null;
  installer.done = true;
  installer.draw();
});
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-install]")) installer.ask();
});
installer.draw();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
