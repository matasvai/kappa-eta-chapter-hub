// Each route uses the same HTML and forms as the local Flask application.
const project = new URL("./", import.meta.url);
const virtualOrigin = "https://chapter.invalid";
const opening = document.querySelector("#opening");
const host = document.querySelector("#frame-host");
const status = document.querySelector("#status");
const retry = document.querySelector("#retry");
const responses = new Map();
let worker;
let requestId = 0;
let navigation = 0;
let currentRoute;
let saving = false;

function routeURL(value, relativeTo = "/") {
  const url = new URL(value, new URL(relativeTo, virtualOrigin));
  if (url.origin !== virtualOrigin) throw new Error("Invalid chapter route.");
  return url;
}

function address(route) {
  const visible = new URL(project);
  const path = route.pathname + route.search;
  if (path !== "/") visible.searchParams.set("route", path);
  visible.hash = route.hash;
  return visible;
}

function currentAddress() {
  const visible = new URL(location.href);
  const path = visible.searchParams.get("route");
  const route = routeURL(path && /^\/(?![\/\\])/.test(path) ? path : "/");
  route.hash = visible.hash;
  return route;
}

function resource(path) {
  return new URL(path.slice(1), project).href;
}

function problem(message) {
  host.hidden = true;
  opening.hidden = false;
  document.querySelector("#heading").textContent = "Chapter Hub couldn’t open";
  status.textContent = message;
  retry.hidden = false;
}

function invoke(method, route, body) {
  const id = ++requestId;
  return new Promise((resolve, reject) => {
    responses.set(id, {resolve, reject});
    worker.postMessage({id, method, path: route.pathname + route.search, body});
  });
}

function documentHTML(markup, route) {
  // Resolve local resource URLs before DOM parsing can begin image preloads.
  const html = markup.replace(/(src|href)="(\/static\/[^"]*)"/g,
    (_, attribute, path) => attribute + '="' + resource(path) + '"');
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("a[href]").forEach(link => {
    const href = link.getAttribute("href");
    if (!/^(?:\/[^/]|\/(?:$)|[?#])/.test(href)) {
      if (link.target !== "_blank") link.target = "_top";
      return;
    }
    const target = routeURL(href, route.href);
    link.target = "_top";
    if (target.pathname.startsWith("/demo/")) {
      link.href = resource(target.pathname + target.search + target.hash);
    } else {
      link.dataset.route = target.pathname + target.search + target.hash;
      link.href = address(target).href;
    }
  });
  // Register document-level handlers as soon as the frame starts parsing.
  // A slow image or font must not let an early form submit reach Pages.
  const attach = doc.createElement("script");
  attach.textContent = "frameElement.attachNavigation(document)";
  doc.head.prepend(attach);
  const demoLabel = doc.querySelector("footer .pilot");
  if (demoLabel) demoLabel.replaceChildren("Demo · Saved in this browser");
  return "<!doctype html>\n" + doc.documentElement.outerHTML;
}

function moveToAnchor(frame, hash) {
  if (!hash) return;
  let id;
  try { id = decodeURIComponent(hash.slice(1)); }
  catch { return; }
  const element = frame.contentDocument.getElementById(id);
  if (!element) return;
  if (element.tagName === "DETAILS") element.open = true;
  element.scrollIntoView();
  if (id === "main") {
    element.tabIndex = -1;
    element.focus({preventScroll:true});
  }
}

const PDF_LIMIT = 1024 * 1024;

function encodeUpload(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(reader.result.split(",")[1]));
    reader.addEventListener("error", () => reject(reader.error));
    reader.addEventListener("abort", () => reject(new Error("The upload was interrupted.")));
    reader.readAsDataURL(file);
  });
}

function intercept(frame, doc, route) {
  doc.addEventListener("click", event => {
    const link = event.target.closest?.("a[data-route]");
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (saving) return;
    const target = routeURL(link.dataset.route);
    if (target.pathname === route.pathname && target.search === route.search && target.hash) {
      if (location.href !== address(target).href) history.pushState({}, "", address(target));
      moveToAnchor(frame, target.hash);
      return;
    }
    go(target);
  });
  doc.addEventListener("submit", async event => {
    event.preventDefault();
    if (saving) return;
    const form = event.target;
    const data = new URLSearchParams();
    const fields = new FormData(form);
    for (const [name, value] of fields) {
      if (typeof value === "string") data.append(name, value);
    }
    const pdf = fields.get("pdf");
    if (form.enctype === "multipart/form-data" && pdf?.name) {
      if (pdf.size > PDF_LIMIT) {
        data.set("pdf_oversize", "yes");
      } else {
        saving = true;
        const message = form.querySelector("[data-upload-error]");
        try {
          if (message) message.hidden = true;
          data.set("pdf_name", pdf.name);
          data.set("pdf_data", await encodeUpload(pdf));
        } catch {
          saving = false;
          if (message) message.hidden = false;
          return;
        }
      }
    }
    if (event.submitter?.name) data.append(event.submitter.name, event.submitter.value);
    const routePath = form.getAttribute("action") || route.pathname + route.search;
    const target = routeURL(routePath, route.href);
    if (form.method.toLowerCase() === "get") {
      target.search = data.toString();
      go(target);
    } else {
      go(target, {method:"POST", body:data.toString()});
    }
  });
}

function render(markup, route, mode) {
  const frame = document.createElement("iframe");
  frame.title = "Kappa Eta Chapter Hub";
  frame.attachNavigation = doc => intercept(frame, doc, route);
  frame.srcdoc = documentHTML(markup, route);
  frame.addEventListener("load", () => {
    if (frame !== host.firstElementChild) return;
    document.title = frame.contentDocument.title || frame.title;
    moveToAnchor(frame, route.hash);
  }, {once:true});
  if (mode !== "pop" && location.href !== address(route).href) {
    history[mode === "replace" ? "replaceState" : "pushState"]({}, "", address(route));
  }
  currentRoute = route;
  opening.hidden = true;
  host.hidden = false;
  host.replaceChildren(frame);
}

function download(response, route) {
  const isPDF = response.contentType.startsWith("application/pdf");
  const content = isPDF ? Uint8Array.from(atob(response.body), byte => byte.charCodeAt(0)) : response.body;
  const url = URL.createObjectURL(new Blob([content], {type:response.contentType}));
  const link = document.createElement("a");
  link.href = url;
  const filename = response.headers["content-disposition"]?.match(/filename="?([\w.-]+)"?$/)?.[1];
  const event = route.pathname.match(/\/meeting\/(\d+)\//)?.[1];
  link.download = filename || (isPDF ? "meeting-minutes.pdf" : `chapter-event-${event || "reminder"}.ics`);
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function go(route, {method="GET", body="", mode="push"} = {}) {
  const ticket = ++navigation;
  saving = method === "POST";
  try {
    let response = await invoke(method, route, body);
    for (let redirects = 0; response.location && response.status >= 300 && response.status < 400; redirects++) {
      if (redirects >= 8) throw new Error("The chapter page could not finish opening.");
      route = routeURL(response.location, route.href);
      response = await invoke("GET", route, "");
    }
    if (ticket !== navigation) return;
    if ((response.contentType || "").startsWith("text/calendar")) {
      download(response, route);
      if (!currentRoute) await go(routeURL(route.pathname.replace(/\/calendar\.ics$/, "")), {mode:"replace"});
    } else if ((response.contentType || "").startsWith("application/pdf")) {
      download(response, route);
      if (!currentRoute) await go(routeURL("/minutes?event=" + route.pathname.split("/")[2]), {mode:"replace"});
    } else {
      if (!response.body || !(response.contentType || "").includes("text/html")) throw new Error("The chapter page could not be displayed.");
      render(response.body, route, mode);
    }
  } catch (error) {
    if (ticket === navigation) problem(error.message || "Reload the demo and try again.");
  } finally {
    if (ticket === navigation) saving = false;
  }
}

function start() {
  worker = new Worker(new URL("engine.js", project));
  worker.addEventListener("error", () => problem("Reload the demo to load the chapter workspace again."));
  worker.addEventListener("message", event => {
    const packet = event.data;
    if (packet.type === "ready") {
      go(currentAddress(), {mode:"replace"});
    } else if (packet.type === "error") {
      problem(packet.error || "The chapter workspace could not load.");
    } else if (packet.type === "status") {
      status.textContent = packet.message;
    } else if (responses.has(packet.id)) {
      const {resolve, reject} = responses.get(packet.id);
      responses.delete(packet.id);
      if (packet.error) reject(new Error(packet.error));
      else resolve(packet);
    }
  });
  window.addEventListener("popstate", () => go(currentAddress(), {mode:"pop"}));
}

retry.addEventListener("click", () => location.reload());
try { start(); }
catch { problem("Open the demo in a browser with WebAssembly and browser storage enabled."); }
