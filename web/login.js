"use strict";

const $ = (id) => document.getElementById(id);
let joining = false; // Creating an account, instead of signing in.

function setJoining(next) {
  joining = next;
  $("title").textContent = joining ? "Create your account" : "Sign in to AgentHelm";
  document.title = `${joining ? "Create an account" : "Sign in"} - AgentHelm`;
  $("send").textContent = joining ? "Create account" : "Sign in";
  $("switch-text").textContent = joining ? "Already have an account?" : "New here?";
  $("switch").textContent = joining ? "Sign in" : "Create an account";
  $("password").autocomplete = joining ? "new-password" : "current-password";
  $("hint").hidden = !joining;
  $("forgot").hidden = joining;
  $("problem").textContent = "";
}

async function send(event) {
  event.preventDefault();
  const email = $("email").value.trim();
  const password = $("password").value;
  if (!email || !password) {
    $("problem").textContent = "Enter your email and password.";
    (email ? $("password") : $("email")).focus();
    return;
  }
  $("send").disabled = true;
  $("problem").textContent = "";
  try {
    const reply = await fetch(joining ? "/api/sign-up" : "/api/sign-in", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (reply.ok) {
      location.replace(`/app${location.hash}`); // Opens the page that was asked for.
      return;
    }
    const data = await reply.json().catch(() => null);
    $("problem").textContent = data && typeof data.detail === "string" ? data.detail : "Something went wrong on the server.";
  } catch {
    $("problem").textContent = "The server could not be reached.";
  }
  $("send").disabled = false;
}

$("form").addEventListener("submit", send);
$("switch").addEventListener("click", () => { setJoining(!joining); $("email").focus(); });
$("show").addEventListener("click", () => {
  const visible = $("password").type === "text";
  $("password").type = visible ? "password" : "text";
  $("show").textContent = visible ? "Show" : "Hide";
  $("show").setAttribute("aria-pressed", String(!visible));
});
fetch("/api/welcome").then((reply) => reply.json()).then((data) => {
  $("switch-row").hidden = !data.sign_up_open;
}).catch(() => {});
