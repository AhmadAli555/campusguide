// common.js - small helper functions used on every page

// talk to our own API and return the JSON (throws an Error if something goes wrong)
async function api(url, options) {
  options = options || {};
  options.headers = Object.assign({"Content-Type": "application/json"}, options.headers || {});
  if (options.body && typeof options.body !== "string") {
    options.body = JSON.stringify(options.body);
  }
  const res = await fetch(url, options);
  let data = {};
  try { data = await res.json(); } catch (e) { /* no json in the reply */ }
  if (!res.ok) {
    const err = new Error(data.error || "Something went wrong");
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

// stops text from being treated as HTML (protects against XSS)
function esc(text) {
  return String(text).replace(/[&<>"']/g, function (c) {
    return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c];
  });
}

// show the "My ticket" link if this browser already took a ticket
try {
  const saved = localStorage.getItem("campusguide_ticket");
  const link = document.getElementById("myTicketLink");
  if (saved && link) {
    link.href = "/ticket/" + saved;
    link.hidden = false;
  }
} catch (e) { /* storage can be blocked, ignore */ }

const logoutBtn = document.getElementById("logoutBtn");
if (logoutBtn) {
  logoutBtn.addEventListener("click", async function () {
    await api("/api/logout", {method: "POST"});
    window.location = "/";
  });
}
