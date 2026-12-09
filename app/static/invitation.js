"use strict";
// Copies the token from the URL fragment into the form and removes it from the address bar.
const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
if (token) {
  document.getElementById("token").setAttribute("value", token);
  window.history.replaceState(null, "", window.location.pathname);
}
