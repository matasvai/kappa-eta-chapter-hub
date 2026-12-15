(() => {
  "use strict";

  const nonce = document.currentScript.nonce;
  const pick = id => document.getElementById(id);
  const form = pick("try-form");
  const input = pick("try-name");
  const startButton = pick("start-test");
  const role = pick("view-as");
  const workspace = pick("trial");
  const screen = pick("trial-screen");
  const status = pick("try-status");
  const problem = pick("trial-error");
  const entryURL = new URL("/try", location.origin).href;
  const virtualOrigin = "https://sample.invalid";
  const downloads = new Set();
  const pending = new Map();
  const visits = new Map();
  let worker, active, busy, ready, current;
  let serial = 0, navigation = 0;
  const startingView = pick("try-start");
  const intro = pick("intro");
  const defaultIntro = intro.textContent;
  let startTimer;
  let uploadReader;

  // The narrow phone menu still exposes the full role to screen readers.
  const narrow = matchMedia("(max-width: 660px)");
  for (const option of role.querySelectorAll("option[data-short]")) {
    const full = option.textContent;
    option.setAttribute("aria-label",full);
    const sizeLabel = () => { option.textContent = narrow.matches ? option.dataset.short : full; };
    narrow.addEventListener("change", sizeLabel);
    sizeLabel();
  }

  function message(text) {
    status.textContent = text;
    status.hidden = !text;
  }

  function opening(value) {
    form.setAttribute("aria-busy", String(value));
    startButton.disabled = value;
    input.readOnly = value;
    startingView.disabled = value;
    startButton.querySelector("span").textContent = value ? "Opening the Hub…" : "Create test account";
    pick("cancel-test").hidden = !value;
  }

  const introductions = {
    attendance: "See which absences triggered Jamie’s three warnings.",
    secretary: "Open a sample code as Secretary, then try it as a member.",
    "check-in": "Confirm your attendance with a sample code.",
    events: "Schedule a meeting as the chapter President.",
    committee: "Send a late attendance report as committee head.",
    service: "Review a member’s hours as the service officer.",
    alumni: "Explore alumni events and mentoring opportunities."
  };
  function updateStart() {
    intro.textContent = introductions[startingView.value] || defaultIntro;
    pick("share-try").value = "";
    pick("share-try").hidden = true;
    pick("copy-try").querySelector("span").textContent = "Copy test link";
  }

  function dispose() {
    // Synchronous cleanup also applies when the browser holds this page in
    // its back/forward cache. Nothing relies on a final call to a server.
    navigation++;
    clearTimeout(startTimer);
    active = ready = busy = false;
    worker?.terminate();
    worker = current = null;
    uploadReader?.abort();
    uploadReader = null;
    for (const call of pending.values()) call.reject(new Error("Test ended."));
    pending.clear();
    visits.clear();
    for (const url of downloads) URL.revokeObjectURL(url);
    downloads.clear();
    screen.replaceChildren();
    screen.removeAttribute("aria-busy");
    role.value = "member";
    role.disabled = false;
    workspace.hidden = problem.hidden = true;
    document.body.classList.remove("in-test");
    document.title = "Try the Hub · Kappa Eta Chapter Hub";
    input.value = "";
    input.setCustomValidity("");
    startingView.value = "";
    updateStart();
    message("");
    opening(false);
  }

  function finish(text = "Test ended. Your account and changes have been cleared.") {
    dispose();
    history.replaceState(null, "", entryURL);
    message(text);
    input.focus({preventScroll:true});
  }

  function failed() {
    finish("The sample chapter couldn’t open. Check your connection and try again.");
  }

  function prepare() {
    if (worker) return;
    const runtime = new Worker("/static/tryout-worker.js");
    worker = runtime;
    runtime.addEventListener("error", () => { if (worker === runtime) failed(); });
    runtime.addEventListener("message", ({data}) => {
      if (worker !== runtime) return;
      if (data.unavailable) { failed(); return; }
      if (data.ready) {
        ready = true;
        if (startButton.disabled) message("Preparing your sample chapter…");
        return;
      }
      const call = pending.get(data.id);
      if (!call) return;
      pending.delete(data.id);
      if (data.failed) call.reject(new Error("Test action failed."));
      else call.resolve(data.packet);
    });
  }

  function call(data) {
    return new Promise((resolve,reject) => {
      const id = ++serial;
      pending.set(id, {resolve,reject});
      worker.postMessage({id,...data});
    });
  }

  function routeURL(path, base = virtualOrigin + "/") {
    const url = new URL(path, base);
    if (url.origin !== virtualOrigin) throw new Error("Unexpected test route.");
    return url;
  }

  function pathOf(url) {
    return url.pathname + url.search;
  }

  function download(result) {
    const pdf = result.type === "application/pdf";
    const content = pdf ? Uint8Array.from(atob(result.body), byte => byte.charCodeAt(0)) : result.body;
    const url = URL.createObjectURL(new Blob([content],{type:result.type}));
    downloads.add(url);
    const link = document.createElement("a");
    link.href = url;
    const filename = result.filename.match(/filename="?([\w.-]+)"?$/)?.[1];
    link.download = "sample-" + (filename || (pdf ? "minutes.pdf" : "event.ics"));
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => {
      URL.revokeObjectURL(url);
      downloads.delete(url);
    },30000);
  }

  function scrollToSection(doc, hash) {
    if (!hash) return;
    let id;
    try { id = decodeURIComponent(hash.slice(1)); } catch { return; }
    const target = doc.getElementById(id);
    if (!target) return;
    if (target.tagName === "DETAILS") target.open = true;
    target.scrollIntoView();
    if (id === "main") {
      target.tabIndex = -1;
      target.focus({preventScroll:true});
    }
  }

  function readPDF(file) {
    return new Promise((resolve,reject) => {
      const reader = new FileReader();
      uploadReader = reader;
      reader.addEventListener("load", () => resolve(reader.result.split(",")[1]));
      reader.addEventListener("error", reject);
      reader.addEventListener("abort", reject);
      reader.readAsDataURL(file);
    });
  }

  function bind(doc, route) {
    doc.addEventListener("click", event => {
      const link = event.target.closest?.("a[data-hub]");
      if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (busy || !active) return;
      const target = routeURL(link.dataset.hub);
      if (pathOf(target) === pathOf(route) && target.hash) {
        scrollToSection(doc,target.hash);
        return;
      }
      if (link.id === "member-scan-link") role.value = "member";
      if (target.pathname === "/practice-check-in") {
        go(target,{method:"POST"});
        return;
      }
      go(target);
    });
    doc.addEventListener("submit", async event => {
      event.preventDefault();
      if (!active) return;
      const form = event.target;
      const target = routeURL(form.getAttribute("action") || pathOf(route), route.href);
      if (target.pathname === "/sign-out") { finish(); return; }
      if (busy) return;
      const fields = new FormData(form);
      const data = new URLSearchParams();
      for (const [name,value] of fields) {
        if (typeof value === "string") data.append(name,value);
      }
      if (event.submitter?.name) data.append(event.submitter.name,event.submitter.value);
      if (form.method.toLowerCase() === "get") {
        target.search = data.toString();
        go(target);
        return;
      }
      let pdf;
      const file = fields.get("pdf");
      if (file?.name) {
        const ticket = navigation;
        pdf = {name:file.name,oversize:file.size > 1024*1024};
        if (!pdf.oversize) {
          busy = true;
          try {
            pdf.content = await readPDF(file);
          } catch {
            if (ticket === navigation) problem.hidden = false;
            return;
          } finally {
            if (ticket === navigation) { busy = false; uploadReader = null; }
          }
          if (ticket !== navigation) return;
        }
      }
      go(target,{method:"POST",body:data.toString(),pdf});
    });
  }

  function screenHTML(markup, route) {
    const doc = new DOMParser().parseFromString(markup,"text/html");
    for (const link of doc.querySelectorAll("a[href]")) {
      const value = link.getAttribute("href");
      if (/^(?:\/(?!\/)|[?#])/.test(value)) {
        link.dataset.hub = routeURL(value,route.href).href;
        // New tabs start at the gate. No internal path, code or name is shared.
        link.href = entryURL;
        link.target = "_top";
      } else {
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
    }
    const code = route.hash.match(/^#code=([A-F0-9]{12})$/)?.[1];
    const field = doc.querySelector("input[name=code]");
    if (field && code) field.setAttribute("value",code);
    const attach = doc.createElement("script");
    attach.setAttribute("nonce",nonce);
    attach.textContent = "frameElement.bindTryout(document)";
    doc.head.prepend(attach);
    return "<!doctype html>\n" + doc.documentElement.outerHTML;
  }

  function show(markup, route, mode) {
    const frame = document.createElement("iframe");
    frame.title = "Sample chapter";
    frame.bindTryout = doc => bind(doc,route);
    frame.srcdoc = screenHTML(markup,route);
    frame.addEventListener("load", () => {
      if (frame !== screen.firstElementChild || !active) return;
      document.title = (frame.contentDocument.title || frame.title) + " · Test";
      scrollToSection(frame.contentDocument,route.hash);
    },{once:true});
    // Keep routes, search fields and the member's name out of browser history.
    // A random history key has no meaning outside this in-memory map.
    const step = {person:role.value,route:routeURL(pathOf(route))};
    if (mode !== "back" && (current?.person !== step.person ||
        current.route.href !== step.route.href)) {
      const key = crypto.randomUUID();
      visits.set(key,step);
      history.pushState({testPage:key},"",entryURL);
    }
    current = step;
    workspace.hidden = false;
    document.body.classList.add("in-test");
    screen.replaceChildren(frame);
  }

  async function go(route,{method="GET",body="",pdf,mode="push"} = {}) {
    const ticket = ++navigation;
    busy = role.disabled = true;
    screen.setAttribute("aria-busy","true");
    problem.hidden = true;
    try {
      const person = role.value;
      let result = await call({request:{person,method,path:pathOf(route),body,pdf}});
      for (let i=0; result.location && result.status>=300 && result.status<400; i++) {
        if (ticket !== navigation) return;
        if (i>=6) throw new Error("Too many redirects.");
        route = routeURL(result.location,route.href);
        result = await call({request:{person,method:"GET",path:pathOf(route),body:""}});
      }
      if (ticket !== navigation) return;
      if (["text/calendar","application/pdf","text/csv"].includes(result.type)) {
        download(result);
      } else if (result.type === "text/html" && result.body) {
        show(result.body,route,mode);
        clearTimeout(startTimer);
      } else {
        throw new Error("No test screen.");
      }
    } catch {
      if (ticket !== navigation) return;
      if (!current) { failed(); return; }
      role.value = current.person;
      problem.hidden = false;
    } finally {
      if (ticket === navigation) {
        busy = role.disabled = false;
        screen.removeAttribute("aria-busy");
      }
    }
  }

  form.addEventListener("submit",async event => {
    event.preventDefault();
    if (active || startButton.disabled) return;
    const name = input.value.trim().replace(/\s+/g," ");
    if (!/[\p{L}\p{N}]/u.test(name) || name.length>60) {
      input.setCustomValidity("Enter your name or a nickname.");
      input.reportValidity();
      return;
    }
    const ticket = ++navigation;
    opening(true);
    message(ready ? "Preparing your sample chapter…" : "Loading the sample chapter. The first visit takes a moment.");
    try {
      prepare();
      startTimer = setTimeout(failed,90000);
      await call({start:true, name, nonce});
      if (ticket !== navigation) return;
      active = true;
      input.value = "";
      // Only use a known starting view. A shared URL never supplies a route,
      // account name, form data, or an active check-in code.
      const entry = startingView.selectedOptions[0];
      role.value = entry.dataset.person;
      const method = entry.value === "check-in" ? "POST" : "GET";
      await go(routeURL(entry.dataset.route),{method});
    } catch {
      if (ticket === navigation) failed();
    }
  });

  input.addEventListener("input", () => {
    input.setCustomValidity("");
    if (!worker && input.value.trim()) {
      try { prepare(); } catch { failed(); }
    }
  });
  pick("end-test").addEventListener("click", () => finish());
  pick("cancel-test").addEventListener("click", () => finish("Test cancelled."));
  pick("trial-home").addEventListener("click", () => go(routeURL("/")));
  role.addEventListener("change", () => go(routeURL(role.value === "alumni" ? "/alumni" : "/")));
  startingView.addEventListener("change",updateStart);
  pick("copy-try").addEventListener("click", async event => {
    const button = event.currentTarget;
    const selected = startingView.value;
    const link = selected ? entryURL + "#" + selected : entryURL;
    try {
      await navigator.clipboard.writeText(link);
      if (startingView.value === selected) button.querySelector("span").textContent = "Test link copied";
    } catch {
      if (startingView.value !== selected) return;
      const field = pick("share-try");
      field.value = link;
      field.hidden = false;
      field.select();
      button.querySelector("span").textContent = "Select and copy the link";
    }
  });
  window.addEventListener("popstate", event => {
    if (!active) return;
    const visit = visits.get(event.state?.testPage);
    if (!visit) { finish(); return; }
    role.value = visit.person;
    go(visit.route,{mode:"back"});
  });
  window.addEventListener("pagehide",dispose);
  window.addEventListener("pageshow",event => {
    if (event.persisted) dispose();
  });
  function selectSharedView() {
    if (active || startingView.disabled || location.hash === "#sign-in") return;
    const requestedStart = location.hash.slice(1);
    history.replaceState(null,"",entryURL);
    const match = [...startingView.options].find(option => option.value === requestedStart);
    startingView.value = match?.value || "";
    updateStart();
  }

  dispose();
  selectSharedView();
  window.addEventListener("hashchange", selectSharedView);
})();
