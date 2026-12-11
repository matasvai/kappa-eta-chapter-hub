(function () {
  "use strict";

  const prefersReducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const motions = new WeakMap();

  function paint(nav, links) {
    const existing = [...nav.children];
    if (existing.length !== links.length || links.some(([id], index) => existing[index].hash !== "#" + id)) {
      const doc = nav.ownerDocument;
      nav.replaceChildren(...links.map(([id]) => {
        const link = doc.createElement("a");
        link.href = "#" + id;
        link.append(doc.createTextNode(""));
        const count = doc.createElement("span");
        count.className = "nav-count";
        link.append(count);
        return link;
      }));
    }
    links.forEach(([, title, count, active, current], index) => {
      const link = nav.children[index];
      link.firstChild.data = title;
      const badge = link.lastElementChild;
      badge.hidden = !count;
      badge.textContent = count || "";
      link.classList.toggle("active", active);
      if (current) link.setAttribute("aria-current", current);
      else link.removeAttribute("aria-current");
    });
  }

  function updateOverflow(nav) {
    const strip = nav.parentElement;
    if (strip.hidden) return;
    const [previous, , next] = strip.children;
    const overflow = nav.scrollWidth > strip.clientWidth + 1;
    previous.hidden = !overflow || nav.scrollLeft < 2;
    next.hidden = !overflow || nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 2;
  }

  function showActive(nav) {
    let controls = "";
    const active = nav.querySelector("a.active");
    const [previous, , next] = nav.parentElement.children;
    for (let pass = 0; pass < 3; pass++) {
      updateOverflow(nav);
      const visible = String(previous.hidden) + String(next.hidden);
      if (!active || visible === controls) break;
      controls = visible;
      const viewport = nav.getBoundingClientRect();
      const link = active.getBoundingClientRect();
      if (link.left < viewport.left) nav.scrollLeft += link.left - viewport.left;
      else if (link.right > viewport.right) nav.scrollLeft += link.right - viewport.right;
    }
  }

  function render(primaryNav, scholarshipNav, { current, scholarshipLinks, events }) {
    const week = current === "this-week";
    const event = current === "events" || current.startsWith("events/");
    const scholarship = !week && !event;
    const [home, , count] = scholarshipLinks[0];
    const links = [["this-week", "This Week", 0, week, week && "page"]];
    if (events) links.push(["events", "Events & Attendance", 0, event, event && "page"]);
    links.push([home, "Scholarship", count, scholarship, scholarship && "location"]);
    paint(primaryNav, links);

    scholarshipNav.parentElement.hidden = !scholarship;
    paint(scholarshipNav, scholarshipLinks.map(([id, title, badge]) => {
      const selected = scholarship && current === id;
      return [id, title, badge, selected, selected && "page"];
    }));
    showActive(primaryNav);
    if (scholarship) showActive(scholarshipNav);
  }

  function setup(primaryNav, scholarshipNav) {
    for (const nav of [primaryNav, scholarshipNav]) {
      const update = () => updateOverflow(nav);
      const [previous, , next] = nav.parentElement.children;
      nav.addEventListener("scroll", update, { passive: true });
      window.addEventListener("resize", update);
      document.fonts?.ready.then(update);
      for (const [button, direction] of [[previous, -1], [next, 1]]) {
        button.addEventListener("click", () => nav.scrollBy({
          left: direction * Math.max(160, nav.clientWidth * .75),
          behavior: prefersReducedMotion() ? "auto" : "smooth",
        }));
      }
    }
  }

  function changeView(main, render) {
    const transition = {};
    motions.get(main)?.animation?.cancel();
    motions.set(main, transition);
    const ready = render();
    main.focus({ preventScroll: true });
    const bar = main.previousElementSibling;
    const offset = main.getBoundingClientRect().top - (bar?.getBoundingClientRect().bottom ?? 0);
    if (offset < -1) window.scrollBy({ top: offset, behavior: "instant" });
    const animate = () => {
      if (motions.get(main) !== transition || prefersReducedMotion()) return;
      transition.animation = main.animate?.(
        [{ opacity: .7, transform: "translateY(3px)" }, { opacity: 1, transform: "translateY(0)" }],
        { duration: 150, easing: "ease-out" },
      );
    };
    if (ready?.then) ready.then(animate, () => {});
    else animate();
  }

  window.atoHubNavigation = { render, setup, changeView };
}());
