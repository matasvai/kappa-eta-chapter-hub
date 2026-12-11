const escape = value => String(value ?? "").replace(/[&<>"']/g, character =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
const eventLink = event => "#events/" + encodeURIComponent(event.id);
const attendanceLabel = status =>
  ({ present: "Present", late: "Late", absent: "Absent", excused: "Excused", not_recorded: "No record" })[status] || "No record";
const dateLabel = date => new Intl.DateTimeFormat("en-US", {
  weekday: "short", month: "short", day: "numeric", timeZone: "UTC",
}).format(new Date(date + "T12:00:00Z"));
const timeLabel = (timestamp, timeZone) => new Intl.DateTimeFormat("en-US", {
  hour: "numeric", minute: "2-digit", timeZone, timeZoneName: "short",
}).format(new Date(timestamp));

export function hubPage(hash) {
  if (hash === "this-week") return { kind: "week" };
  if (hash === "events") return { kind: "events" };
  const event = hash.match(/^events\/([a-z0-9-]+)(?:\/(attendance))?$/);
  if (event) return { kind: event[2] ? "attendance" : "event", id: event[1] };
  return null;
}

function heading(title, { note = "", back, demo = false } = {}) {
  return `<header class="hub-title"><div>
    ${demo ? '<p class="eyebrow">DEMO · FICTIONAL DATA</p>' : ""}
    <h1 tabindex="-1">${escape(title)}</h1>${note ? `<p>${escape(note)}</p>` : ""}
    </div>${back ? `<a class="hub-back" href="${back.href}">${escape(back.label)}</a>` : ""}</header>`;
}

function card({ href, title, detail, status }) {
  return `<li><a class="hub-item" href="${escape(href)}"><span><strong>${escape(title)}</strong>
    ${detail ? `<small>${escape(detail)}</small>` : ""}</span>
    ${status ? `<span class="hub-tag">${escape(status)}</span>` : ""}</a></li>`;
}

function section(title, entries, empty) {
  return `<section class="hub-section"><h2>${title}</h2>${entries.length
    ? `<ul>${entries.map(card).join("")}</ul>` : `<p class="hub-info">${empty}</p>`}</section>`;
}

function summary(event) {
  return [dateLabel(event.date), event.timeLabel, event.location].filter(Boolean).join(" · ");
}

function eventCard(event, status) {
  return { title: event.title, detail: summary(event), href: eventLink(event), status };
}

function weekView({ demo, events, scholarship, changes: chapterChanges = [] }) {
  const needsResponse = [];
  const comingUp = [];
  const changes = [];
  for (const event of events) {
    if (event.yourAttendance) {
      changes.push({ ...eventCard(event, attendanceLabel(event.yourAttendance.status)),
        detail: "Your attendance was recorded." });
    } else if (event.checkIn.status === "open") {
      needsResponse.push(event.canManageAttendance
        ? { ...eventCard(event, "Manage attendance"), href: eventLink(event) + "/attendance" }
        : eventCard(event, "Check in now"));
    } else if (event.checkIn.status === "upcoming") {
      comingUp.push(eventCard(event, "Upcoming"));
    }
  }
  if (scholarship.deadline) comingUp.push({ ...scholarship.deadline,
    detail: dateLabel(scholarship.deadline.date), status: "Scholarship" });
  changes.push(...chapterChanges.map(change => ({ ...change, detail: dateLabel(change.date) })));
  return heading("This Week", { demo, note: "Chapter events and deadlines" }) +
    `<div class="hub-sections">
      ${section("Needs a response", needsResponse, "You have no open actions.")}
      ${section("Coming up", comingUp, "There are no upcoming events or deadlines.")}
      ${section("What changed", changes, "There are no recent updates.")}
    </div>
    <p class="hub-actions"><a class="button ghost" href="${escape(scholarship.href)}">Open Scholarship</a></p>`;
}

function eventsView({ events, demo }) {
  return heading("Events & Attendance", { demo, back: { href: "#this-week", label: "This Week" } }) +
    section("Chapter calendar", events.map(event => eventCard(event,
      event.yourAttendance ? attendanceLabel(event.yourAttendance.status) :
        ({ open: "Check-in open", upcoming: "Upcoming", closed: "Check-in closed" })[event.checkIn.status])),
    "There are no events on the calendar.");
}

function receipt(attendance, timeZone, repeated = false) {
  if (!attendance) return "";
  const { status, checkedInAt } = attendance;
  const confirmation = status === "present" ? (repeated ? "You’re already checked in." : "You’re checked in.") : "Attendance recorded.";
  return `<p class="hub-receipt" role="status"><strong>${confirmation}</strong>
    <span>${attendanceLabel(status)}${checkedInAt && ["present", "late"].includes(status) ? " · " + escape(timeLabel(checkedInAt, timeZone)) : ""}</span></p>`;
}

function eventView(event) {
  const { checkIn, yourAttendance, canManageAttendance } = event;
  const showForm = checkIn.status === "open" && !yourAttendance && !canManageAttendance;
  const unavailable = checkIn.status === "upcoming" ? "Check-in hasn’t opened yet." : "Check-in is closed.";
  return heading(event.title, { demo: true, note: summary(event), back: { href: "#events", label: "All events" } }) +
    `<div class="hub-sections">
      <section class="hub-section"><h2>Event details</h2>
        <p>${escape(event.description)}</p><p class="hub-info">RSVP and attendance are separate. RSVP is unavailable in this demo.</p>
      </section>
      <section class="hub-section"><h2>Check in</h2>
        ${yourAttendance ? receipt(yourAttendance, event.timeZone) : ""}
        ${showForm ? `<form class="hub-form" data-check-in>
          <div class="field"><label for="check-in-code">Check-in code</label>
          <input id="check-in-code" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" aria-describedby="check-in-hint" required>
          <small id="check-in-hint">Sample code <strong>${escape(checkIn.sampleCode)}</strong>. Closes at ${escape(timeLabel(checkIn.closesAt, event.timeZone))}.</small></div>
          <div class="hub-actions"><button class="button gold" type="submit">Check in</button></div>
          <p class="hub-feedback" role="alert"></p></form>` : ""}
        ${!showForm && !yourAttendance && (!canManageAttendance || checkIn.status === "upcoming")
          ? `<p class="hub-info">${unavailable}</p>` : ""}
        ${canManageAttendance && checkIn.status !== "upcoming"
          ? `<p>Demo Secretary · simulated role</p><p><a class="button gold" href="${eventLink(event)}/attendance">Manage attendance</a></p>` : ""}
      </section>
    </div>`;
}

function rosterView({ event, rows }) {
  const editable = event.checkIn.status !== "upcoming";
  return heading("Manage attendance", { demo: true, note: event.title,
    back: { href: eventLink(event), label: "Back to event" } }) +
    `<section class="hub-section"><h2>Event roster</h2>
      <p class="hub-info">Demo Secretary · simulated role. ${editable
        ? "A reason is required for each correction."
        : "Corrections open when check-in begins."}</p>
      <div class="hub-roster">
        <div class="field hub-form"><label for="attendance-search">Find a member</label>
          <input id="attendance-search" type="search" placeholder="Search names" autocomplete="off"></div>
        <p class="hub-feedback" data-roster-count role="status"></p>
        <ul class="hub-roster-list">${rows.map(row => `<li class="hub-item" data-member-name="${escape(row.name.toLowerCase())}">
          <span><strong>${escape(row.name)}</strong><small>${attendanceLabel(row.status)}</small></span>
          ${editable ? `<button type="button" class="button ghost" data-edit-member="${escape(row.memberId)}">Edit <span class="sr-only">${escape(row.name)}’s attendance</span></button>` : ""}
        </li>`).join("")}</ul>
        <div data-roster-editor></div>
      </div>
    </section>`;
}

export async function mountHub({ container, page, api, isCurrent }) {
  const current = () => container.isConnected && isCurrent();
  const endpoint = page.id ? "/api/hub/events/" + encodeURIComponent(page.id) : "/api/hub/week";
  const readPath = page.kind === "attendance" ? endpoint + "/attendance" : endpoint;
  const load = async () => {
    if (!current()) return;
    container.innerHTML = heading(page.kind === "week" ? "This Week" : "Events & Attendance") +
      '<section class="hub-section"><p role="status">Loading…</p></section>';
    try {
      const data = await api(readPath);
      if (!current()) return;
      if (page.kind === "week") container.innerHTML = weekView(data);
      if (page.kind === "events") container.innerHTML = eventsView(data);
      if (page.kind === "event") {
        container.innerHTML = eventView(data);
        const form = container.querySelector("[data-check-in]");
        if (form) bindCheckIn(form, data, endpoint, api, current);
      }
      if (page.kind === "attendance") showRoster(data);
    } catch (error) {
      if (!current()) return;
      container.innerHTML = heading("Couldn’t open this page", { back: { href: "#this-week", label: "This Week" } }) +
        `<section class="hub-section"><p role="alert">${escape(error.message)}</p>
          <p><button class="button ghost" type="button">Try again</button></p></section>`;
      container.querySelector("button").onclick = load;
    }
  };
  const showRoster = (data, state = {}) => {
    container.innerHTML = rosterView(data);
    const search = container.querySelector("#attendance-search");
    const count = container.querySelector("[data-roster-count]");
    const editor = container.querySelector("[data-roster-editor]");
    const filter = () => {
      const term = search.value.trim().toLowerCase();
      const rows = [...container.querySelectorAll("[data-member-name]")];
      rows.forEach(row => { row.hidden = !row.dataset.memberName.includes(term); });
      const matches = rows.filter(row => !row.hidden).length;
      count.textContent = matches ? `${matches} ${matches === 1 ? "member" : "members"}` : "No members match.";
    };
    search.value = state.query || "";
    search.oninput = filter;
    filter();
    if (state.saved) {
      editor.innerHTML = '<p class="hub-feedback" tabindex="-1" role="status">Attendance correction saved.</p>';
      editor.firstElementChild.focus();
    }
    container.querySelectorAll("[data-edit-member]").forEach(button => {
      button.onclick = () => editAttendance(data, button, editor, search);
    });
  };
  const editAttendance = (data, button, editor, search) => {
    const memberId = button.dataset.editMember;
    const row = data.rows.find(item => item.memberId === memberId);
    editor.innerHTML = `<form class="hub-form" data-attendance-correction>
      <h3>Edit ${escape(row.name)}’s attendance</h3>
      <div class="field"><label for="attendance-status">Status</label><select id="attendance-status" name="status" required>
        <option value="">Choose a status</option>
        ${["present", "late", "absent", "excused"].map(status =>
          `<option value="${status}"${row.status === status ? " selected" : ""}>${attendanceLabel(status)}</option>`).join("")}
      </select></div>
      <div class="field"><label for="attendance-reason">Reason for correction</label>
        <textarea id="attendance-reason" name="reason" minlength="5" maxlength="1000" required></textarea></div>
      <p class="hub-feedback" role="alert"></p>
      <div class="hub-actions"><button class="button gold" type="submit">Save correction</button>
        <button class="button ghost" type="button" data-cancel>Cancel</button></div>
    </form>`;
    const form = editor.querySelector("form");
    form.querySelector("select").focus();
    form.querySelector("[data-cancel]").onclick = () => { editor.replaceChildren(); button.focus(); };
    form.onsubmit = async event => {
      event.preventDefault();
      const feedback = form.querySelector("[role=alert]");
      const submit = form.querySelector("[type=submit]");
      if (submit.disabled) return;
      const status = form.elements.namedItem("status").value;
      const reason = form.elements.namedItem("reason").value.trim();
      if (reason.length < 5) { feedback.textContent = "Enter a reason for the correction (at least 5 characters)."; return; }
      submit.disabled = true;
      feedback.textContent = "";
      try {
        const updated = await api(readPath, { method: "POST", body: { memberId, status, reason, version: data.version } });
        if (current() && form.isConnected) showRoster(updated, { query: search.value, saved: true });
      } catch (error) {
        if (!current() || !form.isConnected) return;
        feedback.textContent = error.message;
        if (error.status === 409) {
          submit.insertAdjacentHTML("afterend", '<button class="button ghost" type="button">Reload the roster</button>');
          submit.nextElementSibling.onclick = load;
        } else submit.disabled = false;
      }
    };
  };
  await load();
}

function bindCheckIn(form, event, endpoint, api, current) {
  const code = form.elements.namedItem("code");
  code.oninput = () => code.removeAttribute("aria-invalid");
  form.onsubmit = async submitEvent => {
    submitEvent.preventDefault();
    const button = form.querySelector("button");
    const feedback = form.querySelector("[role=alert]");
    if (button.disabled) return;
    button.disabled = true;
    feedback.textContent = "";
    try {
      const result = await api(endpoint + "/check-in", { method: "POST",
        body: { code: code.value } });
      if (!current() || !form.isConnected) return;
      const panel = form.parentElement;
      form.outerHTML = receipt(result.attendance, event.timeZone, result.alreadyCheckedIn);
      const confirmation = panel.querySelector(".hub-receipt");
      confirmation.tabIndex = -1;
      confirmation.focus();
    } catch (error) {
      if (!current() || !form.isConnected) return;
      feedback.textContent = error.message;
      if ([410, 422].includes(error.status)) code.setAttribute("aria-invalid", "true");
      code.focus();
    } finally {
      button.disabled = false;
    }
  };
}
