"use strict";

const $ = (id) => document.getElementById(id);
// The link in the email ends with #token, which browsers never send to the server by themselves.
const token = location.pathname === "/reset" ? location.hash.slice(1) : "";

function say(title, lead) {
  $("title").textContent = title;
  $("lead").textContent = lead;
  document.title = `${title} - AgentHelm`;
}

function finish(form, title, lead) {
  form.hidden = true;
  $("again").hidden = true;
  say(title, lead);
  $("title").focus();
}

async function post(form, address, body) {
  const problem = form.querySelector(".problem");
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  problem.textContent = "";
  try {
    const reply = await fetch(address, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (reply.ok) return true;
    const data = await reply.json().catch(() => null);
    problem.textContent = data && typeof data.detail === "string" ? data.detail : "Something went wrong on the server.";
    $("again").hidden = reply.status !== 410;
  } catch {
    problem.textContent = "The server could not be reached.";
  } finally {
    button.disabled = false;
  }
  return false;
}

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  const email = $("email").value.trim();
  if (!email) {
    $("ask").querySelector(".problem").textContent = "Enter your email.";
    $("email").focus();
  } else if (await post($("ask"), "/api/password/forgot", { email })) {
    finish($("ask"), "Check your email", `If ${email} has an account, a link is on its way. It works for 30 minutes. If it does not arrive, look in your spam folder.`);
  }
});

$("renew").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await post($("renew"), "/api/password/reset", { token, new: $("password").value })) {
    history.replaceState(null, "", "/reset"); // The link is used up.
    finish($("renew"), "Password changed", "Sign in with your new password.");
  }
});

$("show").addEventListener("click", () => {
  const visible = $("password").type === "text";
  $("password").type = visible ? "password" : "text";
  $("show").textContent = visible ? "Show" : "Hide";
  $("show").setAttribute("aria-pressed", String(!visible));
});

window.addEventListener("hashchange", () => location.reload()); // A newer link was opened here.

if (token) {
  say("Set a new password", "Choose a new password for your account.");
  $("ask").hidden = true;
  $("renew").hidden = false;
  $("password").focus();
} else {
  if (location.pathname === "/reset") say("This link is not complete", "Open the whole link from the email, or ask for a new one here.");
  $("email").focus();
  fetch("/api/welcome").then((reply) => reply.json()).then((data) => {
    if (!data.reset_by_email) finish($("ask"), "Forgot your password?", "This copy cannot send email. On the computer that runs it, open a terminal in the AgentHelm folder and run: python -m app.accounts reset EMAIL");
  }).catch(() => {});
}
